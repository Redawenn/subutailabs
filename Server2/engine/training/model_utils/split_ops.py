from typing import List, Tuple

import numpy as np

from .types import SplitConfig


def build_walk_forward_splits(sample_count: int, split_cfg: SplitConfig) -> List[Tuple[np.ndarray, np.ndarray]]:
    if sample_count < max(12, split_cfg.min_train_bars + 2):
        raise ValueError(
            f"Dataset is too small: sample_count={sample_count}, min_train_bars={split_cfg.min_train_bars}"
        )

    folds: List[Tuple[np.ndarray, np.ndarray]] = []
    # When purging is applied, keep the train_end >= min_train_bars condition on the first fold too.
    cursor = split_cfg.min_train_bars + split_cfg.purge_bars
    folds_left = split_cfg.n_folds

    while folds_left > 0 and cursor < sample_count:
        remaining = sample_count - cursor
        val_size = max(1, remaining // folds_left)
        val_start = cursor
        val_end = min(sample_count, val_start + val_size)
        train_end = max(0, val_start - split_cfg.purge_bars)

        if train_end >= split_cfg.min_train_bars and val_end > val_start:
            train_idx = np.arange(0, train_end, dtype=np.int64)
            val_idx = np.arange(val_start, val_end, dtype=np.int64)
            folds.append((train_idx, val_idx))
            folds_left -= 1

        cursor = val_end + split_cfg.embargo_bars

    return folds
