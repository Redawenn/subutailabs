import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd

try:
    from settings import DEFAULT_DATASET_ARTIFACT_ROOT
    from market_data_paths import (
        normalized_parquet_filename,
        normalized_parquet_source_dir,
        timeframe_to_ms,
    )
    from labeling import LabelBuilder, LabelingConfig
    from logging_runtime import get_logger
except ModuleNotFoundError:
    from engine.settings import DEFAULT_DATASET_ARTIFACT_ROOT
    from engine.market_data_paths import (
        normalized_parquet_filename,
        normalized_parquet_source_dir,
        timeframe_to_ms,
    )
    from engine.labeling import LabelBuilder, LabelingConfig
    from engine.logging_runtime import get_logger

try:
    from shared.feature_plan_runtime import evaluate_feature_plan_frame
    from shared.indicator_catalog import indicator_required_fields
except ModuleNotFoundError:
    from engine.shared.feature_plan_runtime import evaluate_feature_plan_frame
    from engine.shared.indicator_catalog import indicator_required_fields

from services.shared_contracts.feature_engine import canonical_sha256


AGGTRADE_SOURCE_RENAME = {
    "trade_count": "trade_count",
    "price_open": "price_open",
    "price_high": "price_high",
    "price_low": "price_low",
    "price_close": "price_close",
    "price_volume": "price_volume",
    "quote_volume": "quote_volume",
    "taker_buy_base": "taker_buy_base",
    "taker_buy_quote": "taker_buy_quote",
    "vwap": "vwap",
    "price_std": "price_std",
    "qty_mean": "qty_mean",
    "qty_std": "qty_std",
    "qty_p90": "qty_p90",
    "qty_p99": "qty_p99",
    "max_qty": "max_qty",
    "sell_qty": "sell_qty",
    "taker_imbalance": "taker_imbalance",
    "early_buy_qty": "early_buy_qty",
    "early_sell_qty": "early_sell_qty",
    "late_buy_qty": "late_buy_qty",
    "late_sell_qty": "late_sell_qty",
    "large_trade_ratio": "large_trade_ratio",
    "first_event_ts": "first_event_ts",
    "last_event_ts": "last_event_ts",
    "event_span_ms": "event_span_ms",
    "has_trade": "has_trade",
}
AGGTRADE_SOURCE_COLUMNS = list(AGGTRADE_SOURCE_RENAME.values())

METRICS_SOURCE_RENAME = {
    "sum_open_interest": "metrics_sum_open_interest",
    "sum_open_interest_value": "metrics_sum_open_interest_value",
    "count_toptrader_long_short_ratio": "metrics_count_toptrader_long_short_ratio",
    "sum_toptrader_long_short_ratio": "metrics_sum_toptrader_long_short_ratio",
    "count_long_short_ratio": "metrics_count_long_short_ratio",
    "sum_taker_long_short_vol_ratio": "metrics_sum_taker_long_short_vol_ratio",
}
METRICS_SOURCE_COLUMNS = list(METRICS_SOURCE_RENAME.values())

MARKPRICE_SOURCE_COLUMNS = [
    "mark_price",
    "index_price",
    "premium_price",
    "funding_rate",
]

SOURCE_GROUP_COLUMNS = {
    "aggtrade": AGGTRADE_SOURCE_COLUMNS,
    "metrics": METRICS_SOURCE_COLUMNS,
    "markprice": MARKPRICE_SOURCE_COLUMNS,
}

SOURCE_FIELD_TO_GROUP = {
    **{name: "aggtrade" for name in AGGTRADE_SOURCE_COLUMNS},
    **{name: "metrics" for name in METRICS_SOURCE_COLUMNS},
    **{name: "markprice" for name in MARKPRICE_SOURCE_COLUMNS},
}

FORWARD_FILL_BY_GROUP = {
    "metrics": list(METRICS_SOURCE_COLUMNS),
}


class FeaturePlanPipelineRunner:
    def __init__(self):
        self.logger = get_logger(__name__)
        self._artifact_root = Path(DEFAULT_DATASET_ARTIFACT_ROOT).resolve()
        # The source parquet folders are resolved inside run() from the symbol + timeframe
        # (normalized market_data layout).
        self._timeframe = "5m"
        self._bar_ms = timeframe_to_ms("5m")
        self._aggtrade_dir: Optional[Path] = None
        self._metrics_dir: Optional[Path] = None
        self._markprice_dir: Optional[Path] = None

    def _resolve_source_dirs(self, *, symbol: str, timeframe: str) -> None:
        self._timeframe = timeframe
        self._bar_ms = timeframe_to_ms(timeframe)
        self._aggtrade_dir = normalized_parquet_source_dir(
            symbol=symbol, source="aggtrade", timeframe=timeframe
        )
        self._metrics_dir = normalized_parquet_source_dir(
            symbol=symbol, source="metrics", timeframe=timeframe
        )
        self._markprice_dir = normalized_parquet_source_dir(
            symbol=symbol, source="markprice", timeframe=timeframe
        )

    async def run(self, setup_args: Dict[str, Any]) -> Dict[str, Any]:
        symbol = str(setup_args.get("symbol") or "").upper().strip()
        start_date = str(setup_args.get("start_date") or "").strip()
        end_date = str(setup_args.get("end_date") or "").strip()
        if not symbol:
            raise ValueError("symbol is required")
        if not start_date or not end_date:
            raise ValueError("start_date and end_date are required")

        timeframe = str(setup_args.get("timeframe") or "5m").strip().lower()
        self._resolve_source_dirs(symbol=symbol, timeframe=timeframe)

        start_time_ms = self._parse_date_to_timestamp_ms(start_date, "start_date")
        end_time_ms = self._parse_date_to_timestamp_ms(end_date, "end_date")
        if start_time_ms >= end_time_ms:
            raise ValueError("start_date must be earlier than end_date")

        feature_plan_payload = setup_args.get("feature_plan")
        if not isinstance(feature_plan_payload, dict):
            raise ValueError("feature_plan must be a dict")
        artifact_profile = str(setup_args.get("artifact_profile") or "").strip().lower()
        if artifact_profile not in {"training", "backtest"}:
            raise ValueError("artifact_profile must be 'training' or 'backtest'")
        feature_columns = list(setup_args.get("feature_columns") or [])
        resolved_horizon_bars = setup_args.get("resolved_horizon_bars")
        label_spec = setup_args.get("label_spec")
        label_config: Optional[LabelingConfig] = None
        label_config_payload: Dict[str, Any] = {}
        if artifact_profile == "training":
            if not isinstance(label_spec, dict):
                raise ValueError("label_spec is required and must be a dict for the training artifact profile")
            label_config = LabelingConfig.from_spec(
                label_spec,
                timeframe=timeframe,
                resolved_horizon_bars=resolved_horizon_bars,
            )
            label_config_payload = label_config.to_dict()
        source_fields = _merge_ordered(
            _collect_feature_plan_source_fields(feature_plan_payload),
            list(label_config_payload.get("required_source_fields") or []),
        )
        uses_builtin = _feature_plan_uses_builtin_card(feature_plan_payload)

        canonical_plan_hash = str(setup_args.get("canonical_plan_hash") or "").strip()
        if not canonical_plan_hash:
            canonical_plan_hash = canonical_sha256(feature_plan_payload)
        config_hash = str(setup_args.get("config_hash") or "").strip()
        schema_version = int(setup_args.get("schema_version") or 1)
        op_catalog_version = int(setup_args.get("op_catalog_version") or 1)
        artifact_dir_raw = str(setup_args.get("artifact_dir") or "").strip()

        base_frame = self._load_base_range(
            symbol=symbol,
            start_time_ms=start_time_ms,
            end_time_ms=end_time_ms,
            requested_source_fields=source_fields,
            include_builtin_price=uses_builtin,
        )
        if base_frame.empty:
            raise ValueError("No base frame could be built from the selected sources in the given range")

        features_frame, max_lookback = evaluate_feature_plan_frame(
            base_frame=base_frame,
            feature_plan_payload=feature_plan_payload,
            feature_columns=feature_columns,
        )

        artifact_paths = self._prepare_dataset_artifacts(
            symbol=symbol,
            start_date=start_date,
            end_date=end_date,
            canonical_plan_hash=canonical_plan_hash or canonical_sha256(feature_plan_payload),
            artifact_profile=artifact_profile,
            artifact_dir_raw=artifact_dir_raw,
        )

        run_summary_path = Path(artifact_paths["run_summary_json"]).resolve()
        features_path = artifact_paths.get("features_parquet")
        labeled_path = artifact_paths.get("labeled_parquet")
        label_config_path = artifact_paths.get("label_config_json")
        label_manifest_path = artifact_paths.get("label_manifest_json")
        label_summary_path = artifact_paths.get("label_summary_json")

        label_report: Dict[str, Any] = {}
        label_preview: Dict[str, Any] = {}
        label_manifest: Dict[str, Any] = {}
        labeled_rows: List[Dict[str, Any]] = []

        if artifact_profile == "training":
            if label_config is None:
                raise RuntimeError("No label config was produced for the training artifact profile")
            label_builder = LabelBuilder(label_config)
            feature_rows = _records_json_ready(features_frame.to_dict(orient="records"))
            source_by_minute = self._build_source_by_minute(
                frame=base_frame,
                source_fields=list(label_config_payload.get("required_source_fields") or []),
            )
            labeled_rows, label_report, label_preview = label_builder.build(
                feature_rows=feature_rows,
                source_by_minute=source_by_minute,
            )
            label_manifest = {
                "label_name": str(setup_args.get("label_name") or ""),
                "label_spec_hash": label_config.label_spec_hash,
                "label_engine_version": str(label_config_payload["label_engine_version"]),
                "objective": label_config.objective,
                "output_format": label_config.output_format,
                "target_column": label_config.target_column,
                "horizon_bars": int(label_config.horizon_bars),
                "rows_total": int(label_report.get("rows_total", len(labeled_rows))),
                "rows_usable": int(label_report.get("rows_usable", 0)),
                "rows_dropped": int(label_report.get("rows_dropped", 0)),
                "class_mapping": dict(label_config.class_mapping),
                "class_distribution": dict(label_preview.get("class_distribution") or {}),
                "required_fields": list(label_config_payload.get("required_source_fields") or []),
            }
            label_summary = {
                "label_report": dict(label_report),
                "label_preview": dict(label_preview),
            }
            if not labeled_path or not label_config_path or not label_manifest_path or not label_summary_path:
                raise RuntimeError("Training artifact path set is incomplete")
            pd.DataFrame(labeled_rows).to_parquet(Path(labeled_path).resolve(), index=False)
            self._write_json(Path(label_config_path).resolve(), label_config_payload)
            self._write_json(Path(label_manifest_path).resolve(), label_manifest)
            self._write_json(Path(label_summary_path).resolve(), label_summary)
        elif artifact_profile == "backtest":
            if not features_path:
                raise RuntimeError("Backtest features_parquet path is empty")
            features_frame.to_parquet(Path(features_path).resolve(), index=False)

        self._write_json(
            run_summary_path,
            {
                "symbol": symbol,
                "start_date": start_date,
                "end_date": end_date,
                "rows_written": int(len(features_frame)),
                "labeled_rows": int(len(labeled_rows)),
                "artifact_dir": artifact_paths["artifact_dir"],
                "artifact_profile": artifact_profile,
                "canonical_plan_hash": canonical_plan_hash,
                "config_hash": config_hash,
                "schema_version": int(schema_version),
                "op_catalog_version": int(op_catalog_version),
                "label_spec_hash": label_config.label_spec_hash if label_config is not None else "",
                "label_objective": label_config.objective if label_config is not None else "",
                "label_output_format": label_config.output_format if label_config is not None else "",
            },
        )

        return {
            "rows_written": int(len(features_frame)),
            "labeled_rows": int(len(labeled_rows)),
            "first_bucket_ms": int(features_frame["timestamp"].iloc[0]) if len(features_frame) > 0 else 0,
            "last_bucket_ms": int(features_frame["timestamp"].iloc[-1]) if len(features_frame) > 0 else 0,
            "bars_in_range": int(len(base_frame)),
            "artifact_profile": artifact_profile,
            "artifact_paths": artifact_paths,
            "label_report": label_report,
            "label_preview": label_preview,
            "label_manifest": label_manifest,
        }

    def load_preview_rows(
        self,
        *,
        symbol: str,
        timeframe: str,
        feature_plan: Dict[str, Any],
        feature_columns: List[str],
        start_date: str,
        end_date: str,
        max_lookback_bars: int,
        limit: int,
    ) -> tuple[List[str], List[Dict[str, Any]]]:
        """Lightweight feature preview: read a limited window, evaluate the feature plan and
        return the first `limit` rows. Reads normalized parquet in a tf+symbol-aware way
        (same loaders as the full pipeline)."""
        symbol = str(symbol or "").upper().strip()
        timeframe = str(timeframe or "5m").strip().lower()
        if not symbol:
            raise ValueError("symbol is required")
        if not isinstance(feature_plan, dict):
            raise ValueError("feature_plan must be a dict")

        self._resolve_source_dirs(symbol=symbol, timeframe=timeframe)

        start_ms = self._parse_date_to_timestamp_ms(start_date, "start_date")
        end_ms = self._parse_date_to_timestamp_ms(end_date, "end_date")
        if end_ms <= start_ms:
            end_ms = start_ms + 24 * 60 * 60 * 1000

        warmup = max(1, int(max_lookback_bars or 1))
        limit_i = max(1, int(limit or 1))
        bars_to_read = min(max(limit_i + warmup + 20, limit_i), 5000)
        bounded_end_ms = min(end_ms, start_ms + bars_to_read * self._bar_ms)
        if bounded_end_ms <= start_ms:
            raise ValueError("The dataset train window range is empty for the preview")

        source_fields = _collect_feature_plan_source_fields(feature_plan)
        include_builtin = _feature_plan_uses_builtin_card(feature_plan)
        base_frame = self._load_base_range(
            symbol=symbol,
            start_time_ms=start_ms,
            end_time_ms=bounded_end_ms,
            requested_source_fields=source_fields,
            include_builtin_price=include_builtin,
        )
        if base_frame.empty:
            raise ValueError("No source frame could be built for the preview")

        features_frame, _ = evaluate_feature_plan_frame(
            base_frame=base_frame,
            feature_plan_payload=feature_plan,
            feature_columns=list(feature_columns),
        )
        head = features_frame.head(limit_i)
        columns = [str(col) for col in head.columns]
        rows = _records_json_ready(head.to_dict(orient="records"))
        return columns, rows

    def _load_base_range(
        self,
        *,
        symbol: str,
        start_time_ms: int,
        end_time_ms: int,
        requested_source_fields: List[str],
        include_builtin_price: bool = False,
    ) -> pd.DataFrame:
        required_fields, required_groups = self._resolve_required_source_groups(
            requested_source_fields=requested_source_fields,
            include_builtin_price=include_builtin_price,
        )
        if not required_groups:
            raise ValueError("No source node found in the feature plan")

        merged = self._build_time_grid_frame(
            symbol=symbol,
            start_time_ms=start_time_ms,
            end_time_ms=end_time_ms,
        )
        if merged.empty:
            raise ValueError(f"Could not build a {self._timeframe} grid in the given date range")

        sub_frames: Dict[str, pd.DataFrame] = {}
        if "aggtrade" in required_groups:
            sub_frames["aggtrade"] = self._load_aggtrade_range(
                symbol=symbol,
                start_time_ms=start_time_ms,
                end_time_ms=end_time_ms,
                strict_required=True,
            )
        if "metrics" in required_groups:
            sub_frames["metrics"] = self._load_metrics_range(
                symbol=symbol,
                start_time_ms=start_time_ms,
                end_time_ms=end_time_ms,
                strict_required=True,
            )
        if "markprice" in required_groups:
            sub_frames["markprice"] = self._load_markprice_range(
                symbol=symbol,
                start_time_ms=start_time_ms,
                end_time_ms=end_time_ms,
                strict_required=True,
            )

        return self._assemble_base_frame(
            time_grid=merged,
            sub_frames=sub_frames,
            required_fields=required_fields,
            required_groups=required_groups,
        )

    def _assemble_base_frame(
        self,
        *,
        time_grid: pd.DataFrame,
        sub_frames: Dict[str, pd.DataFrame],
        required_fields: set,
        required_groups: set,
    ) -> pd.DataFrame:
        """Merges the time grid + per-source-group sub-frames into a single base_frame.

        Split out so that _load_base_range (backtest, FROM DISK) and the live forward pipeline
        (from the RAM ring buffer) share the SAME assembly logic: the merge order, the metrics
        ffill (FORWARD_FILL_BY_GROUP) and the keep_columns selection live in one place.
        This makes the forward base_frame bit-identical to the backtest base_frame.
        """
        merged = time_grid
        for group in ("aggtrade", "metrics", "markprice"):
            if group in required_groups and group in sub_frames:
                merged = merged.merge(sub_frames[group], on=["timestamp", "symbol"], how="left")

        for group in sorted(required_groups):
            cols = FORWARD_FILL_BY_GROUP.get(group, [])
            if not cols:
                continue
            present = [col for col in cols if col in merged.columns]
            if not present:
                continue
            merged.loc[:, present] = merged.groupby("symbol", sort=False)[present].ffill()

        # Runtime evaluator only needs selected source columns + timestamp/symbol.
        keep_columns = ["timestamp", "symbol"] + sorted(required_fields)
        for col in keep_columns:
            if col not in merged.columns:
                merged[col] = np.nan

        merged = merged.sort_values(["timestamp", "symbol"]).drop_duplicates(
            subset=["timestamp", "symbol"], keep="last"
        )
        merged = merged.loc[:, keep_columns].reset_index(drop=True)
        return merged

    def _build_time_grid_frame(
        self,
        *,
        symbol: str,
        start_time_ms: int,
        end_time_ms: int,
    ) -> pd.DataFrame:
        step_ms = self._bar_ms
        timestamps = np.arange(int(start_time_ms), int(end_time_ms), step_ms, dtype=np.int64)
        if len(timestamps) == 0:
            return pd.DataFrame(columns=["timestamp", "symbol"])
        return pd.DataFrame(
            {
                "timestamp": timestamps,
                "symbol": pd.Series([str(symbol).upper().strip()] * len(timestamps), dtype="string"),
            }
        )

    @staticmethod
    def _resolve_required_source_groups(
        *,
        requested_source_fields: List[str],
        include_builtin_price: bool,
    ) -> tuple[set[str], set[str]]:
        required_fields = {
            str(name).strip().lower()
            for name in list(requested_source_fields or [])
            if str(name).strip()
        }
        if include_builtin_price:
            required_fields.update({"price_close", "price_high", "price_low"})

        required_groups: set[str] = set()
        unknown_fields: List[str] = []
        for field in sorted(required_fields):
            group = SOURCE_FIELD_TO_GROUP.get(field)
            if group is None:
                unknown_fields.append(field)
                continue
            required_groups.add(group)
        if unknown_fields:
            raise ValueError(f"Unknown source fields: {unknown_fields}")
        return required_fields, required_groups

    def _load_aggtrade_range(
        self,
        *,
        symbol: str,
        start_time_ms: int,
        end_time_ms: int,
        strict_required: bool = False,
    ) -> pd.DataFrame:
        if self._aggtrade_dir is None or not self._aggtrade_dir.exists() or not self._aggtrade_dir.is_dir():
            if strict_required:
                raise ValueError(f"The aggtrade source was selected but the aggtrade folder was not found: {self._aggtrade_dir}")
            self.logger.warning("aggtrade folder not found: %s", self._aggtrade_dir)
            return self._empty_source_frame(AGGTRADE_SOURCE_COLUMNS)

        frames: List[pd.DataFrame] = []
        missing_days: List[str] = []
        for day_start_ms in self._iter_day_starts(start_time_ms, end_time_ms):
            day_dt = datetime.fromtimestamp(day_start_ms / 1000, tz=timezone.utc)
            day_frame = self._load_aggtrade_day(symbol=symbol, day_dt=day_dt)
            if day_frame.empty:
                if strict_required:
                    missing_days.append(day_dt.strftime("%Y-%m-%d"))
                continue
            frames.append(day_frame)

        if strict_required and missing_days:
            preview = ", ".join(missing_days[:8])
            suffix = " ..." if len(missing_days) > 8 else ""
            raise ValueError(f"Missing aggtrade daily files: {preview}{suffix}")

        if not frames:
            if strict_required:
                raise ValueError("The aggtrade source was selected but no aggtrade rows were found in the given range")
            return self._empty_source_frame(AGGTRADE_SOURCE_COLUMNS)

        merged = pd.concat(frames, axis=0, ignore_index=True)
        merged = self._normalize_range_frame(
            frame=merged,
            start_time_ms=start_time_ms,
            end_time_ms=end_time_ms,
            source_columns=AGGTRADE_SOURCE_COLUMNS,
        )
        merged = merged.sort_values(["timestamp", "symbol"]).drop_duplicates(
            subset=["timestamp", "symbol"], keep="last"
        )
        merged = merged.reset_index(drop=True)
        return merged

    def _load_aggtrade_day(self, *, symbol: str, day_dt: datetime) -> pd.DataFrame:
        date_token = day_dt.strftime("%Y-%m-%d")
        path = self._aggtrade_dir / normalized_parquet_filename(
            symbol=symbol, source="aggtrade", timeframe=self._timeframe, date_token=date_token
        )
        if not path.exists() or not path.is_file():
            return pd.DataFrame()

        raw = pd.read_parquet(path)
        if raw is None or raw.empty:
            return pd.DataFrame()

        timestamp = self._series_to_timestamp_ms(_pick_series(raw, ["timestamp", "t", "open_time"]))
        symbol_col = _pick_series(raw, ["symbol", "s"], default=symbol)

        frame = pd.DataFrame({"timestamp": timestamp, "symbol": symbol_col})
        for raw_col, output_col in AGGTRADE_SOURCE_RENAME.items():
            frame[output_col] = pd.to_numeric(_pick_series(raw, [raw_col], default=np.nan), errors="coerce")
        frame["symbol"] = frame["symbol"].astype(str).str.upper().str.strip()
        frame = frame.dropna(subset=["timestamp"]).copy()
        return frame

    def _load_metrics_range(
        self,
        *,
        symbol: str,
        start_time_ms: int,
        end_time_ms: int,
        strict_required: bool = False,
    ) -> pd.DataFrame:
        if self._metrics_dir is None or not self._metrics_dir.exists() or not self._metrics_dir.is_dir():
            if strict_required:
                raise ValueError(f"The metrics source was selected but the metrics folder was not found: {self._metrics_dir}")
            self.logger.warning("metrics folder not found: %s", self._metrics_dir)
            return self._empty_source_frame(METRICS_SOURCE_COLUMNS)

        frames: List[pd.DataFrame] = []
        missing_days: List[str] = []
        for day_start_ms in self._iter_day_starts(start_time_ms, end_time_ms):
            day_dt = datetime.fromtimestamp(day_start_ms / 1000, tz=timezone.utc)
            day_frame = self._load_metrics_day(symbol=symbol, day_dt=day_dt)
            if day_frame.empty:
                if strict_required:
                    missing_days.append(day_dt.strftime("%Y-%m-%d"))
                continue
            frames.append(day_frame)

        if strict_required and missing_days:
            preview = ", ".join(missing_days[:8])
            suffix = " ..." if len(missing_days) > 8 else ""
            raise ValueError(f"Missing metrics daily files: {preview}{suffix}")

        if not frames:
            if strict_required:
                raise ValueError("The metrics source was selected but no metrics rows were found in the given range")
            return self._empty_source_frame(METRICS_SOURCE_COLUMNS)

        merged = pd.concat(frames, axis=0, ignore_index=True)
        merged = self._normalize_range_frame(
            frame=merged,
            start_time_ms=start_time_ms,
            end_time_ms=end_time_ms,
            source_columns=METRICS_SOURCE_COLUMNS,
        )
        merged = merged.sort_values(["timestamp", "symbol"]).drop_duplicates(
            subset=["timestamp", "symbol"], keep="last"
        )
        merged = merged.reset_index(drop=True)
        return merged

    def _load_metrics_day(self, *, symbol: str, day_dt: datetime) -> pd.DataFrame:
        date_token = day_dt.strftime("%Y-%m-%d")
        path = self._metrics_dir / normalized_parquet_filename(
            symbol=symbol, source="metrics", timeframe=self._timeframe, date_token=date_token
        )
        if not path.exists() or not path.is_file():
            return pd.DataFrame()

        raw = pd.read_parquet(path)
        if raw is None or raw.empty:
            return pd.DataFrame()

        timestamp = self._series_to_timestamp_ms(
            _pick_series(raw, ["timestamp", "event_time", "create_time", "E", "T"])
        )
        symbol_col = _pick_series(raw, ["symbol", "s"], default=symbol)

        frame = pd.DataFrame({"timestamp": timestamp, "symbol": symbol_col})
        for raw_col, output_col in METRICS_SOURCE_RENAME.items():
            frame[output_col] = pd.to_numeric(_pick_series(raw, [raw_col], default=np.nan), errors="coerce")
        frame["symbol"] = frame["symbol"].astype(str).str.upper().str.strip()
        frame = frame.dropna(subset=["timestamp"]).copy()
        return frame

    def _load_markprice_range(
        self,
        *,
        symbol: str,
        start_time_ms: int,
        end_time_ms: int,
        strict_required: bool = False,
    ) -> pd.DataFrame:
        if self._markprice_dir is None or not self._markprice_dir.exists() or not self._markprice_dir.is_dir():
            if strict_required:
                raise ValueError(f"The markprice source was selected but the markprice folder was not found: {self._markprice_dir}")
            self.logger.warning("markprice folder not found: %s", self._markprice_dir)
            return self._empty_source_frame(MARKPRICE_SOURCE_COLUMNS)

        frames: List[pd.DataFrame] = []
        missing_days: List[str] = []
        for day_start_ms in self._iter_day_starts(start_time_ms, end_time_ms):
            day_dt = datetime.fromtimestamp(day_start_ms / 1000, tz=timezone.utc)
            day_frame = self._load_markprice_day(symbol=symbol, day_dt=day_dt)
            if day_frame.empty:
                if strict_required:
                    missing_days.append(day_dt.strftime("%Y-%m-%d"))
                continue
            frames.append(day_frame)

        if strict_required and missing_days:
            preview = ", ".join(missing_days[:8])
            suffix = " ..." if len(missing_days) > 8 else ""
            raise ValueError(f"Missing markprice daily files: {preview}{suffix}")

        if not frames:
            if strict_required:
                raise ValueError("The markprice source was selected but no markprice rows were found in the given range")
            return self._empty_source_frame(MARKPRICE_SOURCE_COLUMNS)

        merged = pd.concat(frames, axis=0, ignore_index=True)
        merged = self._normalize_range_frame(
            frame=merged,
            start_time_ms=start_time_ms,
            end_time_ms=end_time_ms,
            source_columns=MARKPRICE_SOURCE_COLUMNS,
        )
        merged = merged.sort_values(["timestamp", "symbol"]).drop_duplicates(
            subset=["timestamp", "symbol"], keep="last"
        )
        merged = merged.reset_index(drop=True)
        return merged

    def _load_markprice_day(self, *, symbol: str, day_dt: datetime) -> pd.DataFrame:
        date_token = day_dt.strftime("%Y-%m-%d")
        path = self._markprice_dir / normalized_parquet_filename(
            symbol=symbol, source="markprice", timeframe=self._timeframe, date_token=date_token
        )
        if not path.exists() or not path.is_file():
            return pd.DataFrame()

        raw = pd.read_parquet(path)
        if raw is None or raw.empty:
            return pd.DataFrame()

        required_columns = [
            "timestamp",
            "symbol",
            "mark_price",
            "index_price",
            "premium_price",
            "funding_rate",
        ]
        missing = [col for col in required_columns if col not in raw.columns]
        if missing:
            raise ValueError(f"markprice parquet is missing columns: file={path.name}, missing={missing}")

        timestamp = self._series_to_timestamp_ms(raw["timestamp"])
        timestamp_numeric = pd.to_numeric(timestamp, errors="coerce")
        step_ms = self._bar_ms
        valid_ts = timestamp_numeric.dropna().astype(np.int64)
        misaligned = int((valid_ts % step_ms != 0).sum())
        if misaligned > 0:
            raise ValueError(
                f"markprice timestamps are not aligned to {self._timeframe}: file={path.name}, misaligned_rows={misaligned}"
            )

        frame = pd.DataFrame(
            {
                "timestamp": timestamp_numeric,
                "symbol": raw["symbol"],
                "mark_price": pd.to_numeric(raw["mark_price"], errors="coerce"),
                "index_price": pd.to_numeric(raw["index_price"], errors="coerce"),
                "premium_price": pd.to_numeric(raw["premium_price"], errors="coerce"),
                "funding_rate": pd.to_numeric(raw["funding_rate"], errors="coerce"),
            }
        )

        frame["symbol"] = frame["symbol"].astype(str).str.upper().str.strip()
        frame = frame.dropna(subset=["timestamp"]).copy()
        return frame

    def _normalize_range_frame(
        self,
        *,
        frame: pd.DataFrame,
        start_time_ms: int,
        end_time_ms: int,
        source_columns: List[str],
    ) -> pd.DataFrame:
        out = frame.copy()
        out["timestamp"] = self._series_to_timestamp_ms(out.get("timestamp"))
        out = out.dropna(subset=["timestamp"]).copy()
        out["timestamp"] = pd.to_numeric(out["timestamp"], errors="coerce").astype(np.int64)
        out = out[(out["timestamp"] >= int(start_time_ms)) & (out["timestamp"] < int(end_time_ms))]
        if "symbol" not in out.columns:
            out["symbol"] = ""
        out["symbol"] = out["symbol"].astype(str).str.upper().str.strip()
        for col in source_columns:
            if col not in out.columns:
                out[col] = np.nan
            out[col] = pd.to_numeric(out[col], errors="coerce")
        return out

    @staticmethod
    def _empty_source_frame(source_columns: List[str]) -> pd.DataFrame:
        return pd.DataFrame(columns=["timestamp", "symbol", *list(source_columns)])

    @staticmethod
    def _pick_label_price_column(frame: pd.DataFrame) -> str:
        candidates = ["price_close", "mark_price", "index_price"]
        for col in candidates:
            if col not in frame.columns:
                continue
            vals = pd.to_numeric(frame[col], errors="coerce")
            valid = vals.notna() & np.isfinite(vals) & (vals > 0.0)
            if bool(valid.any()):
                return col
        raise ValueError(
            "A price source is required to build labels. "
            "The feature plan must contain at least one of: price_close, mark_price, index_price"
        )

    @staticmethod
    def _build_source_by_minute(*, frame: pd.DataFrame, source_fields: List[str]) -> Dict[str, Dict[int, float]]:
        out: Dict[str, Dict[int, float]] = {}
        if frame.empty:
            return out
        for field in list(source_fields or []):
            name = str(field or "").strip()
            if not name or name not in frame.columns:
                continue
            values: Dict[int, float] = {}
            for row in frame.loc[:, ["timestamp", name]].to_dict(orient="records"):
                try:
                    ts = int(row.get("timestamp", 0))
                    value = float(row.get(name, np.nan))
                except Exception:
                    continue
                if ts <= 0 or not np.isfinite(value):
                    continue
                values[ts] = value
            out[name] = values
        return out

    @staticmethod
    def _series_to_timestamp_ms(series: Any) -> pd.Series:
        if isinstance(series, pd.Series):
            raw = series
        elif series is None:
            raw = pd.Series([], dtype="float64")
        else:
            raw = pd.Series(series)

        numeric = pd.to_numeric(raw, errors="coerce")
        if numeric.notna().any():
            return numeric

        parsed = pd.to_datetime(raw, errors="coerce", utc=True)
        timestamp_ns = parsed.astype("int64")
        timestamp_ms = (timestamp_ns // 1_000_000).astype(np.float64)
        out = pd.Series(timestamp_ms, index=raw.index)
        out = out.where(parsed.notna(), np.nan)
        return out

    @staticmethod
    def _parse_date_to_timestamp_ms(date_text: str, field_name: str) -> int:
        try:
            dt = datetime.strptime(date_text, "%d.%m.%Y")
        except Exception as exc:
            raise ValueError(f"{field_name} must be in DD.MM.YYYY format") from exc
        dt = dt.replace(hour=0, minute=0, second=0, microsecond=0, tzinfo=timezone.utc)
        return int(dt.timestamp() * 1000)

    @staticmethod
    def _iter_day_starts(start_time_ms: int, end_time_ms: int):
        cursor = int(start_time_ms)
        day_ms = 24 * 60 * 60 * 1000
        while cursor < int(end_time_ms):
            yield cursor
            cursor += day_ms

    @staticmethod
    def _sanitize_token(value: str) -> str:
        raw = str(value).strip()
        cleaned = "".join(ch if (ch.isalnum() or ch in {"-", "_", "."}) else "_" for ch in raw)
        cleaned = cleaned.strip("._")
        return cleaned or "na"

    def _prepare_dataset_artifacts(
        self,
        *,
        symbol: str,
        start_date: str,
        end_date: str,
        canonical_plan_hash: str,
        artifact_profile: str,
        artifact_dir_raw: str = "",
    ) -> Dict[str, str]:
        if artifact_dir_raw:
            artifact_dir = Path(artifact_dir_raw).expanduser().resolve()
        else:
            run_ts = datetime.now(tz=timezone.utc).strftime("%Y%m%dT%H%M%SZ")
            safe_symbol = self._sanitize_token(symbol.upper())
            safe_timeframe = self._sanitize_token(self._timeframe)
            safe_start = self._sanitize_token(start_date)
            safe_end = self._sanitize_token(end_date)
            safe_hash = self._sanitize_token(canonical_plan_hash[:12] if canonical_plan_hash else "nohash")
            run_id = f"{safe_symbol}_{safe_timeframe}_{safe_start}_to_{safe_end}_{safe_hash}_{run_ts}"
            artifact_dir = self._artifact_root / run_id
        artifact_dir.mkdir(parents=True, exist_ok=True)

        tf = self._timeframe
        artifact_paths = {
            "artifact_dir": str(artifact_dir),
            "run_summary_json": str((artifact_dir / "run_summary.json").resolve()),
        }
        if artifact_profile == "training":
            artifact_paths["labeled_parquet"] = str((artifact_dir / f"labeled_{tf}.parquet").resolve())
            artifact_paths["label_config_json"] = str((artifact_dir / "label_config.json").resolve())
            artifact_paths["label_manifest_json"] = str((artifact_dir / "label_manifest.json").resolve())
            artifact_paths["label_summary_json"] = str((artifact_dir / "label_summary.json").resolve())
        elif artifact_profile == "backtest":
            artifact_paths["features_parquet"] = str((artifact_dir / f"features_{tf}.parquet").resolve())
        else:
            raise ValueError("artifact_profile must be 'training' or 'backtest'")

        return artifact_paths

    @staticmethod
    def _write_json(path: Path, payload: Dict[str, Any]):
        target = Path(path).resolve()
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open("w", encoding="utf-8") as handle:
            json.dump(_json_ready(payload), handle, ensure_ascii=True, indent=2, sort_keys=True)
            handle.write("\n")


def _pick_series(raw: pd.DataFrame, candidates: List[str], default: Any = None) -> pd.Series:
    for candidate in candidates:
        if candidate in raw.columns:
            return raw[candidate]
    if default is None:
        return pd.Series([None] * len(raw))
    return pd.Series([default] * len(raw))


def _json_ready(value: Any) -> Any:
    if isinstance(value, dict):
        return {str(k): _json_ready(v) for k, v in value.items()}
    if isinstance(value, tuple):
        return [_json_ready(v) for v in value]
    if isinstance(value, set):
        return [_json_ready(v) for v in sorted(value, key=lambda x: str(x))]
    if isinstance(value, list):
        return [_json_ready(v) for v in value]
    if isinstance(value, (np.integer,)):
        return int(value)
    if isinstance(value, (np.floating,)):
        f = float(value)
        if np.isfinite(f):
            return f
        return None
    if isinstance(value, float):
        if np.isfinite(value):
            return value
        return None
    if hasattr(value, "item"):
        try:
            return _json_ready(value.item())
        except Exception:
            return str(value)
    return value


def _records_json_ready(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    return [_json_ready(row) for row in rows]


def _merge_ordered(*groups: List[str]) -> List[str]:
    seen = set()
    out: List[str] = []
    for group in groups:
        for item in list(group or []):
            name = str(item or "").strip()
            if not name or name in seen:
                continue
            seen.add(name)
            out.append(name)
    return out


def _build_graph_signatures(feature_plan_payload: Dict[str, Any]) -> Dict[str, str]:
    out: Dict[str, str] = {}
    cards = feature_plan_payload.get("cards")
    if not isinstance(cards, list):
        return out
    for card in cards:
        if not isinstance(card, dict):
            continue
        name = str(card.get("feature_name") or "").strip()
        if not name:
            continue
        out[name] = canonical_sha256(card)
    return out


def _collect_feature_plan_source_fields(feature_plan_payload: Dict[str, Any]) -> List[str]:
    cards = feature_plan_payload.get("cards")
    if not isinstance(cards, list):
        return []

    out: List[str] = []
    seen = set()

    def _add(name: Any) -> None:
        source_name = str(name or "").strip().lower()
        if not source_name or source_name in seen:
            return
        seen.add(source_name)
        out.append(source_name)

    for card in cards:
        if not isinstance(card, dict):
            continue
        # Builtin (talib) cards carry no source node; their required source fields come from the
        # indicator catalogs (e.g. MFI/OBV/ADOSC -> price_volume). Collect them too so the loader
        # keeps that column in base_frame; otherwise volume indicators fail at runtime.
        if str(card.get("kind") or "").strip().lower() == "builtin":
            for col in indicator_required_fields(str(card.get("builtin_key") or "")):
                _add(col)
            continue
        nodes = card.get("nodes")
        if not isinstance(nodes, list):
            continue
        for node in nodes:
            if not isinstance(node, dict):
                continue
            if str(node.get("type") or "").strip().lower() != "source":
                continue
            _add(node.get("source"))
    return out


def _feature_plan_uses_builtin_card(feature_plan_payload: Dict[str, Any]) -> bool:
    cards = feature_plan_payload.get("cards")
    if not isinstance(cards, list):
        return False
    for card in cards:
        if not isinstance(card, dict):
            continue
        if str(card.get("kind") or "").strip().lower() == "builtin":
            return True
    return False
