import math
from typing import Any, Dict, List, Tuple

import numpy as np

from .label_config import LabelingConfig


class LabelBuilder:
    def __init__(self, config: LabelingConfig):
        self.config = config
        self.spec = config.spec

    @staticmethod
    def _safe_float(value: Any, default: float = 0.0) -> float:
        try:
            out = float(value)
        except Exception:
            return default
        if not math.isfinite(out):
            return default
        return out

    @staticmethod
    def _ret_value(now: float, future: float, return_type: str) -> float:
        if now <= 0.0 or future <= 0.0:
            return 0.0
        if return_type == "percent_return":
            return float((future / now) - 1.0) * 10_000.0
        return float(math.log(future / now) * 10_000.0)

    @staticmethod
    def _ret_fraction(now: float, future: float, return_type: str) -> float:
        if now <= 0.0 or future <= 0.0:
            return 0.0
        if return_type == "percent_return":
            return float((future / now) - 1.0)
        return float(math.log(future / now))

    def build(
        self,
        feature_rows: List[Dict[str, Any]],
        source_by_minute: Dict[str, Dict[int, float]],
    ) -> Tuple[List[Dict[str, Any]], Dict[str, Any], Dict[str, Any]]:
        objective = self.config.objective
        if objective == "future_return":
            rows = self._build_future_return(feature_rows, source_by_minute)
        elif objective == "direction":
            rows = self._build_direction(feature_rows, source_by_minute)
        elif objective in {"long_tp_sl_outcome", "short_tp_sl_outcome"}:
            rows = self._build_tp_sl(feature_rows, source_by_minute)
        else:
            raise ValueError(f"Unsupported label objective: {objective}")

        report = self._build_report(rows, input_rows=len(feature_rows))
        preview = self._build_preview(rows, report)
        return rows, report, preview

    def _build_future_return(
        self,
        feature_rows: List[Dict[str, Any]],
        source_by_minute: Dict[str, Dict[int, float]],
    ) -> List[Dict[str, Any]]:
        price_source = str(self.spec["price_source"])
        price_by_ts = source_by_minute.get(price_source, {})
        horizon = int(self.config.horizon_bars)
        bar_ms = self.config.bar_ms
        return_type = str(self.spec["return_type"])
        compare = self.spec.get("compare") if isinstance(self.spec.get("compare"), dict) else {}
        from_offset = 1 if str(compare.get("from")) == "open_t_plus_1" else 0

        labeled: List[Dict[str, Any]] = []
        for row in sorted(feature_rows, key=lambda r: int(r.get("timestamp", 0))):
            ts = int(row.get("timestamp", 0) or 0)
            # The window is entry-relative: entry from_ts (t+1 for the broker), exit entry+horizon.
            from_ts = ts + from_offset * bar_ms
            to_ts = from_ts + horizon * bar_ms
            price_now = self._safe_float(price_by_ts.get(from_ts), 0.0)
            price_future = self._safe_float(price_by_ts.get(to_ts), 0.0)
            if ts <= 0 or price_now <= 0.0 or price_future <= 0.0:
                labeled.append(self._invalid_row(row, "missing_future_price"))
                continue
            label = self._ret_value(price_now, price_future, return_type)
            enriched = self._valid_row(row, label)
            enriched["future_return_bps"] = float(label)
            enriched["source_price_t"] = float(price_now)
            enriched["source_price_t_plus_h"] = float(price_future)
            enriched["y_ret_primary_bps"] = float(enriched["future_return_bps"])
            labeled.append(enriched)
        return labeled

    def _build_direction(
        self,
        feature_rows: List[Dict[str, Any]],
        source_by_minute: Dict[str, Dict[int, float]],
    ) -> List[Dict[str, Any]]:
        price_source = str(self.spec["price_source"])
        price_by_ts = source_by_minute.get(price_source, {})
        horizon = int(self.config.horizon_bars)
        bar_ms = self.config.bar_ms
        return_type = str(self.spec["return_type"])
        direction_mode = str(self.spec["direction_mode"])
        upper = float(self.spec["upper_threshold"])
        lower = float(self.spec["lower_threshold"])
        # Parity: entry at entry_ts (t+1 for the broker), the future window is entry-relative.
        entry_offset = int(self.spec.get("entry_offset_bars") or 1)

        labeled: List[Dict[str, Any]] = []
        for row in sorted(feature_rows, key=lambda r: int(r.get("timestamp", 0))):
            ts = int(row.get("timestamp", 0) or 0)
            entry_ts = ts + entry_offset * bar_ms
            price_now = self._safe_float(price_by_ts.get(entry_ts), 0.0)
            price_future = self._safe_float(price_by_ts.get(entry_ts + horizon * bar_ms), 0.0)
            if ts <= 0 or price_now <= 0.0 or price_future <= 0.0:
                labeled.append(self._invalid_row(row, "missing_future_price"))
                continue

            ret_fraction = self._ret_fraction(price_now, price_future, return_type)
            ret_bps = self._ret_value(price_now, price_future, return_type)
            direction = 0
            if ret_fraction > upper:
                direction = 1
            elif ret_fraction < lower:
                direction = -1

            if direction_mode == "three_class":
                label = direction
                class_name = {1: "long", 0: "neutral", -1: "short"}[direction]
            elif direction_mode == "binary_long":
                label = 1 if direction == 1 else 0
                class_name = "long" if label == 1 else "not_long"
            elif direction_mode == "binary_short":
                label = 1 if direction == -1 else 0
                class_name = "short" if label == 1 else "not_short"
            else:
                if direction == 0:
                    labeled.append(self._invalid_row(row, "neutral_dropped"))
                    continue
                label = 1 if direction == 1 else 0
                class_name = "long" if label == 1 else "short"

            enriched = self._valid_row(row, label)
            enriched["future_return_bps"] = float(ret_bps)
            enriched["class_name"] = class_name
            enriched["y_ret_primary_bps"] = float(ret_bps)
            labeled.append(enriched)
        return labeled

    def _build_tp_sl(
        self,
        feature_rows: List[Dict[str, Any]],
        source_by_minute: Dict[str, Dict[int, float]],
    ) -> List[Dict[str, Any]]:
        side = str(self.spec["side"])
        output_format = self.config.output_format
        entry = self.spec.get("entry") if isinstance(self.spec.get("entry"), dict) else {}
        entry_source = str(entry.get("source") or "price_close")
        entry_offset = int(entry.get("offset_bars") or 0)
        entry_by_ts = source_by_minute.get(entry_source, {})
        high_by_ts = source_by_minute.get("price_high", {})
        low_by_ts = source_by_minute.get("price_low", {})
        horizon = int(self.config.horizon_bars)
        bar_ms = self.config.bar_ms
        tp_value = float(self.spec["take_profit"]["value"])
        sl_value = float(self.spec["stop_loss"]["value"])
        no_touch_policy = str(self.spec["no_touch_policy"])
        tie_break_policy = str(self.spec["tie_break_policy"])

        labeled: List[Dict[str, Any]] = []
        for row in sorted(feature_rows, key=lambda r: int(r.get("timestamp", 0))):
            ts = int(row.get("timestamp", 0) or 0)
            entry_ts = ts + entry_offset * bar_ms
            entry_price = self._safe_float(entry_by_ts.get(entry_ts), 0.0)
            if ts <= 0 or entry_price <= 0.0:
                labeled.append(self._invalid_row(row, "missing_entry_price"))
                continue

            if side == "long":
                tp_price = entry_price * (1.0 + tp_value)
                sl_price = entry_price * (1.0 - sl_value)
            else:
                tp_price = entry_price * (1.0 - tp_value)
                sl_price = entry_price * (1.0 + sl_value)

            hit_type = "timeout"
            hit_bar = 0
            ambiguous = False
            mfe = 0.0
            mae = 0.0
            missing_future = False
            # Hold window [entry, exit) = includes the entry bar (entering at the open keeps us in the
            # position for that bar), excludes the exit bar. Identical to the broker's iter_bars.
            for bar in range(0, horizon):
                bar_ts = entry_ts + bar * bar_ms
                high = self._safe_float(high_by_ts.get(bar_ts), 0.0)
                low = self._safe_float(low_by_ts.get(bar_ts), 0.0)
                if high <= 0.0 or low <= 0.0:
                    missing_future = True
                    break

                if side == "long":
                    mfe = max(mfe, ((high / entry_price) - 1.0) * 10_000.0)
                    mae = min(mae, ((low / entry_price) - 1.0) * 10_000.0)
                    tp_hit = high >= tp_price
                    sl_hit = low <= sl_price
                else:
                    mfe = max(mfe, ((entry_price / low) - 1.0) * 10_000.0)
                    mae = min(mae, (1.0 - (entry_price / high)) * 10_000.0)
                    tp_hit = low <= tp_price
                    sl_hit = high >= sl_price

                if tp_hit and sl_hit:
                    ambiguous = True
                    hit_bar = bar
                    if tie_break_policy == "keep_ambiguous":
                        hit_type = "ambiguous"
                    elif tie_break_policy == "drop_ambiguous":
                        labeled.append(self._invalid_row(row, "ambiguous_dropped"))
                        hit_type = ""
                    elif tie_break_policy == "optimistic_tp_wins":
                        hit_type = "tp_first"
                    else:
                        hit_type = "sl_first"
                    break
                if tp_hit:
                    hit_type = "tp_first"
                    hit_bar = bar
                    break
                if sl_hit:
                    hit_type = "sl_first"
                    hit_bar = bar
                    break

            if not hit_type:
                continue
            if missing_future:
                labeled.append(self._invalid_row(row, "missing_future_bar"))
                continue

            label = self._tp_sl_label(
                hit_type=hit_type,
                output_format=output_format,
                no_touch_policy=no_touch_policy,
            )
            if label is None:
                labeled.append(self._invalid_row(row, "no_touch_dropped"))
                continue

            enriched = self._valid_row(row, label)
            enriched["entry_price"] = float(entry_price)
            enriched["tp_price"] = float(tp_price)
            enriched["sl_price"] = float(sl_price)
            enriched["hit_type"] = hit_type
            enriched["hit_bar"] = int(hit_bar)
            enriched["mfe_bps"] = float(mfe)
            enriched["mae_bps"] = float(mae)
            enriched["ambiguous"] = bool(ambiguous)
            labeled.append(enriched)
        return labeled

    @staticmethod
    def _tp_sl_label(*, hit_type: str, output_format: str, no_touch_policy: str):
        if output_format == "binary_classification":
            if hit_type == "tp_first":
                return 1
            if hit_type == "sl_first":
                return 0
            if no_touch_policy == "map_to_loss":
                return 0
            return None
        if output_format == "three_class_classification":
            if hit_type == "tp_first":
                return 1
            if hit_type == "sl_first":
                return -1
            return 0
        if hit_type == "sl_first":
            return 0
        if hit_type == "timeout":
            return 1
        if hit_type == "tp_first":
            return 2
        if hit_type == "ambiguous":
            return 3
        return None

    def _valid_row(self, row: Dict[str, Any], label: Any) -> Dict[str, Any]:
        enriched = dict(row)
        enriched["label"] = label
        enriched["valid"] = True
        enriched["drop_reason"] = ""
        enriched["sample_weight"] = float(enriched.get("sample_weight") or 1.0)
        enriched["est_cost_bps"] = float(enriched.get("est_cost_bps") or 0.0)
        enriched["primary_horizon_bars"] = int(self.config.horizon_bars)
        enriched["primary_target_name"] = str(self.config.target_column)
        enriched["label_objective"] = self.config.objective
        enriched["label_output_format"] = self.config.output_format
        return enriched

    def _invalid_row(self, row: Dict[str, Any], reason: str) -> Dict[str, Any]:
        enriched = dict(row)
        enriched["label"] = np.nan
        enriched["valid"] = False
        enriched["drop_reason"] = str(reason)
        enriched["sample_weight"] = float(enriched.get("sample_weight") or 1.0)
        enriched["est_cost_bps"] = float(enriched.get("est_cost_bps") or 0.0)
        enriched["primary_horizon_bars"] = int(self.config.horizon_bars)
        enriched["primary_target_name"] = str(self.config.target_column)
        enriched["label_objective"] = self.config.objective
        enriched["label_output_format"] = self.config.output_format
        return enriched

    def _build_report(self, rows: List[Dict[str, Any]], *, input_rows: int) -> Dict[str, Any]:
        usable = [row for row in rows if bool(row.get("valid"))]
        dropped = [row for row in rows if not bool(row.get("valid"))]
        class_counts: Dict[str, int] = {}
        if self.config.output_format != "regression":
            for row in usable:
                key = str(int(float(row.get("label", 0))))
                class_counts[key] = class_counts.get(key, 0) + 1
        drop_reasons: Dict[str, int] = {}
        for row in dropped:
            reason = str(row.get("drop_reason") or "unknown")
            drop_reasons[reason] = drop_reasons.get(reason, 0) + 1
        return {
            "input_rows": int(input_rows),
            "rows_total": int(len(rows)),
            "rows_usable": int(len(usable)),
            "rows_dropped": int(len(dropped)),
            "drop_reasons": drop_reasons,
            "label_spec_hash": self.config.label_spec_hash,
            "objective": self.config.objective,
            "output_format": self.config.output_format,
            "target_column": self.config.target_column,
            "primary_target_name": self.config.target_column,
            "primary_horizon_bars": int(self.config.horizon_bars),
            "class_mapping": self.config.class_mapping,
            "class_counts": class_counts,
        }

    def _build_preview(self, rows: List[Dict[str, Any]], report: Dict[str, Any]) -> Dict[str, Any]:
        usable = [row for row in rows if bool(row.get("valid"))]
        payload = dict(report)
        if self.config.output_format == "regression":
            values = np.asarray([self._safe_float(row.get("label"), np.nan) for row in usable], dtype=np.float64)
            values = values[np.isfinite(values)]
            if values.size:
                payload["target_stats"] = {
                    "mean": float(np.mean(values)),
                    "std": float(np.std(values)),
                    "min": float(np.min(values)),
                    "max": float(np.max(values)),
                    "p05": float(np.percentile(values, 5)),
                    "p50": float(np.percentile(values, 50)),
                    "p95": float(np.percentile(values, 95)),
                }
        else:
            total = max(1, int(len(usable)))
            payload["class_distribution"] = {
                str(key): float(value) / float(total)
                for key, value in dict(report.get("class_counts") or {}).items()
            }
        return payload
