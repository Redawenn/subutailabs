from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Optional
import inspect

import pandas as pd

try:
    from settings import DEFAULT_MODEL_ARTIFACT_ROOT
    from logging_runtime import get_logger
except ModuleNotFoundError:
    from engine.settings import DEFAULT_MODEL_ARTIFACT_ROOT
    from engine.logging_runtime import get_logger

try:
    from shared.model_runtime import ArtifactPredictor
except ModuleNotFoundError:
    from engine.shared.model_runtime import ArtifactPredictor


def build_prediction_payload(
    *,
    predictor: "ArtifactPredictor",
    features: Dict[str, Any],
    timestamp: Any,
    symbol: Any,
    timeframe: str,
    mode: str = "replay",
) -> Dict[str, Any]:
    """Builds the prediction_signal payload from a single feature vector.

    SINGLE SOURCE: both replay (ModelInferenceRunner.run) and the live forward pipeline
    call this function -> the payloads of both paths are bit-identical. `mode` only changes
    the "mode" field ("replay" vs "live"). `predictor.predict` is called here; any
    exception propagates to the caller (the caller keeps its own drop counter).
    """
    pred = predictor.predict(features)
    return {
        "data_type": "prediction_signal",
        "timeframe": str(timeframe),
        "service": "modelinference",
        "mode": str(mode),
        "timestamp": int(timestamp),
        "symbol": str(symbol).upper().strip(),
        "model_id": str(predictor.model_id),
        "label_output_format": str(pred.get("label_output_format") or predictor.label_output_format),
        "label_objective": str(pred.get("label_objective") or predictor.label_objective),
        "pred_ret_bps": float(pred.get("pred_ret_bps", 0.0)),
        "pred_unc_bps": float(pred.get("pred_unc_bps", 0.0)),
        "predicted_class": pred.get("predicted_class"),
        "class_mapping": dict(pred.get("class_mapping") or {}),
        "class_probabilities": dict(pred.get("class_probabilities") or {}),
        "target_horizon_bars": int(pred.get("target_horizon_bars", 0)),
        "missing_feature_count": int(pred.get("missing_feature_count", 0)),
        "missing_features": list(pred.get("missing_features") or []),
    }


class ModelInferenceRunner:
    PROGRESS_EVERY = 500

    def __init__(self):
        self.logger = get_logger(__name__)
        self.model_artifact_root = Path(DEFAULT_MODEL_ARTIFACT_ROOT).resolve()

    @staticmethod
    def _to_int(value: Any, default: int = 0) -> int:
        try:
            return int(value)
        except Exception:
            return int(default)

    @staticmethod
    def _safe_feature_float(value: Any, default: float = 0.0) -> float:
        try:
            f = float(value)
            if pd.isna(f):
                return float(default)
            return float(f)
        except Exception:
            return float(default)

    @staticmethod
    def _parse_date_ddmmyyyy(value: str, field_name: str) -> datetime:
        try:
            return datetime.strptime(str(value).strip(), "%d.%m.%Y").replace(tzinfo=timezone.utc)
        except Exception as exc:
            raise ValueError(f"{field_name} must be in DD.MM.YYYY format") from exc

    def _resolve_model_artifact_dir(self, raw_model_artifact_dir: str) -> Path:
        raw = str(raw_model_artifact_dir or "").strip()
        if not raw:
            raise ValueError("model_artifact_dir is required")

        candidate = Path(raw)
        candidates = []
        if candidate.is_absolute():
            candidates.append(candidate.resolve())
        else:
            candidates.append((Path.cwd() / candidate).resolve())
            candidates.append((self.model_artifact_root / candidate).resolve())

        for path in candidates:
            if self._is_valid_model_artifact_dir(path):
                return path

        raise ValueError(f"model_artifact_dir is invalid or not found: {raw}")

    @staticmethod
    def _is_valid_model_artifact_dir(path: Path) -> bool:
        if not path.exists() or not path.is_dir():
            return False
        has_regression = (path / "model_ret.lgb").exists() and (path / "model_unc.lgb").exists()
        has_classifier = (path / "model_cls.lgb").exists()
        return bool(has_regression or has_classifier)

    async def run(self, setup_args: Dict[str, Any]) -> Dict[str, Any]:
        if not isinstance(setup_args, dict):
            raise ValueError("setup_args must be a dict")

        prediction_handler_raw = setup_args.get("on_prediction")
        prediction_handler: Optional[Callable[[Dict[str, Any]], Any]] = None
        if prediction_handler_raw is not None:
            if not callable(prediction_handler_raw):
                raise ValueError("on_prediction must be callable")
            prediction_handler = prediction_handler_raw

        model_artifact_dir = self._resolve_model_artifact_dir(setup_args.get("model_artifact_dir"))

        features_parquet_raw = str(setup_args.get("features_parquet_path") or "").strip()
        if not features_parquet_raw:
            raise ValueError("features_parquet_path is required")
        features_parquet_path = Path(features_parquet_raw).resolve()
        if not features_parquet_path.exists() or not features_parquet_path.is_file():
            raise ValueError(f"features_parquet_path not found: {features_parquet_path}")

        symbol_filter = str(setup_args.get("symbol") or "").upper().strip()
        timeframe = str(setup_args.get("timeframe") or "5m").strip().lower()
        start_date_raw = str(setup_args.get("start_date") or "").strip()
        end_date_raw = str(setup_args.get("end_date") or "").strip()
        start_ts_ms: Optional[int] = None
        end_ts_ms_exclusive: Optional[int] = None
        if start_date_raw and end_date_raw:
            start_dt = self._parse_date_ddmmyyyy(start_date_raw, "start_date")
            end_dt = self._parse_date_ddmmyyyy(end_date_raw, "end_date")
            if not (start_dt < end_dt):
                raise ValueError("start_date must be earlier than end_date")
            start_ts_ms = int(start_dt.timestamp() * 1000)
            end_ts_ms_exclusive = int(end_dt.timestamp() * 1000)
        elif start_date_raw or end_date_raw:
            raise ValueError("start_date and end_date must be given together or both left empty")

        predictor = ArtifactPredictor(model_artifact_dir)
        df = pd.read_parquet(features_parquet_path)

        required_cols = ["timestamp", "symbol"] + list(predictor.feature_columns)
        missing_cols = [c for c in required_cols if c not in df.columns]
        if missing_cols:
            raise ValueError(f"Backtest features parquet is missing required columns: {missing_cols}")

        df = df.loc[:, required_cols].copy()
        df["timestamp"] = pd.to_numeric(df["timestamp"], errors="coerce")
        df = df.dropna(subset=["timestamp"]).copy()
        df["timestamp"] = df["timestamp"].astype("int64")
        df["symbol"] = df["symbol"].astype(str).str.upper().str.strip()
        for col in predictor.feature_columns:
            df[col] = pd.to_numeric(df[col], errors="coerce").fillna(0.0)

        if symbol_filter:
            df = df[df["symbol"] == symbol_filter]
        if start_ts_ms is not None:
            df = df[df["timestamp"] >= int(start_ts_ms)]
        if end_ts_ms_exclusive is not None:
            df = df[df["timestamp"] < int(end_ts_ms_exclusive)]

        df = df.sort_values(["timestamp", "symbol"]).reset_index(drop=True)

        rows_total = int(len(df))
        processed = 0
        dropped = 0
        predicted = 0
        emitted = 0
        missing_feature_events = 0

        for row in df.itertuples(index=False):
            processed += 1
            try:
                features = {
                    name: self._safe_feature_float(getattr(row, name), default=0.0)
                    for name in predictor.feature_columns
                }
                output_payload = build_prediction_payload(
                    predictor=predictor,
                    features=features,
                    timestamp=self._to_int(getattr(row, "timestamp", 0), default=0),
                    symbol=getattr(row, "symbol", ""),
                    timeframe=timeframe,
                    mode="replay",
                )
                if int(output_payload.get("missing_feature_count", 0)) > 0:
                    missing_feature_events += 1

                if prediction_handler is not None:
                    handler_result = prediction_handler(dict(output_payload))
                    if inspect.isawaitable(handler_result):
                        await handler_result
                    emitted += 1
                predicted += 1
            except Exception:
                dropped += 1

            if processed % int(self.PROGRESS_EVERY) == 0:
                self.logger.info(
                    "ModelInference replay progress - "
                    f"processed={processed}/{rows_total}, predicted={predicted}, dropped={dropped}"
                )

        return {
            "mode": "replay",
            "model_id": predictor.model_id,
            "model_artifact_dir": str(model_artifact_dir),
            "features_parquet_path": str(features_parquet_path),
            "rows_total": int(rows_total),
            "processed_count": int(processed),
            "predicted_count": int(predicted),
            "emitted_count": int(emitted),
            "dropped_count": int(dropped),
            "missing_feature_event_count": int(missing_feature_events),
        }
