import unittest
from uuid import uuid4

from pydantic import ValidationError

from app.models import RunCreateRequest


class RunCreateRequestTests(unittest.TestCase):
    def _base_payload(self):
        return {
            "dataset_id": str(uuid4()),
            "feature_set_id": str(uuid4()),
            "label_set_id": str(uuid4()),
            "model_id": str(uuid4()),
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
        }

    def test_decision_and_paperbroker_are_required(self):
        payload = self._base_payload()
        payload.pop("decision")
        with self.assertRaises(ValidationError):
            RunCreateRequest.model_validate(payload)

        payload = self._base_payload()
        payload.pop("paperbroker")
        with self.assertRaises(ValidationError):
            RunCreateRequest.model_validate(payload)

    def test_numeric_constraints_enforced(self):
        payload = self._base_payload()
        payload["decision"]["uncertainty_floor_pct"] = 0.0
        with self.assertRaises(ValidationError):
            RunCreateRequest.model_validate(payload)

        payload = self._base_payload()
        payload["paperbroker"]["equity_fraction"] = 0.0
        with self.assertRaises(ValidationError):
            RunCreateRequest.model_validate(payload)

        payload = self._base_payload()
        payload["paperbroker"]["equity_fraction"] = 1.5
        with self.assertRaises(ValidationError):
            RunCreateRequest.model_validate(payload)

        payload = self._base_payload()
        payload["paperbroker"]["leverage"] = 0.5
        with self.assertRaises(ValidationError):
            RunCreateRequest.model_validate(payload)

    def test_valid_payload_parses(self):
        model = RunCreateRequest.model_validate(self._base_payload())
        self.assertEqual(float(model.decision.commission_pct), 0.1)
        self.assertEqual(float(model.paperbroker.initial_balance), 10000.0)
        self.assertEqual(float(model.paperbroker.equity_fraction), 0.10)
        self.assertEqual(float(model.paperbroker.leverage), 1.0)

    def test_optimizer_requires_max_runs_when_enabled(self):
        payload = self._base_payload()
        payload["optimizer"] = {"enabled": True}
        with self.assertRaises(ValidationError):
            RunCreateRequest.model_validate(payload)

    def test_optimizer_payload_parses(self):
        payload = self._base_payload()
        payload["optimizer"] = {"enabled": True, "max_runs": 7, "seed": 123}
        model = RunCreateRequest.model_validate(payload)
        self.assertTrue(bool(model.optimizer and model.optimizer.enabled))
        self.assertEqual(int(model.optimizer.max_runs), 7)
        self.assertEqual(int(model.optimizer.seed), 123)

    def test_shap_payload_parses(self):
        payload = self._base_payload()
        payload["shap"] = {"enabled": True}
        model = RunCreateRequest.model_validate(payload)
        self.assertTrue(bool(model.shap and model.shap.enabled))

    def test_shap_defaults_to_none_when_missing(self):
        model = RunCreateRequest.model_validate(self._base_payload())
        self.assertIsNone(model.shap)


if __name__ == "__main__":
    unittest.main()
