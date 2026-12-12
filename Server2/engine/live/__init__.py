"""Live mode subsystem.

This package extends the existing backtest/replay pipeline into a forward-looking live
mode. Core principle: the logic stays exactly the same; only the data source changes
(instead of bulk parquet reads, bars built from live WS data with a schema bit-identical to replay).

Modules (added in phases):
- live_aggregator      : builds a single-bar normalized frame from the live trade/kline stream
                         (reuses the pure precompute functions to guarantee bit parity).
- binance_live_feed    : aiohttp WS + REST multiplexing, reconnects, ref-counting (Phase 1).
- live_warmup          : lookback backfill (REST + parquet) (Phase 2).
- live_ring_buffer     : (symbol, tf) and 1m FIFO ring buffers (Phase 2).
- live_forward_pipeline: predict -> Decision -> PaperBroker forward chain (Phase 2).

This code runs IN-PROCESS in the worker process (NOT Docker); same pattern as
preview_handler. `engine.*` imports resolve when `Server2` is on sys.path, and
`tools.*`/`services.*` imports resolve when the repository root is on sys.path.
"""
