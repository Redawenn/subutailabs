import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

import pandas as pd

REPO_ROOT = Path(__file__).resolve().parents[3]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from tools.source_precompute.build_klines_dataset import (  # noqa: E402
    _coerce_ms_series,
    _looks_like_header,
    _normalize_kline_frame,
    _read_kline_day,
)

# Sample Binance UM 1m kline rows (open_time ms, OHLCV, ...).
HEADER = "open_time,open,high,low,close,volume,close_time,quote_volume,count,taker_buy_volume,taker_buy_quote_volume,ignore"
ROWS = [
    "1700000000000,100.0,101.5,99.5,101.0,12.0,1700000059999,1200.0,30,6.0,600.0,0",
    "1700000060000,101.0,102.0,100.8,101.8,8.0,1700000119999,800.0,20,4.0,400.0,0",
]


class LooksLikeHeaderTests(unittest.TestCase):
    def test_header_detected(self):
        self.assertTrue(_looks_like_header(HEADER))

    def test_numeric_first_field_is_not_header(self):
        self.assertFalse(_looks_like_header(ROWS[0]))

    def test_empty_treated_as_header(self):
        self.assertTrue(_looks_like_header(""))


class CoerceMsTests(unittest.TestCase):
    def test_ms_passthrough(self):
        s = _coerce_ms_series(pd.Series([1700000000000]))
        self.assertAlmostEqual(float(s.iloc[0]), 1700000000000.0)

    def test_seconds_scaled_up(self):
        s = _coerce_ms_series(pd.Series([1700000000]))
        self.assertAlmostEqual(float(s.iloc[0]), 1700000000000.0)

    def test_micros_scaled_down(self):
        s = _coerce_ms_series(pd.Series([1700000000000000]))
        self.assertAlmostEqual(float(s.iloc[0]), 1700000000000.0)


class NormalizeKlineFrameTests(unittest.TestCase):
    def test_columns_and_values(self):
        df = pd.DataFrame(
            [r.split(",") for r in ROWS],
            columns=HEADER.split(","),
        )
        out = _normalize_kline_frame(df, symbol="btcusdt")
        self.assertEqual(
            list(out.columns),
            ["timestamp", "symbol", "price_open", "price_high", "price_low", "price_close", "price_volume"],
        )
        self.assertEqual(len(out), 2)
        self.assertTrue((out["symbol"] == "BTCUSDT").all())
        self.assertEqual(int(out["timestamp"].iloc[0]), 1700000000000)
        self.assertAlmostEqual(float(out["price_high"].iloc[0]), 101.5)
        self.assertTrue((out["price_high"] >= out["price_close"]).all())
        self.assertTrue((out["price_low"] <= out["price_close"]).all())

    def test_missing_required_raises(self):
        df = pd.DataFrame({"open_time": [1], "open": [1.0]})
        with self.assertRaises(ValueError):
            _normalize_kline_frame(df, symbol="BTCUSDT")


class ReadKlineDayTests(unittest.TestCase):
    def _write_zip(self, path: Path, *, with_header: bool):
        lines = list(ROWS)
        if with_header:
            lines = [HEADER] + lines
        csv_text = "\n".join(lines) + "\n"
        with zipfile.ZipFile(path, "w") as zf:
            zf.writestr(path.stem + ".csv", csv_text)

    def test_zip_with_header(self):
        with tempfile.TemporaryDirectory() as tmp:
            zp = Path(tmp) / "BTCUSDT-1m-2023-11-14.zip"
            self._write_zip(zp, with_header=True)
            df = _read_kline_day(zp)
            out = _normalize_kline_frame(df, symbol="BTCUSDT")
            self.assertEqual(len(out), 2)

    def test_zip_without_header(self):
        with tempfile.TemporaryDirectory() as tmp:
            zp = Path(tmp) / "BTCUSDT-1m-2023-11-14.zip"
            self._write_zip(zp, with_header=False)
            df = _read_kline_day(zp)
            out = _normalize_kline_frame(df, symbol="BTCUSDT")
            self.assertEqual(len(out), 2)
            self.assertEqual(int(out["timestamp"].iloc[0]), 1700000000000)


if __name__ == "__main__":
    unittest.main()
