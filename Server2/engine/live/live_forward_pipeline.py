"""Live forward pipeline -- predict -> Decision -> PaperBroker on every tf bar close.

The live, forward-looking equivalent of `main.py::_run_stream_pipeline` (Inference->Decision->PaperBroker).
CRITICAL: DecisionRunner and PaperBrokerRunner are used UNCHANGED, with the same methods;
only the prediction source changes (a single row per bar instead of a bulk parquet read).
This way the chain behaves identically to the backtest:

  base_frame (ring + _assemble_base_frame)  ==  backtest base_frame   [proven by the ring test]
  prediction payload (build_prediction_payload)  ==  replay payload    [proven by the payload test, mode=live]
  quote index (append_quote_bar)  ==  backtest quote index             [proven by the broker test]
  decision/broker  ==  the same runner objects (unchanged)

This module only does ORDERING/glue; the heavy logic lives in the reused components.

Warm-up: the ring is seeded with `warmup_min_bars` (max_lookback) previous bars (live_warmup);
prediction starts once the first LIVE bar exceeds this count -> every predicted bar carries "warm"
features (same as the backtest's pre-start lookback).
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any, Callable, Dict, Optional, Set

# Repository root / engine root (in-process tools.* and engine.* imports).
_REPO_ROOT = Path(__file__).resolve().parents[3]
_ENGINE_ROOT = Path(__file__).resolve().parents[1]
for _p in (str(_REPO_ROOT), str(_ENGINE_ROOT)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

import pandas as pd  # noqa: E402

try:
    from model_inference_runner import build_prediction_payload
    from shared.feature_plan_runtime import evaluate_feature_plan_frame
except ModuleNotFoundError:  # pragma: no cover
    from engine.model_inference_runner import build_prediction_payload
    from engine.shared.feature_plan_runtime import evaluate_feature_plan_frame


def _safe_float(value: Any, default: float = 0.0) -> float:
    try:
        f = float(value)
        if pd.isna(f):
            return float(default)
        return f
    except (TypeError, ValueError):
        return float(default)


def _default_feature_evaluator(base_frame, feature_plan, feature_columns):
    frame, _max_lookback = evaluate_feature_plan_frame(
        base_frame=base_frame,
        feature_plan_payload=feature_plan,
        feature_columns=list(feature_columns),
    )
    return frame


class LiveForwardPipeline:
    """Forward chain for a single (symbol, tf) live session.

    Components are injected (testability + reuse):
      predictor       : ArtifactPredictor-like (feature_columns, predict, model_id...).
      decision_runner : a configured DecisionRunner.
      paper_runner    : a configured (live_mode) PaperBrokerRunner.
      runner          : FeaturePlanPipelineRunner (_build_time_grid_frame + _assemble_base_frame).
      bar_ring        : LiveBarRing (tf bar window).
      quote_ring      : LiveQuoteRing (1m OHLCV window, broker quotes).
    """

    def __init__(
        self,
        *,
        symbol: str,
        timeframe: str,
        predictor: Any,
        decision_runner: Any,
        paper_runner: Any,
        runner: Any,
        bar_ring: Any,
        quote_ring: Any,
        feature_plan: Dict[str, Any],
        feature_columns: Any,
        required_fields: Set[str],
        required_groups: Set[str],
        warmup_min_bars: int,
        feature_evaluator: Optional[Callable] = None,
    ) -> None:
        self.symbol = str(symbol).upper().strip()
        self.timeframe = str(timeframe).strip().lower()
        self.predictor = predictor
        self.decision_runner = decision_runner
        self.paper_runner = paper_runner
        self.runner = runner
        self.bar_ring = bar_ring
        self.quote_ring = quote_ring
        self.feature_plan = dict(feature_plan or {})
        self.feature_columns = list(feature_columns or [])
        self.required_fields = set(required_fields or set())
        self.required_groups = set(required_groups or set())
        self.warmup_min_bars = max(0, int(warmup_min_bars))
        self._feature_evaluator = feature_evaluator or _default_feature_evaluator

        self.predicted_count = 0
        self.decision_count = 0
        self.traded_count = 0

    async def on_quote_1m(self, row: pd.DataFrame) -> None:
        """New closed 1m OHLCV bar -> add it to the quote ring and update the broker quote index."""
        self.quote_ring.append_1m(row)
        self.paper_runner.append_quote_bar(self.quote_ring.frame())

    async def on_tf_bar(self, *, timestamp: int, group_rows: Dict[str, pd.DataFrame]) -> Dict[str, Any]:
        """New closed tf bar -> add it to the ring; if warm, run predict->Decision->PaperBroker."""
        self.bar_ring.append_bar(timestamp=int(timestamp), group_rows=group_rows)

        if len(self.bar_ring) <= self.warmup_min_bars:
            return {"status": "warmup", "bars": len(self.bar_ring)}

        features = self._build_features(int(timestamp))
        if features is None:
            return {"status": "no_features"}

        payload = build_prediction_payload(
            predictor=self.predictor,
            features=features,
            timestamp=int(timestamp),
            symbol=self.symbol,
            timeframe=self.timeframe,
            mode="live",
        )
        self.predicted_count += 1

        decision = await self.decision_runner.process_prediction_payload(
            dict(payload), source_topic="predictions.live"
        )
        if decision is None:
            return {"status": "no_decision"}
        self.decision_count += 1

        await self.paper_runner.process_decision_payload(
            dict(decision), source_topic="decisions.live"
        )
        self.traded_count += 1
        return {"status": "processed", "action": decision.get("action")}

    def _build_features(self, timestamp: int) -> Optional[Dict[str, float]]:
        """Builds base_frame from the ring window, evaluates the feature plan and returns the
        feature row of THIS bar. The base_frame assembly is the SAME as the backtest (_assemble_base_frame)."""
        bounds = self.bar_ring.bounds()
        if bounds is None:
            return None
        first_ts, end_ts = bounds
        time_grid = self.runner._build_time_grid_frame(
            symbol=self.symbol, start_time_ms=first_ts, end_time_ms=end_ts
        )
        base_frame = self.runner._assemble_base_frame(
            time_grid=time_grid,
            sub_frames=self.bar_ring.subframes(self.required_groups),
            required_fields=self.required_fields,
            required_groups=self.required_groups,
        )
        if base_frame is None or base_frame.empty:
            return None

        features_frame = self._feature_evaluator(base_frame, self.feature_plan, self.feature_columns)
        if features_frame is None or features_frame.empty:
            return None

        row = features_frame[features_frame["timestamp"] == int(timestamp)]
        if row.empty:
            return None
        last = row.iloc[-1]
        return {
            name: _safe_float(last.get(name), default=0.0)
            for name in self.predictor.feature_columns
        }
