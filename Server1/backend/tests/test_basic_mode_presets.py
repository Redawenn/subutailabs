import unittest
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
BACKEND_ROOT = ROOT / "Server1" / "backend"
if str(ROOT) not in sys.path:
    sys.path.append(str(ROOT))
if str(BACKEND_ROOT) not in sys.path:
    sys.path.append(str(BACKEND_ROOT))

from services.shared_contracts.feature_engine import compile_feature_plan
from services.shared_contracts.label_engine import compile_label_spec
from services.shared_contracts.strategy_engine import compile_strategy

from app.utils.basic_mode import (
    BASIC_MODEL_PRESETS,
    BASIC_PREDICTION_TARGETS,
    BASIC_RULE_BASED_TEMPLATES,
    BASIC_STRATEGY_TEMPLATES,
    build_basic_rule_based_template,
    build_basic_rule_based_template_feature_plan_ui_spec,
    build_basic_feature_plan_ui_spec,
    build_basic_label_spec,
    build_basic_modeltrainer_preset,
    build_basic_options_payload,
)


class BasicModePresetTests(unittest.TestCase):
    def test_strategy_templates_compile(self):
        for item in BASIC_STRATEGY_TEMPLATES:
            key = str(item["key"])
            ui_spec = build_basic_feature_plan_ui_spec(key)
            compiled = compile_feature_plan(
                feature_mode="create",
                feature_plan_ui_spec=ui_spec,
            )
            self.assertGreaterEqual(len(compiled["feature_columns"]), 1, key)
            self.assertGreaterEqual(int(compiled["max_lookback_bars"]), 1, key)

    def test_prediction_targets_compile(self):
        for item in BASIC_PREDICTION_TARGETS:
            key = str(item["key"])
            label_spec = build_basic_label_spec(key)
            compiled = compile_label_spec(label_spec)
            self.assertIn(str(compiled["objective"]), {"direction"}, key)
            self.assertGreater(int(compiled["horizon_bars"]), 0, key)

    def test_model_presets_have_lightgbm_params(self):
        for item in BASIC_MODEL_PRESETS:
            key = str(item["key"])
            payload = build_basic_modeltrainer_preset(key)
            self.assertIn("lightgbm_params", payload, key)
            self.assertIsInstance(payload["lightgbm_params"], dict, key)

    def test_rule_based_templates_compile(self):
        for item in BASIC_RULE_BASED_TEMPLATES:
            key = str(item["key"])
            feature_ui_spec = build_basic_rule_based_template_feature_plan_ui_spec(key)
            compiled_feature = compile_feature_plan(
                feature_mode="create",
                feature_plan_ui_spec=feature_ui_spec,
            )
            template_payload = build_basic_rule_based_template(key)
            compiled_strategy = compile_strategy(
                feature_columns=list(compiled_feature["feature_columns"]),
                direction=str(template_payload["direction"]),
                entry_rules=[dict(rule) for rule in list(template_payload["entry_rules"])],
                exit_rules=[dict(rule) for rule in list(template_payload["exit_rules"])],
            )
            self.assertIn(str(compiled_strategy["direction"]), {"long_only", "short_only", "long_short"})
            self.assertGreaterEqual(len(compiled_strategy["required_features"]), 1)

    def test_options_payload_contract(self):
        payload = build_basic_options_payload()
        self.assertEqual(str(payload["timeframe"]), "5m")
        self.assertGreaterEqual(len(payload["symbols"]), 1)
        self.assertGreaterEqual(len(payload["strategy_templates"]), 1)
        self.assertGreaterEqual(len(payload["rule_based_templates"]), 1)
        self.assertGreaterEqual(len(payload["prediction_targets"]), 1)
        self.assertGreaterEqual(len(payload["model_presets"]), 1)
        self.assertIn("default_costs", payload)


if __name__ == "__main__":
    unittest.main()
