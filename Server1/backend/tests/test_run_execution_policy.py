import unittest

from app.routes.runs import (
    _build_execution_policy_from_request,
    _build_modeltrainer_policy,
    _resolve_effective_shap_enabled,
    _resolve_optimizer_policy,
    _resolve_shap_policy,
)


class RunExecutionPolicyTests(unittest.TestCase):
    def test_converts_user_units_to_canonical(self):
        payload = _build_execution_policy_from_request(
            decision_payload={
                "min_expected_net_return_pct": 0.01,
                "min_signal_strength": 0.5,
                "uncertainty_floor_pct": 0.02,
                "commission_pct": 0.1,
                "spread_pct": 0.01,
                "slippage_pct": 0.03,
            },
            paperbroker_payload={
                "initial_balance": 10_000.0,
                "equity_fraction": 0.10,
                "leverage": 2.0,
            },
        )
        self.assertEqual(payload["decision"]["buffer_bps"], 1.0)
        self.assertEqual(payload["decision"]["min_edge_score"], 0.5)
        self.assertEqual(payload["decision"]["unc_floor_bps"], 2.0)
        self.assertEqual(payload["decision"]["fee_bps"], 20.0)
        self.assertEqual(payload["decision"]["spread_bps"], 2.0)
        self.assertEqual(payload["decision"]["slippage_bps"], 6.0)
        self.assertEqual(payload["paperbroker"]["initial_balance"], 10_000.0)
        self.assertEqual(payload["paperbroker"]["equity_fraction"], 0.10)
        self.assertEqual(payload["paperbroker"]["leverage"], 2.0)

    def test_optimizer_policy_defaults_and_enabled(self):
        disabled = _resolve_optimizer_policy(None)
        self.assertFalse(bool(disabled["optimizer_enabled"]))
        self.assertIsNone(disabled["optimizer_max_runs"])
        self.assertIsNone(disabled["optimizer_seed"])

        enabled = _resolve_optimizer_policy({"enabled": True, "max_runs": 5})
        self.assertTrue(bool(enabled["optimizer_enabled"]))
        self.assertEqual(int(enabled["optimizer_max_runs"]), 5)
        self.assertEqual(int(enabled["optimizer_seed"]), 42)

    def test_shap_policy_default_and_enabled(self):
        disabled = _resolve_shap_policy(None)
        self.assertFalse(bool(disabled["shap_enabled"]))

        enabled = _resolve_shap_policy({"enabled": True})
        self.assertTrue(bool(enabled["shap_enabled"]))

    def test_effective_shap_is_forced_off_when_optimizer_enabled(self):
        self.assertFalse(
            _resolve_effective_shap_enabled(
                requested_shap_enabled=True,
                optimizer_enabled=True,
            )
        )
        self.assertTrue(
            _resolve_effective_shap_enabled(
                requested_shap_enabled=True,
                optimizer_enabled=False,
            )
        )

    def test_modeltrainer_override_cannot_bypass_shap_policy(self):
        resolved = _build_modeltrainer_policy(
            base_policy={
                "model_name": None,
                "feature_columns": ["rsi"],
                "shap_enabled": False,
            },
            modeltrainer_override={
                "model_name": "lightgbm",
                "shap_enabled": True,
            },
            feature_columns=["rsi", "ema"],
        )
        self.assertEqual(resolved["model_name"], "lightgbm")
        self.assertFalse(bool(resolved["shap_enabled"]))
        self.assertEqual(resolved["feature_columns"], ["rsi", "ema"])


if __name__ == "__main__":
    unittest.main()
