from dataclasses import dataclass


@dataclass(frozen=True)
class SplitConfig:
    n_folds: int
    min_train_bars: int
    purge_bars: int
    embargo_bars: int

