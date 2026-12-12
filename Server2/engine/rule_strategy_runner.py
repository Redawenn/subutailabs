import inspect
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Dict, Optional

import pandas as pd

from services.shared_contracts.strategy_engine import evaluate_compiled_strategy


class RuleStrategyRunner:
    PROGRESS_EVERY = 500

    @staticmethod
    def _to_int(value: Any, default: int = 0) -> int:
        try:
            return int(value)
        except Exception:
            return int(default)

    @staticmethod
    def _to_float(value: Any, default: float = 0.0) -> float:
        try:
            parsed = float(value)
            if pd.isna(parsed):
                return float(default)
            return float(parsed)
        except Exception:
            return float(default)

    @staticmethod
    def _parse_date_ddmmyyyy(value: str, field_name: str) -> datetime:
        try:
            return datetime.strptime(str(value).strip(), "%d.%m.%Y").replace(tzinfo=timezone.utc)
        except Exception as exc:
            raise ValueError(f"{field_name} must be in DD.MM.YYYY format") from exc

    async def run(self, setup_args: Dict[str, Any], *, logger) -> Dict[str, Any]:
        if not isinstance(setup_args, dict):
            raise ValueError("setup_args must be a dict")

        strategy_payload = setup_args.get("strategy_payload")
        if not isinstance(strategy_payload, dict):
            raise ValueError("strategy_payload is required and must be a dict")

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

        required_features = [str(item) for item in list(setup_args.get("required_features") or []) if str(item).strip()]
        feature_columns = [str(item) for item in list(setup_args.get("feature_columns") or []) if str(item).strip()]
        feature_set = sorted(set(required_features or feature_columns))
        if not feature_set:
            raise ValueError("A rule strategy needs at least one feature column")

        decision_cfg = dict(setup_args.get("decision") or {})
        holding_bars = max(1, self._to_int(setup_args.get("holding_bars"), default=3))
        fee_bps = self._to_float(decision_cfg.get("fee_bps"), default=0.0)
        spread_bps = self._to_float(decision_cfg.get("spread_bps"), default=0.0)
        slippage_bps = self._to_float(decision_cfg.get("slippage_bps"), default=0.0)
        est_cost_bps = float(fee_bps + spread_bps + slippage_bps)

        on_signal_raw = setup_args.get("on_signal")
        on_signal: Optional[Callable[[Dict[str, Any]], Any]] = None
        if on_signal_raw is not None:
            if not callable(on_signal_raw):
                raise ValueError("on_signal must be callable")
            on_signal = on_signal_raw

        df = pd.read_parquet(features_parquet_path)
        required_cols = ["timestamp", "symbol"] + list(feature_set)
        missing_cols = [col for col in required_cols if col not in df.columns]
        if missing_cols:
            raise ValueError(f"Rule strategy dataset is missing required columns: {missing_cols}")

        df = df.loc[:, required_cols].copy()
        df["timestamp"] = pd.to_numeric(df["timestamp"], errors="coerce")
        df = df.dropna(subset=["timestamp"]).copy()
        df["timestamp"] = df["timestamp"].astype("int64")
        df["symbol"] = df["symbol"].astype(str).str.upper().str.strip()
        for column in feature_set:
            df[column] = pd.to_numeric(df[column], errors="coerce").fillna(0.0)

        if symbol_filter:
            df = df[df["symbol"] == symbol_filter]
        if start_ts_ms is not None:
            df = df[df["timestamp"] >= int(start_ts_ms)]
        if end_ts_ms_exclusive is not None:
            df = df[df["timestamp"] < int(end_ts_ms_exclusive)]
        df = df.sort_values(["timestamp", "symbol"]).reset_index(drop=True)

        rows_total = int(len(df))
        processed = 0
        published = 0
        dropped = 0
        long_count = 0
        short_count = 0
        exit_count = 0
        hold_count = 0
        previous_row: Optional[Dict[str, Any]] = None

        for row in df.itertuples(index=False):
            processed += 1
            try:
                current_row = {column: self._to_float(getattr(row, column), default=0.0) for column in feature_set}
                signal_eval = evaluate_compiled_strategy(
                    compiled_strategy=strategy_payload,
                    current_row=current_row,
                    previous_row=previous_row,
                )
                action = int(signal_eval.get("action") or 0)
                signal_name = str(signal_eval.get("signal") or "HOLD").strip().upper()
                if action > 0:
                    long_count += 1
                elif action < 0:
                    short_count += 1
                elif signal_name == "EXIT":
                    exit_count += 1
                else:
                    hold_count += 1

                payload = {
                    "data_type": "decision_signal",
                    "timeframe": timeframe,
                    "service": "strategyengine",
                    "mode": "replay",
                    "source_mode": "rule_based",
                    "timestamp": int(self._to_int(getattr(row, "timestamp", 0), default=0)),
                    "symbol": str(getattr(row, "symbol", "")).upper().strip(),
                    "action": int(action),
                    "signal": signal_name,
                    "holding_bars": int(holding_bars),
                    "fee_bps": float(fee_bps),
                    "spread_bps": float(spread_bps),
                    "slippage_bps": float(slippage_bps),
                    "est_cost_bps": float(est_cost_bps),
                    "decision_params_source": "rule_strategy",
                }

                if on_signal is not None:
                    result = on_signal(dict(payload))
                    if inspect.isawaitable(result):
                        await result
                published += 1
                previous_row = current_row
            except Exception:
                dropped += 1

            if processed % int(self.PROGRESS_EVERY) == 0:
                logger.info(
                    "RuleStrategy replay progress - processed=%s/%s, published=%s, dropped=%s",
                    processed,
                    rows_total,
                    published,
                    dropped,
                )

        return {
            "mode": "rule_based_replay",
            "rows_total": int(rows_total),
            "processed_count": int(processed),
            "published_count": int(published),
            "dropped_count": int(dropped),
            "long_count": int(long_count),
            "short_count": int(short_count),
            "exit_count": int(exit_count),
            "hold_count": int(hold_count),
            "buffer_bps_effective_default": self._to_float(decision_cfg.get("buffer_bps"), default=0.0),
            "min_edge_score_effective_default": self._to_float(decision_cfg.get("min_edge_score"), default=0.0),
            "unc_floor_bps_effective_default": self._to_float(decision_cfg.get("unc_floor_bps"), default=0.0),
            "fee_bps_effective_default": float(fee_bps),
            "spread_bps_effective_default": float(spread_bps),
            "slippage_bps_effective_default": float(slippage_bps),
            "decision_params_source": "rule_strategy",
        }
