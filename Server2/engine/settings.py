from pathlib import Path


REPO_ROOT = Path(__file__).resolve().parents[2]

DEFAULT_PARQUET_ROOT = str((REPO_ROOT / "artifacts" / "datasets" / "training_data" / "parquets").resolve())
DEFAULT_DATASET_ARTIFACT_ROOT = str((REPO_ROOT / "artifacts" / "datasets").resolve())
DEFAULT_MODEL_ARTIFACT_ROOT = str((REPO_ROOT / "artifacts" / "models").resolve())
DEFAULT_RUN_ARTIFACT_ROOT = str((REPO_ROOT / "artifacts" / "runs").resolve())
DEFAULT_USER_ARTIFACT_ROOT = str((REPO_ROOT / "artifacts" / "users").resolve())

# Decision defaults (single-process runtime)
DEFAULT_INPUT_TOPIC = "predictions.replay"
DEFAULT_OUTPUT_TOPIC = "decisions.replay"
DEFAULT_BUFFER_BPS = 1.0
DEFAULT_MIN_EDGE_SCORE = 0.0
# Minimum class probability (confidence) threshold for classification decisions.
# Even if the predicted class is directional, no trade is opened when the confidence is below this threshold.
DEFAULT_MIN_CONFIDENCE = 0.5
DEFAULT_UNC_FLOOR_BPS = 1.0
DEFAULT_FEE_BPS = 10.0
DEFAULT_SPREAD_BPS = 2.0
DEFAULT_SLIPPAGE_BPS = 3.0
DEFAULT_HOLDING_BARS = 3
LOG_EACH_DECISION = False
LOG_PROGRESS_EVERY = 500
REPLAY_LOG_PROGRESS_EVERY = 500

# PaperBroker defaults (single-process runtime)
# Broker replay data = symbol-specific 1m klines OHLCV (normalized market_data).
# main.py resolves the real path per symbol at runtime (normalized_parquet_source_dir);
# the value below is only a semantic root (a rough placeholder used when data_dir is not given).
DEFAULT_REPLAY_DATA_DIR = str(
    (REPO_ROOT / "artifacts" / "datasets" / "market_data" / "normalized" / "parquet").resolve()
)
DEFAULT_ARTIFACT_ROOT = str((REPO_ROOT / "artifacts" / "paperbroker").resolve())
DEFAULT_BAR_INTERVAL_MS = 5 * 60 * 1000
DEFAULT_DECISION_TO_EXECUTION_DELAY_BARS = 1
DEFAULT_FORCE_CLOSE_ON_STOP = True
DEFAULT_MAX_QUOTE_AGE_MS = DEFAULT_BAR_INTERVAL_MS
DEFAULT_ORDER_QTY = 1.0
# Wallet (paper balance) defaults: notional = equity_fraction * equity * leverage.
DEFAULT_INITIAL_BALANCE = 10_000.0
DEFAULT_EQUITY_FRACTION = 0.10
DEFAULT_LEVERAGE = 1.0
DEFAULT_TAKER_FEE_BPS = 10.0
TOPIC_PAPERBROKER_FILLS = "paperbroker.fills"
TOPIC_PAPERBROKER_POSITIONS = "paperbroker.positions"
TOPIC_PAPERBROKER_TRADES_CLOSED = "paperbroker.trades_closed"
