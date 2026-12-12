import unittest
from datetime import datetime

from fastapi import HTTPException

from app.utils.date_utils import (
    parse_ddmmyyyy_or_422,
    validate_non_overlapping_windows_or_422,
)


class DateUtilsTests(unittest.TestCase):
    def test_parse_ddmmyyyy_or_422_valid(self):
        parsed = parse_ddmmyyyy_or_422("05.04.2026", "train_start_date")
        self.assertIsInstance(parsed, datetime)
        self.assertEqual(parsed.strftime("%d.%m.%Y"), "05.04.2026")

    def test_parse_ddmmyyyy_or_422_invalid_format(self):
        with self.assertRaises(HTTPException) as ctx:
            parse_ddmmyyyy_or_422("2026-04-05", "train_start_date")
        self.assertEqual(ctx.exception.status_code, 422)
        self.assertEqual(ctx.exception.detail, "train_start_date must be in DD.MM.YYYY format")

    def test_parse_ddmmyyyy_or_422_invalid_date(self):
        with self.assertRaises(HTTPException) as ctx:
            parse_ddmmyyyy_or_422("31.02.2026", "train_start_date")
        self.assertEqual(ctx.exception.status_code, 422)
        self.assertEqual(ctx.exception.detail, "train_start_date is not a valid date")

    def test_validate_non_overlapping_windows_or_422_valid(self):
        validate_non_overlapping_windows_or_422(
            "01.01.2025",
            "30.06.2025",
            "01.07.2025",
            "31.12.2025",
        )

    def test_validate_non_overlapping_windows_or_422_train_order_error(self):
        with self.assertRaises(HTTPException) as ctx:
            validate_non_overlapping_windows_or_422(
                "10.01.2025",
                "10.01.2025",
                "11.01.2025",
                "12.01.2025",
            )
        self.assertEqual(ctx.exception.status_code, 422)
        self.assertEqual(ctx.exception.detail, "train_start_date must be earlier than train_end_date")

    def test_validate_non_overlapping_windows_or_422_overlap_error(self):
        with self.assertRaises(HTTPException) as ctx:
            validate_non_overlapping_windows_or_422(
                "01.01.2025",
                "10.01.2025",
                "10.01.2025",
                "20.01.2025",
            )
        self.assertEqual(ctx.exception.status_code, 422)
        self.assertEqual(
            ctx.exception.detail,
            "Train and backtest date ranges must not overlap or share a boundary date",
        )


if __name__ == "__main__":
    unittest.main()

