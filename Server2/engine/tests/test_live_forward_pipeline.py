"""LiveForwardPipeline orchestration (wiring) test.

NO real model/feature artifacts are REQUIRED: the predictor/decision/broker and feature_evaluator
are injected (fakes). What is real: FeaturePlanPipelineRunner._build_time_grid_frame +
_assemble_base_frame (the base_frame assembly is the same as the backtest, proven by a separate test).

Verified:
- Warm-up gate: NO prediction while the ring <= warmup_min_bars.
- After warm-up: every bar -> predict -> Decision -> PaperBroker.
- Decision None -> the broker is not called.
- on_quote_1m -> broker.append_quote_bar (with the quote ring frame).
"""

import asyncio
import sys
import unittest
from pathlib import Path

import pandas as pd

ENGINE_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = Path(__file__).resolve().parents[3]
for path in (str(REPO_ROOT), str(ENGINE_ROOT)):
    if path not in sys.path:
        sys.path.insert(0, path)

from live.live_forward_pipeline import LiveForwardPipeline  # noqa: E402
from live.live_ring_buffer import LiveBarRing, LiveQuoteRing  # noqa: E402
from training.feature_plan_pipeline_runner import FeaturePlanPipelineRunner  # noqa: E402

SYMBOL = "BTCUSDT"
TF_5M = 5 * 60 * 1000
BASE_TS = 1_700_000_400_000  # aligned to 5m (chosen so that BASE % TF == 0)
BASE_TS = (BASE_TS // TF_5M) * TF_5M


class _FakePredictor:
    model_id = "m1"
    label_output_format = "regression"
    label_objective = "future_return"
    feature_columns = ["feat1"]

    def predict(self, features):
        return {
            "pred_ret_bps": features.get("feat1", 0.0),
            "pred_unc_bps": 1.0,
            "predicted_class": None,
            "class_mapping": {},
            "class_probabilities": {},
            "target_horizon_bars": 3,
            "missing_feature_count": 0,
            "missing_features": [],
            "label_output_format": "regression",
            "label_objective": "future_return",
        }


class _FakeDecision:
    def __init__(self, return_none=False):
        self.return_none = return_none
        self.calls = []

    async def process_prediction_payload(self, payload, *, source_topic=None):
        self.calls.append(payload)
        if self.return_none:
            return None
        return {"action": 1, "timestamp": payload["timestamp"], "symbol": payload["symbol"], "holding_bars": 3}


class _FakeBroker:
    def __init__(self):
        self.decisions = []
        self.quote_appends = []

    async def process_decision_payload(self, payload, *, source_topic=None):
        self.decisions.append(payload)

    def append_quote_bar(self, frame):
        self.quote_appends.append(frame)
        return len(frame)


def _agg_bar(ts, close):
    return pd.DataFrame({"timestamp": [ts], "symbol": [SYMBOL], "price_close": [float(close)]})


def _fake_feature_eval(base_frame, feature_plan, feature_columns):
    # feat1 = price_close (for every row); timestamp/symbol are preserved.
    out = base_frame.loc[:, ["timestamp", "symbol"]].copy()
    out["feat1"] = pd.to_numeric(base_frame["price_close"], errors="coerce")
    return out


def _make_pipeline(decision):
    runner = FeaturePlanPipelineRunner()
    runner._timeframe = "5m"
    runner._bar_ms = TF_5M
    return LiveForwardPipeline(
        symbol=SYMBOL,
        timeframe="5m",
        predictor=_FakePredictor(),
        decision_runner=decision,
        paper_runner=_FakeBroker(),
        runner=runner,
        bar_ring=LiveBarRing(symbol=SYMBOL, timeframe_ms=TF_5M, maxlen=64),
        quote_ring=LiveQuoteRing(symbol=SYMBOL, maxlen=64),
        feature_plan={"cards": []},
        feature_columns=["feat1"],
        required_fields={"price_close"},
        required_groups={"aggtrade"},
        warmup_min_bars=2,
        feature_evaluator=_fake_feature_eval,
    )


class ForwardPipelineWiringTests(unittest.TestCase):
    def test_warmup_then_predict_decision_broker(self):
        async def run():
            decision = _FakeDecision()
            pipe = _make_pipeline(decision)
            statuses = []
            for i in range(4):
                ts = BASE_TS + i * TF_5M
                statuses.append(await pipe.on_tf_bar(timestamp=ts, group_rows={"aggtrade": _agg_bar(ts, 50000 + i)}))
            return pipe, decision, statuses

        pipe, decision, statuses = asyncio.run(run())
        # the first 2 bars are warm-up, the last 2 bars are processed
        self.assertEqual(statuses[0]["status"], "warmup")
        self.assertEqual(statuses[1]["status"], "warmup")
        self.assertEqual(statuses[2]["status"], "processed")
        self.assertEqual(statuses[3]["status"], "processed")
        self.assertEqual(pipe.predicted_count, 2)
        self.assertEqual(pipe.traded_count, 2)
        self.assertEqual(len(pipe.paper_runner.decisions), 2)
        # payload mode live + the correct feat (feat1=price_close)
        self.assertEqual(decision.calls[0]["mode"], "live")
        self.assertEqual(decision.calls[0]["pred_ret_bps"], 50002.0)  # bar index 2 -> close 50002

    def test_decision_none_skips_broker(self):
        async def run():
            decision = _FakeDecision(return_none=True)
            pipe = _make_pipeline(decision)
            for i in range(4):
                ts = BASE_TS + i * TF_5M
                await pipe.on_tf_bar(timestamp=ts, group_rows={"aggtrade": _agg_bar(ts, 50000 + i)})
            return pipe

        pipe = asyncio.run(run())
        self.assertEqual(pipe.predicted_count, 2)
        self.assertEqual(pipe.traded_count, 0)
        self.assertEqual(len(pipe.paper_runner.decisions), 0)

    def test_on_quote_1m_updates_broker(self):
        async def run():
            pipe = _make_pipeline(_FakeDecision())
            for i in range(3):
                ts = BASE_TS + i * 60_000
                row = pd.DataFrame({
                    "timestamp": [ts], "symbol": [SYMBOL],
                    "price_open": [1.0], "price_high": [2.0], "price_low": [0.5],
                    "price_close": [1.5], "price_volume": [10.0],
                })
                await pipe.on_quote_1m(row)
            return pipe

        pipe = asyncio.run(run())
        self.assertEqual(len(pipe.paper_runner.quote_appends), 3)
        # the last call must carry the whole quote ring window (3 rows)
        self.assertEqual(len(pipe.paper_runner.quote_appends[-1]), 3)


if __name__ == "__main__":
    unittest.main()
