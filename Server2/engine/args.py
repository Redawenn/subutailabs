"""
Hardcoded runtime configuration.
Edit this file to change run parameters.
"""

DEFAULT_JOB_CONFIG = {
    "symbol": "BTCUSDT",
    "start_date": "01.10.2025",
    "end_date": "01.04.2026",
    "backtest_start_date": "02.04.2026",
    "backtest_end_date": "16.04.2026",
    "modeltrainer": {
        "model_name": None,
        "primary_horizon_bars": None,
        "n_folds": None,
        "min_train_bars": None,
        "purge_bars": None,
        "embargo_bars": None,
        "unc_floor_bps": None,
        "optimizer_enabled": False,
        "optimizer_max_runs": None,
        "shap_enabled": False,
    },
    "decision": {
        "buffer_bps": None,
        "min_edge_score": None,
        "unc_floor_bps": None,
        "fee_bps": None,
        "spread_bps": None,
        "slippage_bps": None,
    },
    "paperbroker": {
        "order_qty": None,
    },
}
