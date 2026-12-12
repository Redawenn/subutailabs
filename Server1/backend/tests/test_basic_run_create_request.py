import unittest
import sys
from pathlib import Path

from pydantic import ValidationError

ROOT = Path(__file__).resolve().parents[3]
BACKEND_ROOT = ROOT / "Server1" / "backend"
if str(ROOT) not in sys.path:
    sys.path.append(str(ROOT))
if str(BACKEND_ROOT) not in sys.path:
    sys.path.append(str(BACKEND_ROOT))

from app.models import BasicRuleBasedRunCreateRequest, BasicRunCreateRequest


class BasicRunCreateRequestTests(unittest.TestCase):
    def _base_payload(self):
        return {
            "symbol": "BTCUSDT",
            "timeframe": "5m",
            "train_start_date": "01.01.2025",
            "train_end_date": "01.04.2025",
            "backtest_start_date": "02.04.2025",
            "backtest_end_date": "01.06.2025",
            "strategy_template": "balanced_starter",
            "prediction_target": "strong_move",
            "model_preset": "balanced",
            "decision": {
                "min_expected_net_return_pct": 0.01,
                "min_signal_strength": 0.5,
                "uncertainty_floor_pct": 0.01,
                "commission_pct": 0.1,
                "spread_pct": 0.01,
                "slippage_pct": 0.02,
            },
            "paperbroker": {
                "initial_balance": 10000.0,
                "equity_fraction": 0.10,
                "leverage": 1.0,
            },
            "notify_on_completion": True,
        }

    def test_valid_payload_parses(self):
        model = BasicRunCreateRequest.model_validate(self._base_payload())
        self.assertEqual(str(model.strategy_template), "balanced_starter")
        self.assertEqual(float(model.paperbroker.initial_balance), 10000.0)
        self.assertEqual(float(model.paperbroker.equity_fraction), 0.10)
        self.assertEqual(float(model.paperbroker.leverage), 1.0)

    def test_decision_and_paperbroker_constraints(self):
        payload = self._base_payload()
        payload["decision"]["uncertainty_floor_pct"] = 0.0
        with self.assertRaises(ValidationError):
            BasicRunCreateRequest.model_validate(payload)

        payload = self._base_payload()
        payload["paperbroker"]["equity_fraction"] = 1.5
        with self.assertRaises(ValidationError):
            BasicRunCreateRequest.model_validate(payload)

    def test_enum_validation(self):
        payload = self._base_payload()
        payload["strategy_template"] = "unknown_template"
        with self.assertRaises(ValidationError):
            BasicRunCreateRequest.model_validate(payload)


class BasicRuleBasedRunCreateRequestTests(unittest.TestCase):
    def _base_payload(self):
        return {
            "symbol": "BTCUSDT",
            "timeframe": "5m",
            "train_start_date": "01.01.2025",
            "train_end_date": "01.04.2025",
            "backtest_start_date": "02.04.2025",
            "backtest_end_date": "01.06.2025",
            "rule_template": "rb_trend_long_short",
            "decision": {
                "min_expected_net_return_pct": 0.01,
                "min_signal_strength": 0.5,
                "uncertainty_floor_pct": 0.01,
                "commission_pct": 0.1,
                "spread_pct": 0.01,
                "slippage_pct": 0.02,
            },
            "paperbroker": {
                "initial_balance": 10000.0,
                "equity_fraction": 0.10,
                "leverage": 1.0,
            },
            "notify_on_completion": True,
        }

    def test_valid_payload_parses(self):
        model = BasicRuleBasedRunCreateRequest.model_validate(self._base_payload())
        self.assertEqual(str(model.rule_template), "rb_trend_long_short")
        self.assertEqual(float(model.paperbroker.initial_balance), 10000.0)
        self.assertEqual(float(model.paperbroker.equity_fraction), 0.10)
        self.assertEqual(float(model.paperbroker.leverage), 1.0)

    def test_numeric_constraints(self):
        payload = self._base_payload()
        payload["decision"]["uncertainty_floor_pct"] = 0.0
        with self.assertRaises(ValidationError):
            BasicRuleBasedRunCreateRequest.model_validate(payload)

        payload = self._base_payload()
        payload["paperbroker"]["equity_fraction"] = 1.5
        with self.assertRaises(ValidationError):
            BasicRuleBasedRunCreateRequest.model_validate(payload)

    def test_rule_template_enum_validation(self):
        payload = self._base_payload()
        payload["rule_template"] = "rb_unknown"
        with self.assertRaises(ValidationError):
            BasicRuleBasedRunCreateRequest.model_validate(payload)


if __name__ == "__main__":
    unittest.main()
