"""Unit test for build_prediction_payload (single-source payload).

Verifies that the replay and live paths call the SAME function, that only the `mode`
field changes, and that field types/conversions are preserved.
"""

import sys
import unittest
from pathlib import Path

ENGINE_ROOT = Path(__file__).resolve().parents[1]
REPO_ROOT = Path(__file__).resolve().parents[3]
for path in (str(REPO_ROOT), str(ENGINE_ROOT)):
    if path not in sys.path:
        sys.path.insert(0, path)

from model_inference_runner import build_prediction_payload  # noqa: E402


class _FakePredictor:
    model_id = "model-xyz"
    label_output_format = "regression"
    label_objective = "future_return"
    feature_columns = ["f1", "f2"]

    def __init__(self, pred):
        self._pred = dict(pred)
        self.calls = []

    def predict(self, features):
        self.calls.append(dict(features))
        return dict(self._pred)


class BuildPredictionPayloadTests(unittest.TestCase):
    def _pred(self):
        return {
            "pred_ret_bps": 12.5,
            "pred_unc_bps": 4.0,
            "predicted_class": None,
            "class_mapping": {},
            "class_probabilities": {},
            "target_horizon_bars": 3,
            "missing_feature_count": 0,
            "missing_features": [],
            "label_output_format": "regression",
            "label_objective": "future_return",
        }

    def test_replay_and_live_differ_only_in_mode(self):
        predictor = _FakePredictor(self._pred())
        features = {"f1": 1.0, "f2": 2.0}
        replay = build_prediction_payload(
            predictor=predictor, features=features, timestamp=1700000000000,
            symbol="btcusdt", timeframe="5m", mode="replay",
        )
        live = build_prediction_payload(
            predictor=predictor, features=features, timestamp=1700000000000,
            symbol="btcusdt", timeframe="5m", mode="live",
        )
        self.assertEqual(replay["mode"], "replay")
        self.assertEqual(live["mode"], "live")
        # every field except mode must be identical
        r2 = dict(replay); l2 = dict(live)
        r2.pop("mode"); l2.pop("mode")
        self.assertEqual(r2, l2)

    def test_field_coercions(self):
        predictor = _FakePredictor(self._pred())
        payload = build_prediction_payload(
            predictor=predictor, features={"f1": 0.0, "f2": 0.0},
            timestamp="1700000000000",  # str -> int
            symbol="  ethusdt  ",        # trim + upper
            timeframe="1h", mode="replay",
        )
        self.assertEqual(payload["data_type"], "prediction_signal")
        self.assertEqual(payload["service"], "modelinference")
        self.assertEqual(payload["timeframe"], "1h")
        self.assertEqual(payload["symbol"], "ETHUSDT")
        self.assertIsInstance(payload["timestamp"], int)
        self.assertEqual(payload["timestamp"], 1700000000000)
        self.assertEqual(payload["model_id"], "model-xyz")
        self.assertIsInstance(payload["pred_ret_bps"], float)
        self.assertIsInstance(payload["target_horizon_bars"], int)

    def test_predict_called_with_features(self):
        predictor = _FakePredictor(self._pred())
        feats = {"f1": 3.0, "f2": 4.0}
        build_prediction_payload(
            predictor=predictor, features=feats, timestamp=1, symbol="X",
            timeframe="5m", mode="live",
        )
        self.assertEqual(predictor.calls[-1], feats)


if __name__ == "__main__":
    unittest.main()
