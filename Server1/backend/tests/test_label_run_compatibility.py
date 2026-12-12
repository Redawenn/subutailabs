import unittest

from fastapi import HTTPException

from app.routes.runs import _assert_model_label_compatibility, _expected_model_objective_for_label


class LabelRunCompatibilityTests(unittest.TestCase):
    def test_expected_model_objective(self):
        self.assertEqual(_expected_model_objective_for_label("regression"), "regression")
        self.assertEqual(_expected_model_objective_for_label("binary_classification"), "binary_classification")
        self.assertEqual(
            _expected_model_objective_for_label("three_class_classification"),
            "multiclass_classification",
        )
        self.assertEqual(
            _expected_model_objective_for_label("multi_class_classification"),
            "multiclass_classification",
        )

    def test_model_label_mismatch_raises_422(self):
        with self.assertRaises(HTTPException) as ctx:
            _assert_model_label_compatibility(
                model_objective="regression",
                label_output_format="binary_classification",
            )
        self.assertEqual(ctx.exception.status_code, 422)


if __name__ == "__main__":
    unittest.main()
