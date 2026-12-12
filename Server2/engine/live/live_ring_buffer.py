"""FIFO ring buffers for live forward runs (in-memory, volatile).

Two separate rings:
- Bar ring (per symbol, tf): keeps the per-source-group rows of the last N tf bars
  (aggtrade/metrics/markprice). The base_frame window for feature evaluation is built
  from here. Assembly is delegated to `FeaturePlanPipelineRunner._assemble_base_frame`
  -> the SAME logic as the backtest (parity).
- Quote ring (1m OHLCV): the last M 1m bars for the broker quote index + the TP/SL
  barrier scan.

RAM is volatile; durability comes from the A.6 warm-up rebuilding from REST/parquet (this module
does not provide persistence).
"""

from __future__ import annotations

from collections import deque
from typing import Dict, Iterable, List, Optional, Tuple

import numpy as np
import pandas as pd


class LiveBarRing:
    """Per-group rows of the last N tf bars for (symbol, tf) (FIFO)."""

    def __init__(self, *, symbol: str, timeframe_ms: int, maxlen: int) -> None:
        self.symbol = str(symbol).upper().strip()
        self.timeframe_ms = int(timeframe_ms)
        if self.timeframe_ms <= 0:
            raise ValueError("timeframe_ms must be > 0")
        self._maxlen = max(1, int(maxlen))
        # Each item: {"timestamp": int, "groups": {group: 1-row DataFrame}}
        self._bars: "deque[dict]" = deque(maxlen=self._maxlen)

    def __len__(self) -> int:
        return len(self._bars)

    @property
    def maxlen(self) -> int:
        return self._maxlen

    def last_timestamp(self) -> Optional[int]:
        return int(self._bars[-1]["timestamp"]) if self._bars else None

    def append_bar(self, *, timestamp: int, group_rows: Dict[str, pd.DataFrame]) -> None:
        """Adds a closed tf bar. group_rows: {group: 1-row base sub-frame}.

        If the same timestamp arrives again (idempotent reprocessing), the last value is kept.
        """
        ts = int(timestamp)
        if ts % self.timeframe_ms != 0:
            raise ValueError(f"bar timestamp {ts} is not aligned with timeframe_ms {self.timeframe_ms}")
        clean: Dict[str, pd.DataFrame] = {}
        for group, frame in (group_rows or {}).items():
            if frame is None or len(frame) == 0:
                continue
            clean[group] = frame.reset_index(drop=True).iloc[[0]].copy()
        if self._bars and int(self._bars[-1]["timestamp"]) == ts:
            self._bars[-1] = {"timestamp": ts, "groups": clean}
            return
        self._bars.append({"timestamp": ts, "groups": clean})

    def bounds(self) -> Optional[Tuple[int, int]]:
        """(first_ts, last_ts_exclusive_end) -> for the time grid. None if empty."""
        if not self._bars:
            return None
        first = int(self._bars[0]["timestamp"])
        last = int(self._bars[-1]["timestamp"])
        return first, last + self.timeframe_ms

    def subframes(self, groups: Iterable[str]) -> Dict[str, pd.DataFrame]:
        """Merges all rows in the ring for the requested groups and returns a sub-frame."""
        out: Dict[str, pd.DataFrame] = {}
        for group in groups:
            rows: List[pd.DataFrame] = [
                b["groups"][group] for b in self._bars if group in b["groups"]
            ]
            if rows:
                out[group] = pd.concat(rows, axis=0, ignore_index=True)
        return out


class LiveQuoteRing:
    """The last M 1m OHLCV bars for the broker (FIFO)."""

    def __init__(self, *, symbol: str, maxlen: int) -> None:
        self.symbol = str(symbol).upper().strip()
        self._maxlen = max(1, int(maxlen))
        self._rows: "deque[pd.DataFrame]" = deque(maxlen=self._maxlen)

    def __len__(self) -> int:
        return len(self._rows)

    @property
    def maxlen(self) -> int:
        return self._maxlen

    def append_1m(self, row: pd.DataFrame) -> None:
        if row is None or len(row) == 0:
            return
        one = row.reset_index(drop=True).iloc[[0]].copy()
        ts = int(pd.to_numeric(one["timestamp"], errors="coerce").iloc[0])
        if self._rows:
            last_ts = int(pd.to_numeric(self._rows[-1]["timestamp"], errors="coerce").iloc[0])
            if ts == last_ts:
                self._rows[-1] = one
                return
        self._rows.append(one)

    def last_timestamp(self) -> Optional[int]:
        if not self._rows:
            return None
        return int(pd.to_numeric(self._rows[-1]["timestamp"], errors="coerce").iloc[0])

    def frame(self) -> pd.DataFrame:
        """Returns all 1m bars as a single frame sorted by timestamp."""
        if not self._rows:
            return pd.DataFrame(
                columns=["timestamp", "symbol", "price_open", "price_high", "price_low", "price_close", "price_volume"]
            )
        out = pd.concat(list(self._rows), axis=0, ignore_index=True)
        out["timestamp"] = pd.to_numeric(out["timestamp"], errors="coerce").astype(np.int64)
        out = out.sort_values("timestamp", kind="mergesort").drop_duplicates(
            subset=["timestamp"], keep="last"
        )
        return out.reset_index(drop=True)
