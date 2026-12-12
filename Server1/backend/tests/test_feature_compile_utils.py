import unittest
from pathlib import Path
import sys

sys.path.append(str(Path(__file__).resolve().parents[3]))

from fastapi import HTTPException

from app.utils.feature_compile_utils import compile_feature_plan_or_422
from services.shared_contracts.feature_engine import collect_required_source_groups_from_compiled_cards


class FeatureCompileUtilsTests(unittest.TestCase):
    def test_compile_feature_plan_or_422_success(self):
        ui_spec = {
            "cards": [
                {
                    "card_id": "card_1",
                    "mode": "select",
                    "builtin_key": "rsi",
                    "builtin_params": {"period": 14},
                    "feature_name": "rsi",
                }
            ]
        }
        compiled = compile_feature_plan_or_422("select", ui_spec)
        self.assertEqual(compiled["feature_mode"], "select")
        self.assertIn("canonical_plan_hash", compiled)
        self.assertIn("feature_columns", compiled)

    def test_compile_feature_plan_or_422_maps_compile_error(self):
        with self.assertRaises(HTTPException) as ctx:
            compile_feature_plan_or_422("select", {"cards": []})
        self.assertEqual(ctx.exception.status_code, 422)
        self.assertIsInstance(ctx.exception.detail, dict)
        self.assertIn("message", ctx.exception.detail)

    def test_ui_metadata_does_not_affect_canonical_hash(self):
        base_nodes = [
            {"id": "src", "type": "source", "source": "price_close"},
            {"id": "mean", "type": "window_op", "op": "mean", "input": "src", "window": 20},
            {"id": "out", "type": "output", "input": "mean"},
        ]
        base = {
            "cards": [{"card_id": "card_1", "mode": "create", "feature_name": "close_mean", "nodes": base_nodes}]
        }
        with_ui = {
            "cards": [
                {
                    "card_id": "card_1",
                    "mode": "create",
                    "feature_name": "close_mean",
                    "nodes": [
                        {**base_nodes[0], "ui": {"position": {"x": 10, "y": 20}}},
                        {**base_nodes[1], "ui": {"position": {"x": 220, "y": 20}}},
                        {**base_nodes[2], "ui": {"position": {"x": 430, "y": 20}}},
                    ],
                    "ui": {"viewport": {"x": 0, "y": 0, "zoom": 1}},
                }
            ]
        }
        self.assertEqual(
            compile_feature_plan_or_422("create", base)["canonical_plan_hash"],
            compile_feature_plan_or_422("create", with_ui)["canonical_plan_hash"],
        )

    def test_required_source_group_helper(self):
        compiled = compile_feature_plan_or_422(
            "create",
            {
                "cards": [
                    {
                        "card_id": "card_1",
                        "mode": "create",
                        "feature_name": "funding_abs",
                        "nodes": [
                            {"id": "src", "type": "source", "source": "funding_rate"},
                            {"id": "abs", "type": "transform_op", "op": "abs", "input": "src"},
                            {"id": "out", "type": "output", "input": "abs"},
                        ],
                    }
                ]
            },
        )
        self.assertEqual(collect_required_source_groups_from_compiled_cards(compiled["cards"]), ["markprice"])


if __name__ == "__main__":
    unittest.main()
