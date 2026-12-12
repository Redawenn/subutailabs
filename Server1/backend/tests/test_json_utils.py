import unittest

from fastapi import HTTPException

from app.utils.json_utils import (
    parse_json_dict_lenient,
    parse_json_dict_strict,
    parse_json_list_strict,
)


class JsonUtilsTests(unittest.TestCase):
    def test_parse_json_dict_strict_accepts_dict(self):
        payload = {"a": 1}
        out = parse_json_dict_strict(payload, field_name="x", subject_label="Model")
        self.assertEqual(out, {"a": 1})

    def test_parse_json_dict_strict_accepts_json_string(self):
        out = parse_json_dict_strict('{"a": 1}', field_name="x", subject_label="Model")
        self.assertEqual(out, {"a": 1})

    def test_parse_json_dict_strict_rejects_invalid_json_string(self):
        with self.assertRaises(HTTPException) as ctx:
            parse_json_dict_strict("{bad}", field_name="modeltrainer_json", subject_label="Model")
        self.assertEqual(ctx.exception.status_code, 500)
        self.assertEqual(ctx.exception.detail, "Model modeltrainer_json must be a dict")

    def test_parse_json_dict_strict_rejects_wrong_type(self):
        with self.assertRaises(HTTPException) as ctx:
            parse_json_dict_strict(123, field_name="modeltrainer_json", subject_label="Model")
        self.assertEqual(ctx.exception.status_code, 500)
        self.assertEqual(ctx.exception.detail, "Model modeltrainer_json must be a dict")

    def test_parse_json_list_strict_accepts_list_and_string(self):
        self.assertEqual(
            parse_json_list_strict(["a", 2], field_name="data_inputs_json", subject_label="Dataset"),
            ["a", "2"],
        )
        self.assertEqual(
            parse_json_list_strict('["a", 2]', field_name="data_inputs_json", subject_label="Dataset"),
            ["a", "2"],
        )

    def test_parse_json_list_strict_rejects_wrong_type(self):
        with self.assertRaises(HTTPException) as ctx:
            parse_json_list_strict({"a": 1}, field_name="data_inputs_json", subject_label="Dataset")
        self.assertEqual(ctx.exception.status_code, 500)
        self.assertEqual(ctx.exception.detail, "Dataset data_inputs_json must be a list")

    def test_parse_json_list_strict_supports_empty_subject_for_legacy_error_text(self):
        with self.assertRaises(HTTPException) as ctx:
            parse_json_list_strict(None, field_name="saved_datasets.source_groups_json", subject_label="")
        self.assertEqual(ctx.exception.status_code, 500)
        self.assertEqual(ctx.exception.detail, "saved_datasets.source_groups_json must be a list")

    def test_parse_json_dict_lenient(self):
        self.assertEqual(parse_json_dict_lenient({"a": 1}), {"a": 1})
        self.assertEqual(parse_json_dict_lenient('{"a": 1}'), {"a": 1})
        self.assertEqual(parse_json_dict_lenient("{bad}"), {})
        self.assertEqual(parse_json_dict_lenient(["x"]), {})
        self.assertEqual(parse_json_dict_lenient(None), {})


if __name__ == "__main__":
    unittest.main()
