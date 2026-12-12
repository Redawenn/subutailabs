import unittest
from pathlib import Path
import sys

sys.path.append(str(Path(__file__).resolve().parents[3]))

from services.shared_contracts.label_engine import LabelCompileError, compile_label_spec


class LabelEngineTests(unittest.TestCase):
    def test_hash_is_deterministic(self):
        spec = {
            "objective": "direction",
            "horizon_bars": 3,
            "price_source": "ohlcv.close",
            "upper_threshold": 0.002,
            "lower_threshold": -0.002,
        }
        first = compile_label_spec(spec)
        second = compile_label_spec(dict(reversed(list(spec.items()))))
        self.assertEqual(first["label_spec_hash"], second["label_spec_hash"])
        self.assertEqual(first["output_format"], "three_class_classification")
        self.assertEqual(first["required_source_groups"], ["aggtrade"])

    def test_future_return_rejects_classification(self):
        with self.assertRaises(LabelCompileError):
            compile_label_spec(
                {
                    "objective": "future_return",
                    "output_format": "binary_classification",
                }
            )

    def test_tp_sl_entry_is_forced_to_open_t_plus_1(self):
        # System invariant: even if the input says mark.mark_price + offset 0, the entry is
        # forced to {price_open, offset 1} (parity with the broker's open[t+1] execution).
        compiled = compile_label_spec(
            {
                "objective": "long_tp_sl_outcome",
                "output_format": "binary_classification",
                "entry": {"source": "mark.mark_price", "offset_bars": 0},
                "take_profit": {"type": "percent", "value": 0.003},
                "stop_loss": {"type": "percent", "value": 0.002},
                "no_touch_policy": "drop",
                "tie_break_policy": "conservative_sl_wins",
            }
        )
        self.assertEqual(compiled["output_format"], "binary_classification")
        self.assertEqual(compiled["canonical_label_spec"]["entry"], {"source": "price_open", "offset_bars": 1})
        self.assertEqual(compiled["required_source_fields"], ["price_open", "price_high", "price_low"])
        self.assertEqual(compiled["required_source_groups"], ["aggtrade"])

    def test_execution_contract_is_forced_for_return_labels(self):
        # future_return: even when close/mark input arrives, price_source=price_open and
        # compare=open_t_plus_1/open_t_plus_h are enforced.
        fr = compile_label_spec(
            {
                "objective": "future_return",
                "output_format": "regression",
                "price_source": "ohlcv.close",
                "compare": {"from": "close_t", "to": "close_t_plus_h"},
                "horizon_bars": 3,
            }
        )["canonical_label_spec"]
        self.assertEqual(fr["price_source"], "price_open")
        self.assertEqual(fr["compare"], {"from": "open_t_plus_1", "to": "open_t_plus_h"})

        # direction: price_source and entry_offset_bars are enforced.
        di = compile_label_spec(
            {
                "objective": "direction",
                "direction_mode": "three_class",
                "price_source": "mark.mark_price",
                "entry_offset_bars": 0,
            }
        )["canonical_label_spec"]
        self.assertEqual(di["price_source"], "price_open")
        self.assertEqual(di["entry_offset_bars"], 1)

    def test_direction_binary_long_short_forces_drop(self):
        compiled = compile_label_spec(
            {
                "objective": "direction",
                "direction_mode": "binary_long_short",
                "neutral_policy": "keep",
            }
        )
        self.assertEqual(compiled["output_format"], "binary_classification")
        self.assertEqual(compiled["canonical_label_spec"]["neutral_policy"], "drop")
        self.assertEqual(compiled["class_mapping"], {"0": "short", "1": "long"})


if __name__ == "__main__":
    unittest.main()
