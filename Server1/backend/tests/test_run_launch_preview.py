import sys
import unittest
from pathlib import Path
from uuid import uuid4

from pydantic import ValidationError

ROOT = Path(__file__).resolve().parents[3]
BACKEND_ROOT = ROOT / "Server1" / "backend"
if str(ROOT) not in sys.path:
    sys.path.append(str(ROOT))
if str(BACKEND_ROOT) not in sys.path:
    sys.path.append(str(BACKEND_ROOT))

from app.models import BasicRuleBasedRunCreateRequest, BasicRunCreateRequest, RunLaunchPreviewResponse
from app.routes.runs import _build_basic_model_run_launch_preview, _build_basic_rule_based_run_launch_preview
from app.services.entitlements import EntitlementContext


class ReadOnlyConn:
    async def fetchval(self, *args, **kwargs):
        return 0

    async def execute(self, *args, **kwargs):
        raise AssertionError("preview helper must not write to the database")


def entitlement_ctx() -> EntitlementContext:
    return EntitlementContext(
        user_id=str(uuid4()),
        plan_key="pro",
        plan_name="Pro",
        limits={
            "max_train_days": 1000,
            "max_backtest_days": 1000,
            "max_parallel_runs": 10,
            "monthly_run_limit": 100,
            "max_features_per_set": 100,
            "max_nodes_per_feature": 100,
            "max_operation_nodes_per_feature": 100,
            "max_sources_per_feature": 20,
            "allowed_source_groups": ["aggtrade", "metrics", "markprice"],
            "allowed_builtins": ["rsi", "ema", "atr"],
            "allowed_opset_profile": "all",
            "allowed_model_types": ["LightGBM"],
            "hyperparam_tier": "editable",
            "max_datasets": 100,
            "max_feature_sets": 100,
            "max_label_sets": 100,
            "max_models": 100,
            "max_strategy_entry_rules": 10,
            "max_strategy_exit_rules": 10,
            "max_strategy_conditions_per_rule": 10,
            "max_strategy_total_conditions": 30,
        },
        capabilities={"allow_basic_run": True},
        monthly_usage={
            "runs_reserved": 0,
            "runs_consumed": 0,
            "runs_released": 0,
            "optimizer_trials_reserved": 0,
            "optimizer_trials_consumed": 0,
            "optimizer_trials_released": 0,
        },
        current_period_utc="2026-07",
    )


def basic_model_payload():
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
        "paperbroker": {"initial_balance": 10000.0, "equity_fraction": 0.10, "leverage": 1.0},
        "notify_on_completion": True,
    }


class RunLaunchPreviewTests(unittest.IsolatedAsyncioTestCase):
    def test_preview_response_contract_rejects_invalid_mode(self):
        payload = {
            "mode": "other",
            "run_type": "model",
            "config": {"snapshot_config": {}, "compiled_config": {}, "config_hash": None},
        }
        with self.assertRaises(ValidationError):
            RunLaunchPreviewResponse.model_validate(payload)

    async def test_basic_model_preview_builds_generated_snapshot(self):
        preview = await _build_basic_model_run_launch_preview(
            conn=ReadOnlyConn(),
            payload=BasicRunCreateRequest.model_validate(basic_model_payload()),
            user_id=str(uuid4()),
            entitlement_ctx=entitlement_ctx(),
        )
        self.assertEqual(preview.mode, "basic")
        self.assertEqual(preview.run_type, "model")
        self.assertIsNone(preview.config.config_hash)
        self.assertTrue(bool(preview.dataset["generated_on_confirm"]))
        self.assertGreater(len(preview.feature_set["feature_columns"]), 0)
        self.assertIn("lightgbm_params", preview.model["modeltrainer"])
        self.assertEqual(preview.config.compiled_config["run_type"], "model")

    async def test_basic_rule_based_preview_builds_strategy_details(self):
        payload = basic_model_payload()
        payload.pop("strategy_template")
        payload.pop("prediction_target")
        payload.pop("model_preset")
        payload["rule_template"] = "rb_trend_long_short"
        preview = await _build_basic_rule_based_run_launch_preview(
            conn=ReadOnlyConn(),
            payload=BasicRuleBasedRunCreateRequest.model_validate(payload),
            user_id=str(uuid4()),
            entitlement_ctx=entitlement_ctx(),
        )
        self.assertEqual(preview.mode, "basic_rule_based")
        self.assertEqual(preview.run_type, "rule_based")
        self.assertIsNone(preview.config.config_hash)
        self.assertTrue(bool(preview.strategy["generated_on_confirm"]))
        self.assertGreater(len(preview.strategy["entry_rules"]), 0)
        self.assertGreater(len(preview.strategy["required_features"]), 0)
        self.assertEqual(preview.config.compiled_config["run_type"], "rule_based")


if __name__ == "__main__":
    unittest.main()
