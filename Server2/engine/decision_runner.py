import json
import math
from pathlib import Path
from typing import Any, Dict, Optional

try:
    from settings import (
        DEFAULT_BUFFER_BPS,
        DEFAULT_FEE_BPS,
        DEFAULT_HOLDING_BARS,
        DEFAULT_INPUT_TOPIC,
        DEFAULT_MIN_CONFIDENCE,
        DEFAULT_MIN_EDGE_SCORE,
        DEFAULT_MODEL_ARTIFACT_ROOT,
        DEFAULT_OUTPUT_TOPIC,
        DEFAULT_SLIPPAGE_BPS,
        DEFAULT_SPREAD_BPS,
        DEFAULT_UNC_FLOOR_BPS,
        LOG_EACH_DECISION,
        LOG_PROGRESS_EVERY,
        REPLAY_LOG_PROGRESS_EVERY,
    )
    from logging_runtime import get_logger
except (ModuleNotFoundError, ImportError):
    from engine.settings import (
        DEFAULT_BUFFER_BPS,
        DEFAULT_FEE_BPS,
        DEFAULT_HOLDING_BARS,
        DEFAULT_INPUT_TOPIC,
        DEFAULT_MIN_CONFIDENCE,
        DEFAULT_MIN_EDGE_SCORE,
        DEFAULT_MODEL_ARTIFACT_ROOT,
        DEFAULT_OUTPUT_TOPIC,
        DEFAULT_SLIPPAGE_BPS,
        DEFAULT_SPREAD_BPS,
        DEFAULT_UNC_FLOOR_BPS,
        LOG_EACH_DECISION,
        LOG_PROGRESS_EVERY,
        REPLAY_LOG_PROGRESS_EVERY,
    )
    from engine.logging_runtime import get_logger


class DecisionRunner:
    EPS = 1e-9

    def __init__(self):
        self.logger = get_logger(__name__)
        self.input_topic = DEFAULT_INPUT_TOPIC
        self.output_topic = DEFAULT_OUTPUT_TOPIC

        self.buffer_bps_override: Optional[float] = None
        self.min_edge_score_override: Optional[float] = None
        self.min_confidence_override: Optional[float] = None
        self.unc_floor_bps_override: Optional[float] = None
        self.fee_bps_override: Optional[float] = None
        self.spread_bps_override: Optional[float] = None
        self.slippage_bps_override: Optional[float] = None
        # Post-cost EV gate parameters for classification (from the label spec).
        # tp_sl: tp_bps/sl_bps; direction: upper/lower threshold (bps). None => no EV gate for that type.
        self.ev_tp_bps: Optional[float] = None
        self.ev_sl_bps: Optional[float] = None
        self.ev_upper_threshold_bps: Optional[float] = None
        self.ev_lower_threshold_bps: Optional[float] = None

        self.default_fee_bps = float(DEFAULT_FEE_BPS)
        self.default_spread_bps = float(DEFAULT_SPREAD_BPS)
        self.default_slippage_bps = float(DEFAULT_SLIPPAGE_BPS)
        self.model_artifact_root = Path(DEFAULT_MODEL_ARTIFACT_ROOT).resolve()
        self.model_artifact_dir: Optional[Path] = None
        self.model_runtime_defaults: Dict[str, Any] = {
            "source": "default",
            "artifact_dir": None,
            "model_id": None,
            "buffer_bps": None,
            "min_edge_score": None,
            "min_confidence": None,
            "unc_floor_bps": None,
            "fee_bps": None,
            "spread_bps": None,
            "slippage_bps": None,
        }

        self.started = False
        self.processed_count = 0
        self.dropped_count = 0
        self.published_count = 0

    @staticmethod
    def _to_json_log(obj: Dict[str, Any]) -> str:
        try:
            return json.dumps(obj, separators=(",", ":"), ensure_ascii=False, default=str)
        except Exception:
            return str(obj)

    def _log_decision_detail(
        self,
        *,
        input_payload: Dict[str, Any],
        output_payload: Dict[str, Any],
    ) -> None:
        if not LOG_EACH_DECISION:
            return
        detail = {
            "input_topic": self.input_topic,
            "output_topic": self.output_topic,
            "processed_count": int(self.processed_count),
            "published_count": int(self.published_count),
            "dropped_count": int(self.dropped_count),
            "source_mode": output_payload.get("source_mode"),
            "symbol": output_payload.get("symbol"),
            "timestamp": output_payload.get("timestamp"),
            "model_id": output_payload.get("model_id"),
            "action": output_payload.get("action"),
            "side": output_payload.get("side"),
            "reason_code": output_payload.get("reason_code"),
            "pass_edge": output_payload.get("pass_edge"),
            "pass_score": output_payload.get("pass_score"),
            "pred_ret_bps": output_payload.get("pred_ret_bps"),
            "pred_unc_bps": output_payload.get("pred_unc_bps"),
            "est_cost_bps": output_payload.get("est_cost_bps"),
            "net_edge_bps": output_payload.get("net_edge_bps"),
            "edge_score": output_payload.get("edge_score"),
            "buffer_bps": output_payload.get("buffer_bps"),
            "min_edge_score": output_payload.get("min_edge_score"),
            "decision_params_source": output_payload.get("decision_params_source"),
            "decision_params_artifact_dir": output_payload.get("decision_params_artifact_dir"),
            "raw_prediction": input_payload,
        }
        self.logger.info(f"DECISION_DETAIL|{self._to_json_log(detail)}")

    async def configure(self, setup_args: Dict[str, Any]) -> Dict[str, Any]:
        if self.started:
            raise ValueError("DecisionEngine setup cannot be changed while it is running")

        if not isinstance(setup_args, dict):
            raise ValueError("setup_args must be a dict")

        input_topic_raw = setup_args.get("input_topic")
        output_topic_raw = setup_args.get("output_topic")
        input_topic = (
            str(input_topic_raw).strip()
            if (input_topic_raw is not None and str(input_topic_raw).strip())
            else DEFAULT_INPUT_TOPIC
        )
        output_topic = (
            str(output_topic_raw).strip()
            if (output_topic_raw is not None and str(output_topic_raw).strip())
            else DEFAULT_OUTPUT_TOPIC
        )

        buffer_bps = self._as_optional_float(setup_args.get("buffer_bps"), field_name="buffer_bps")
        min_edge_score = self._as_optional_float(
            setup_args.get("min_edge_score"),
            field_name="min_edge_score",
        )
        min_confidence = self._as_optional_float(
            setup_args.get("min_confidence"),
            field_name="min_confidence",
        )
        unc_floor_bps = self._as_optional_float(
            setup_args.get("unc_floor_bps"),
            field_name="unc_floor_bps",
        )
        fee_bps = self._as_optional_float(setup_args.get("fee_bps"), field_name="fee_bps")
        spread_bps = self._as_optional_float(
            setup_args.get("spread_bps"),
            field_name="spread_bps",
        )
        slippage_bps = self._as_optional_float(
            setup_args.get("slippage_bps"),
            field_name="slippage_bps",
        )
        if buffer_bps is not None and buffer_bps < 0:
            raise ValueError("buffer_bps must not be negative")
        if min_edge_score is not None and min_edge_score < 0:
            raise ValueError("min_edge_score must not be negative")
        if min_confidence is not None and not (0.0 <= min_confidence <= 1.0):
            raise ValueError("min_confidence must be between 0 and 1")
        if unc_floor_bps is not None and unc_floor_bps <= 0:
            raise ValueError("unc_floor_bps must be positive")
        if fee_bps is not None and fee_bps < 0:
            raise ValueError("fee_bps must not be negative")
        if spread_bps is not None and spread_bps < 0:
            raise ValueError("spread_bps must not be negative")
        if slippage_bps is not None and slippage_bps < 0:
            raise ValueError("slippage_bps must not be negative")

        missing_required = []
        if buffer_bps is None:
            missing_required.append("buffer_bps")
        if min_edge_score is None:
            missing_required.append("min_edge_score")
        if unc_floor_bps is None:
            missing_required.append("unc_floor_bps")
        if fee_bps is None:
            missing_required.append("fee_bps")
        if spread_bps is None:
            missing_required.append("spread_bps")
        if slippage_bps is None:
            missing_required.append("slippage_bps")
        if missing_required:
            raise ValueError(
                "Decision config is missing required fields: " + ", ".join(missing_required)
            )

        model_artifact_dir_raw = str(setup_args.get("model_artifact_dir") or "").strip()
        resolved_artifact_dir = self._resolve_model_artifact_dir(model_artifact_dir_raw)

        self.input_topic = input_topic
        self.output_topic = output_topic
        self.buffer_bps_override = buffer_bps
        self.min_edge_score_override = min_edge_score
        self.min_confidence_override = min_confidence
        self.unc_floor_bps_override = unc_floor_bps
        self.fee_bps_override = fee_bps
        self.spread_bps_override = spread_bps
        self.slippage_bps_override = slippage_bps
        # Classification EV gate parameters (optional; the EV gate is disabled when missing).
        self.ev_tp_bps = self._as_optional_float(setup_args.get("ev_tp_bps"), field_name="ev_tp_bps")
        self.ev_sl_bps = self._as_optional_float(setup_args.get("ev_sl_bps"), field_name="ev_sl_bps")
        self.ev_upper_threshold_bps = self._as_optional_float(
            setup_args.get("ev_upper_threshold_bps"), field_name="ev_upper_threshold_bps"
        )
        self.ev_lower_threshold_bps = self._as_optional_float(
            setup_args.get("ev_lower_threshold_bps"), field_name="ev_lower_threshold_bps"
        )
        self.model_artifact_dir = resolved_artifact_dir
        self.model_runtime_defaults = {
            "source": "run_config",
            "artifact_dir": str(resolved_artifact_dir) if resolved_artifact_dir is not None else None,
            "model_id": str(resolved_artifact_dir.name) if resolved_artifact_dir is not None else None,
            "buffer_bps": float(buffer_bps),
            "min_edge_score": float(min_edge_score),
            "min_confidence": float(min_confidence) if min_confidence is not None else None,
            "unc_floor_bps": float(unc_floor_bps),
            "fee_bps": float(fee_bps),
            "spread_bps": float(spread_bps),
            "slippage_bps": float(slippage_bps),
        }

        self.processed_count = 0
        self.dropped_count = 0
        self.published_count = 0

        effective_fee_bps = self._resolve_threshold(
            override=self.fee_bps_override,
            payload_value=None,
            artifact_value=self.model_runtime_defaults.get("fee_bps"),
            default_value=self.default_fee_bps,
            min_value=0.0,
        )
        effective_spread_bps = self._resolve_threshold(
            override=self.spread_bps_override,
            payload_value=None,
            artifact_value=self.model_runtime_defaults.get("spread_bps"),
            default_value=self.default_spread_bps,
            min_value=0.0,
        )
        effective_slippage_bps = self._resolve_threshold(
            override=self.slippage_bps_override,
            payload_value=None,
            artifact_value=self.model_runtime_defaults.get("slippage_bps"),
            default_value=self.default_slippage_bps,
            min_value=0.0,
        )
        effective_buffer_bps = self._resolve_threshold(
            override=self.buffer_bps_override,
            payload_value=None,
            artifact_value=self.model_runtime_defaults.get("buffer_bps"),
            default_value=DEFAULT_BUFFER_BPS,
            min_value=0.0,
        )
        effective_min_edge_score = self._resolve_threshold(
            override=self.min_edge_score_override,
            payload_value=None,
            artifact_value=self.model_runtime_defaults.get("min_edge_score"),
            default_value=DEFAULT_MIN_EDGE_SCORE,
            min_value=0.0,
        )
        effective_min_confidence = self._resolve_threshold(
            override=self.min_confidence_override,
            payload_value=None,
            artifact_value=self.model_runtime_defaults.get("min_confidence"),
            default_value=DEFAULT_MIN_CONFIDENCE,
            min_value=0.0,
        )
        effective_unc_floor_bps = self._resolve_threshold(
            override=self.unc_floor_bps_override,
            payload_value=None,
            artifact_value=self.model_runtime_defaults.get("unc_floor_bps"),
            default_value=DEFAULT_UNC_FLOOR_BPS,
            min_value=self.EPS,
        )

        return {
            "input_topic": self.input_topic,
            "output_topic": self.output_topic,
            "buffer_bps_override": self.buffer_bps_override,
            "min_edge_score_override": self.min_edge_score_override,
            "min_confidence_override": self.min_confidence_override,
            "unc_floor_bps_override": self.unc_floor_bps_override,
            "fee_bps_override": self.fee_bps_override,
            "spread_bps_override": self.spread_bps_override,
            "slippage_bps_override": self.slippage_bps_override,
            "buffer_bps_effective_default": float(effective_buffer_bps),
            "min_edge_score_effective_default": float(effective_min_edge_score),
            "min_confidence_effective_default": float(effective_min_confidence),
            "unc_floor_bps_effective_default": float(effective_unc_floor_bps),
            "fee_bps_effective_default": float(effective_fee_bps),
            "spread_bps_effective_default": float(effective_spread_bps),
            "slippage_bps_effective_default": float(effective_slippage_bps),
            "model_artifact_dir": str(self.model_artifact_dir) if self.model_artifact_dir else None,
            "decision_params_source": str(self.model_runtime_defaults.get("source", "default")),
            "cost_mode": "fixed",
        }

    async def start(self):
        if self.started:
            return
        self.started = True
        self.logger.info(
            "DecisionEngine local start completed - "
            f"input_topic={self.input_topic}, output_topic={self.output_topic}"
        )
        self.logger.info(
            "DecisionEngine progress config - "
            f"live_every={LOG_PROGRESS_EVERY}, replay_every={REPLAY_LOG_PROGRESS_EVERY}"
        )

    async def stop(self):
        if not self.started:
            return
        self.started = False

    async def process_prediction_payload(
        self,
        payload: Dict[str, Any],
        *,
        source_topic: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        event_data: Dict[str, Any] = {"data": dict(payload or {})}
        if source_topic is not None and str(source_topic).strip():
            event_data["msg_subject"] = str(source_topic).strip()
        return await self.handle_prediction_event(event_data)

    @staticmethod
    def _looks_like_prediction(payload: Any) -> bool:
        if not isinstance(payload, dict):
            return False
        return ("pred_ret_bps" in payload) and ("pred_unc_bps" in payload)

    @classmethod
    def _extract_payload(cls, event_data: Any) -> Optional[Dict[str, Any]]:
        if not isinstance(event_data, dict):
            return None

        raw_data = event_data.get("data", event_data)
        if cls._looks_like_prediction(raw_data):
            return raw_data
        if isinstance(raw_data, dict):
            nested = raw_data.get("data")
            if cls._looks_like_prediction(nested):
                return nested

        payload = event_data.get("payload")
        if cls._looks_like_prediction(payload):
            return payload

        return None

    async def handle_prediction_event(self, event_data: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        self.processed_count += 1
        try:
            payload = self._extract_payload(event_data)
            if payload is None:
                self.dropped_count += 1
                return None

            output_payload = self._build_decision_payload(payload=payload, event_data=event_data)
            if output_payload is None:
                self.dropped_count += 1
                return None

            self.published_count += 1
            self._log_decision_detail(input_payload=payload, output_payload=output_payload)

            source_mode = str(payload.get("mode", "")).strip().lower()
            progress_every = REPLAY_LOG_PROGRESS_EVERY if source_mode == "replay" else LOG_PROGRESS_EVERY
            if self.processed_count % progress_every == 0:
                self.logger.info(
                    "DecisionEngine progress - "
                    f"processed={self.processed_count}, published={self.published_count}, "
                    f"dropped={self.dropped_count}, input_topic={self.input_topic}, "
                    f"output_topic={self.output_topic}, source_mode={source_mode or 'unknown'}, "
                    f"progress_every={progress_every}"
                )
            return output_payload
        except Exception as exc:
            self.dropped_count += 1
            self.logger.error(f"Decision event processing error: {exc}")
            self.logger.exception(exc)
            return None

    def _build_decision_payload(self, payload: Dict[str, Any], event_data: Dict[str, Any]) -> Optional[Dict[str, Any]]:
        try:
            timestamp = self._to_int(payload.get("timestamp"), default=0)
            label_output_format = str(payload.get("label_output_format") or "regression").strip().lower()
            if label_output_format != "regression":
                return self._build_classification_decision_payload(
                    payload=payload,
                    event_data=event_data,
                    timestamp=timestamp,
                    label_output_format=label_output_format,
                )

            pred_ret_bps = self._as_required_float(payload.get("pred_ret_bps"), "pred_ret_bps")
            pred_unc_bps = max(
                self._as_required_float(payload.get("pred_unc_bps"), "pred_unc_bps"),
                self.EPS,
            )

            runtime_defaults = dict(self.model_runtime_defaults)

            fee_bps = self._resolve_threshold(
                override=self.fee_bps_override,
                payload_value=None,
                artifact_value=runtime_defaults.get("fee_bps"),
                default_value=self.default_fee_bps,
                min_value=0.0,
            )
            spread_bps = self._resolve_threshold(
                override=self.spread_bps_override,
                payload_value=None,
                artifact_value=runtime_defaults.get("spread_bps"),
                default_value=self.default_spread_bps,
                min_value=0.0,
            )
            slippage_bps = self._resolve_threshold(
                override=self.slippage_bps_override,
                payload_value=None,
                artifact_value=runtime_defaults.get("slippage_bps"),
                default_value=self.default_slippage_bps,
                min_value=0.0,
            )
            est_cost_bps = float(fee_bps + spread_bps + slippage_bps)

            buffer_bps = self._resolve_threshold(
                override=self.buffer_bps_override,
                payload_value=None,
                artifact_value=runtime_defaults.get("buffer_bps"),
                default_value=DEFAULT_BUFFER_BPS,
                min_value=0.0,
            )
            min_edge_score = self._resolve_threshold(
                override=self.min_edge_score_override,
                payload_value=None,
                artifact_value=runtime_defaults.get("min_edge_score"),
                default_value=DEFAULT_MIN_EDGE_SCORE,
                min_value=0.0,
            )
            unc_floor_bps = self._resolve_threshold(
                override=self.unc_floor_bps_override,
                payload_value=None,
                artifact_value=runtime_defaults.get("unc_floor_bps"),
                default_value=DEFAULT_UNC_FLOOR_BPS,
                min_value=self.EPS,
            )

            gross_edge_bps = abs(pred_ret_bps)
            net_edge_bps = gross_edge_bps - est_cost_bps
            directional_net_edge_bps = pred_ret_bps - est_cost_bps
            edge_score = gross_edge_bps / max(pred_unc_bps, unc_floor_bps, self.EPS)

            pass_edge = net_edge_bps > buffer_bps
            pass_score = edge_score >= min_edge_score
            action = 0
            if pass_edge and pass_score and pred_ret_bps != 0.0:
                action = 1 if pred_ret_bps > 0.0 else -1

            symbol = str(payload.get("symbol", "UNKNOWN")).upper().strip() or "UNKNOWN"
            model_id_raw = str(payload.get("model_id", "")).strip()
            model_id = model_id_raw if model_id_raw else None
            timeframe = str(payload.get("timeframe", "5m")).strip() or "5m"
            source_mode_raw = str(payload.get("mode", "")).strip()
            source_mode = source_mode_raw if source_mode_raw else None
            source_topic_raw = str(event_data.get("msg_subject", "")).strip()
            source_topic = source_topic_raw if source_topic_raw else self.input_topic
            target_horizon_bars = self._to_int(payload.get("target_horizon_bars"), default=0)
            guard_reason: Optional[str] = None
            if target_horizon_bars <= 0:
                guard_reason = "operational_guard_missing_horizon"
                holding_bars = int(DEFAULT_HOLDING_BARS)
            else:
                holding_bars = int(target_horizon_bars)

            if guard_reason is not None:
                action = 0
            side = self._resolve_side(action)

            return {
                "data_type": "decision_signal",
                "timeframe": timeframe,
                "service": "decisionengine",
                "symbol": symbol,
                "timestamp": int(timestamp),
                "model_id": model_id,
                "source_mode": source_mode,
                "source_topic": source_topic,
                "action": int(action),
                "side": side,
                "reason_code": self._resolve_reason_code(
                    action=action,
                    pass_edge=pass_edge,
                    pass_score=pass_score,
                    guard_reason=guard_reason,
                ),
                "operational_guard": bool(guard_reason is not None),
                "operational_guard_reason": guard_reason,
                "holding_bars": int(holding_bars),
                "pass_edge": bool(pass_edge),
                "pass_score": bool(pass_score),
                "pred_ret_bps": float(pred_ret_bps),
                "pred_unc_bps": float(pred_unc_bps),
                "est_cost_bps": float(est_cost_bps),
                "gross_edge_bps": float(gross_edge_bps),
                "net_edge_bps": float(net_edge_bps),
                "directional_net_edge_bps": float(directional_net_edge_bps),
                "expected_edge_bps": float(net_edge_bps),
                "edge_score": float(edge_score),
                "fee_bps": float(fee_bps),
                "spread_bps": float(spread_bps),
                "slippage_bps": float(slippage_bps),
                "cost_mode": "fixed",
                "cost_calibration_version": 0,
                "cost_coeff_effective_from_ts": 0,
                "buffer_bps": float(buffer_bps),
                "min_edge_score": float(min_edge_score),
                "unc_floor_bps": float(unc_floor_bps),
                "decision_params_source": runtime_defaults.get("source", "default"),
                "decision_params_artifact_dir": runtime_defaults.get("artifact_dir"),
            }
        except Exception as exc:
            self.logger.warning(f"Skipped decision generation for prediction payload: {exc}")
            return None

    def _build_classification_decision_payload(
        self,
        *,
        payload: Dict[str, Any],
        event_data: Dict[str, Any],
        timestamp: int,
        label_output_format: str,
    ) -> Optional[Dict[str, Any]]:
        predicted_class_raw = payload.get("predicted_class")
        if predicted_class_raw is None:
            raise ValueError("predicted_class is required")
        predicted_class = int(float(predicted_class_raw))
        label_objective = str(payload.get("label_objective") or "").strip().lower()
        class_mapping = payload.get("class_mapping") if isinstance(payload.get("class_mapping"), dict) else {}
        class_name = str(class_mapping.get(str(predicted_class)) or "").strip().lower()
        probabilities = payload.get("class_probabilities") if isinstance(payload.get("class_probabilities"), dict) else {}
        confidence = self._as_optional_float(probabilities.get(str(predicted_class)), "confidence")
        if confidence is None:
            confidence = 0.0

        action = 0
        if label_objective == "direction":
            if class_name == "long":
                action = 1
            elif class_name == "short":
                action = -1
            elif class_name in {"neutral", "not_long", "not_short"}:
                action = 0
            elif predicted_class == -1:
                action = -1
            elif predicted_class == 1:
                action = 1
        elif label_objective == "long_tp_sl_outcome":
            if class_name == "tp_first_win" or (
                not class_name
                and (
                    (label_output_format in {"binary_classification", "three_class_classification"} and predicted_class == 1)
                    or (label_output_format == "multi_class_classification" and predicted_class == 2)
                )
            ):
                action = 1
        elif label_objective == "short_tp_sl_outcome":
            if class_name == "tp_first_win" or (
                not class_name
                and (
                    (label_output_format in {"binary_classification", "three_class_classification"} and predicted_class == 1)
                    or (label_output_format == "multi_class_classification" and predicted_class == 2)
                )
            ):
                action = -1

        symbol = str(payload.get("symbol", "UNKNOWN")).upper().strip() or "UNKNOWN"
        model_id_raw = str(payload.get("model_id", "")).strip()
        model_id = model_id_raw if model_id_raw else None
        timeframe = str(payload.get("timeframe", "5m")).strip() or "5m"
        source_mode_raw = str(payload.get("mode", "")).strip()
        source_mode = source_mode_raw if source_mode_raw else None
        source_topic_raw = str(event_data.get("msg_subject", "")).strip()
        source_topic = source_topic_raw if source_topic_raw else self.input_topic
        target_horizon_bars = self._to_int(payload.get("target_horizon_bars"), default=0)
        guard_reason: Optional[str] = None
        if target_horizon_bars <= 0:
            guard_reason = "operational_guard_missing_horizon"
            holding_bars = int(DEFAULT_HOLDING_BARS)
        else:
            holding_bars = int(target_horizon_bars)
        runtime_defaults = dict(self.model_runtime_defaults)
        fee_bps = self._resolve_threshold(
            override=self.fee_bps_override,
            payload_value=None,
            artifact_value=runtime_defaults.get("fee_bps"),
            default_value=self.default_fee_bps,
            min_value=0.0,
        )
        spread_bps = self._resolve_threshold(
            override=self.spread_bps_override,
            payload_value=None,
            artifact_value=runtime_defaults.get("spread_bps"),
            default_value=self.default_spread_bps,
            min_value=0.0,
        )
        slippage_bps = self._resolve_threshold(
            override=self.slippage_bps_override,
            payload_value=None,
            artifact_value=runtime_defaults.get("slippage_bps"),
            default_value=self.default_slippage_bps,
            min_value=0.0,
        )
        est_cost_bps = float(fee_bps + spread_bps + slippage_bps)
        effective_buffer_bps = self._resolve_threshold(
            override=self.buffer_bps_override,
            payload_value=None,
            artifact_value=runtime_defaults.get("buffer_bps"),
            default_value=0.0,
            min_value=0.0,
        )
        # 1) Confidence gate (the symmetric counterpart of the edge_score gate in regression):
        #    even if the predicted class is directional, no trade if the confidence (class probability) is below the threshold.
        effective_min_confidence = self._resolve_threshold(
            override=self.min_confidence_override,
            payload_value=None,
            artifact_value=runtime_defaults.get("min_confidence"),
            default_value=DEFAULT_MIN_CONFIDENCE,
            min_value=0.0,
        )
        low_confidence = bool(action != 0 and confidence < effective_min_confidence)
        if low_confidence:
            action = 0
        # 2) Post-cost EV gate (counterpart of the net_edge gate in regression). The gate is disabled
        #    without EV parameters. tp_sl: EV=conf*tp_bps-(1-conf)*sl_bps-cost (conservative, timeout=loss).
        #    direction: no magnitude -> the target threshold (bps) is the proxy, threshold-cost>buffer.
        ev_bps: Optional[float] = None
        if action != 0:
            if (
                label_objective in {"long_tp_sl_outcome", "short_tp_sl_outcome"}
                and self.ev_tp_bps is not None
                and self.ev_sl_bps is not None
            ):
                ev_bps = float(confidence * self.ev_tp_bps - (1.0 - confidence) * self.ev_sl_bps - est_cost_bps)
            elif label_objective == "direction":
                thr_bps = self.ev_upper_threshold_bps if action > 0 else self.ev_lower_threshold_bps
                if thr_bps is not None:
                    ev_bps = float(abs(thr_bps) - est_cost_bps)
        low_ev = bool(action != 0 and ev_bps is not None and ev_bps <= effective_buffer_bps)
        if low_ev:
            action = 0
        if guard_reason is not None:
            action = 0
        side = self._resolve_side(action)
        pass_score = bool(action != 0)

        return {
            "data_type": "decision_signal",
            "timeframe": timeframe,
            "service": "decisionengine",
            "symbol": symbol,
            "timestamp": int(timestamp),
            "model_id": model_id,
            "source_mode": source_mode,
            "source_topic": source_topic,
            "action": int(action),
            "side": side,
            "reason_code": (
                "classification_signal"
                if action != 0
                else (
                    "blocked_confidence"
                    if low_confidence
                    else ("blocked_ev" if low_ev else "classification_no_trade")
                )
            ),
            "operational_guard": bool(guard_reason is not None),
            "operational_guard_reason": guard_reason,
            "holding_bars": int(holding_bars),
            "pass_edge": bool(action != 0),
            "pass_score": pass_score,
            "pred_ret_bps": 0.0,
            "pred_unc_bps": 0.0,
            "predicted_class": int(predicted_class),
            "predicted_class_name": class_name,
            "label_objective": label_objective,
            "label_output_format": label_output_format,
            "class_confidence": float(confidence),
            "ev_bps": (float(ev_bps) if ev_bps is not None else None),
            "class_probabilities": dict(probabilities),
            "est_cost_bps": float(est_cost_bps),
            "gross_edge_bps": 0.0,
            "net_edge_bps": 0.0,
            "directional_net_edge_bps": 0.0,
            "expected_edge_bps": 0.0,
            "edge_score": float(confidence),
            "fee_bps": float(fee_bps),
            "spread_bps": float(spread_bps),
            "slippage_bps": float(slippage_bps),
            "cost_mode": "fixed",
            "cost_calibration_version": 0,
            "cost_coeff_effective_from_ts": 0,
            "buffer_bps": float(runtime_defaults.get("buffer_bps") or 0.0),
            "min_edge_score": float(runtime_defaults.get("min_edge_score") or 0.0),
            "min_confidence": float(effective_min_confidence),
            "unc_floor_bps": float(runtime_defaults.get("unc_floor_bps") or 0.0),
            "decision_params_source": runtime_defaults.get("source", "default"),
            "decision_params_artifact_dir": runtime_defaults.get("artifact_dir"),
        }

    @classmethod
    def _is_valid_model_artifact_dir(cls, path: Path) -> bool:
        if not path.exists() or not path.is_dir():
            return False
        has_regression = (path / "model_ret.lgb").exists() and (path / "model_unc.lgb").exists()
        has_classifier = (path / "model_cls.lgb").exists()
        return bool(has_regression or has_classifier)

    def _resolve_model_artifact_dir(self, raw_model_artifact_dir: str) -> Optional[Path]:
        raw = str(raw_model_artifact_dir or "").strip()
        if raw:
            input_path = Path(raw)
            candidates = []
            if input_path.is_absolute():
                candidates.append(input_path.resolve())
            else:
                candidates.append((Path.cwd() / input_path).resolve())
                candidates.append((self.model_artifact_root / input_path).resolve())

            for candidate in candidates:
                if self._is_valid_model_artifact_dir(candidate):
                    return candidate
            raise ValueError(f"model_artifact_dir is invalid or not found: {raw}")

        root = self.model_artifact_root
        if not root.exists() or not root.is_dir():
            self.logger.warning(f"Decision model artifact root not found: {root}")
            return None

        candidates = [p.resolve() for p in root.iterdir() if p.is_dir() and self._is_valid_model_artifact_dir(p)]
        if not candidates:
            self.logger.warning(
                "DecisionEngine could not automatically match a model artifact: "
                f"no valid model artifact directory under {root}"
            )
            return None

        candidates.sort(key=lambda p: (p.stat().st_mtime, str(p)), reverse=True)
        selected = candidates[0]
        self.logger.info(f"Decision model artifact selected (automatic): {selected}")
        return selected

    @staticmethod
    def _resolve_reason_code(
        action: int,
        pass_edge: bool,
        pass_score: bool,
        guard_reason: Optional[str] = None,
    ) -> str:
        if guard_reason:
            return str(guard_reason)
        if action != 0:
            return "trade_signal"
        if (not pass_edge) and (not pass_score):
            return "blocked_edge_and_score"
        if not pass_edge:
            return "blocked_edge"
        if not pass_score:
            return "blocked_score"
        return "operational_guard"

    @staticmethod
    def _resolve_side(action: int) -> str:
        if action > 0:
            return "long"
        if action < 0:
            return "short"
        return "flat"

    @staticmethod
    def _to_int(value: Any, default: int = 0) -> int:
        try:
            return int(value)
        except Exception:
            return int(default)

    @classmethod
    def _as_required_float(cls, value: Any, field_name: str) -> float:
        f = cls._as_float(value, default=float("nan"))
        if math.isnan(f) or math.isinf(f):
            raise ValueError(f"{field_name} is invalid")
        return f

    @staticmethod
    def _as_optional_float(value: Any, field_name: str) -> Optional[float]:
        if value is None or value == "":
            return None
        try:
            f = float(value)
            if math.isnan(f) or math.isinf(f):
                raise ValueError
            return f
        except Exception as exc:
            raise ValueError(f"{field_name} must be a decimal number") from exc

    @staticmethod
    def _as_float(value: Any, default: float = 0.0) -> float:
        try:
            f = float(value)
            if math.isnan(f) or math.isinf(f):
                return float(default)
            return f
        except Exception:
            return float(default)

    def _resolve_threshold(
        self,
        *,
        override: Optional[float],
        payload_value: Any,
        artifact_value: Any,
        default_value: float,
        min_value: Optional[float] = None,
    ) -> float:
        if override is not None:
            candidate = float(override)
        elif payload_value is not None and payload_value != "":
            candidate = self._as_float(payload_value, default=float(default_value))
        elif artifact_value is not None:
            candidate = self._as_float(artifact_value, default=float(default_value))
        else:
            candidate = float(default_value)

        if min_value is not None and candidate < float(min_value):
            candidate = float(min_value)
        return float(candidate)

    def get_stats(self) -> Dict[str, Any]:
        effective_buffer_bps = self._resolve_threshold(
            override=self.buffer_bps_override,
            payload_value=None,
            artifact_value=self.model_runtime_defaults.get("buffer_bps"),
            default_value=DEFAULT_BUFFER_BPS,
            min_value=0.0,
        )
        effective_min_edge_score = self._resolve_threshold(
            override=self.min_edge_score_override,
            payload_value=None,
            artifact_value=self.model_runtime_defaults.get("min_edge_score"),
            default_value=DEFAULT_MIN_EDGE_SCORE,
            min_value=0.0,
        )
        effective_min_confidence = self._resolve_threshold(
            override=self.min_confidence_override,
            payload_value=None,
            artifact_value=self.model_runtime_defaults.get("min_confidence"),
            default_value=DEFAULT_MIN_CONFIDENCE,
            min_value=0.0,
        )
        effective_unc_floor_bps = self._resolve_threshold(
            override=self.unc_floor_bps_override,
            payload_value=None,
            artifact_value=self.model_runtime_defaults.get("unc_floor_bps"),
            default_value=DEFAULT_UNC_FLOOR_BPS,
            min_value=self.EPS,
        )
        effective_fee_bps = self._resolve_threshold(
            override=self.fee_bps_override,
            payload_value=None,
            artifact_value=self.model_runtime_defaults.get("fee_bps"),
            default_value=self.default_fee_bps,
            min_value=0.0,
        )
        effective_spread_bps = self._resolve_threshold(
            override=self.spread_bps_override,
            payload_value=None,
            artifact_value=self.model_runtime_defaults.get("spread_bps"),
            default_value=self.default_spread_bps,
            min_value=0.0,
        )
        effective_slippage_bps = self._resolve_threshold(
            override=self.slippage_bps_override,
            payload_value=None,
            artifact_value=self.model_runtime_defaults.get("slippage_bps"),
            default_value=self.default_slippage_bps,
            min_value=0.0,
        )
        stats = {
            "started": self.started,
            "input_topic": self.input_topic,
            "output_topic": self.output_topic,
            "processed_count": int(self.processed_count),
            "published_count": int(self.published_count),
            "dropped_count": int(self.dropped_count),
            "buffer_bps_override": self.buffer_bps_override,
            "min_edge_score_override": self.min_edge_score_override,
            "min_confidence_override": self.min_confidence_override,
            "unc_floor_bps_override": self.unc_floor_bps_override,
            "fee_bps_override": self.fee_bps_override,
            "spread_bps_override": self.spread_bps_override,
            "slippage_bps_override": self.slippage_bps_override,
            "cost_mode": "fixed",
            "buffer_bps_effective_default": float(effective_buffer_bps),
            "min_edge_score_effective_default": float(effective_min_edge_score),
            "min_confidence_effective_default": float(effective_min_confidence),
            "unc_floor_bps_effective_default": float(effective_unc_floor_bps),
            "fee_bps_effective_default": float(effective_fee_bps),
            "spread_bps_effective_default": float(effective_spread_bps),
            "slippage_bps_effective_default": float(effective_slippage_bps),
            "est_cost_bps_effective_default": float(effective_fee_bps + effective_spread_bps + effective_slippage_bps),
            "model_artifact_dir": str(self.model_artifact_dir) if self.model_artifact_dir else None,
            "decision_params_source": str(self.model_runtime_defaults.get("source", "default")),
        }
        return stats
