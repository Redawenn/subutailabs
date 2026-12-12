CREATE TABLE IF NOT EXISTS users (
    id UUID PRIMARY KEY,
    clerk_user_id TEXT NOT NULL,
    email TEXT NULL,
    display_name TEXT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE UNIQUE INDEX IF NOT EXISTS uq_users_clerk_user_id ON users(clerk_user_id);

DROP TABLE IF EXISTS stripe_webhook_events;
DROP TABLE IF EXISTS admin_audit_logs;
DROP TABLE IF EXISTS admin_users;
DROP TABLE IF EXISTS usage_events;
DROP TABLE IF EXISTS usage_reservations;
DROP TABLE IF EXISTS monthly_usage_counters;
DROP TABLE IF EXISTS run_artifacts;
DROP TABLE IF EXISTS run_trade_rows;
DROP TABLE IF EXISTS run_events;
DROP TABLE IF EXISTS dispatch_outbox;
DROP TABLE IF EXISTS run_configs;
DROP TABLE IF EXISTS runs;
DROP TABLE IF EXISTS saved_models;
DROP TABLE IF EXISTS saved_label_sets;
DROP TABLE IF EXISTS saved_strategies;
DROP TABLE IF EXISTS saved_feature_sets;
DROP TABLE IF EXISTS saved_datasets;
DROP TABLE IF EXISTS notifications;
DROP TABLE IF EXISTS user_plan_assignments;
DROP TABLE IF EXISTS subscription_plans;

CREATE TABLE IF NOT EXISTS admin_users (
    user_id UUID PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    is_active BOOLEAN NOT NULL DEFAULT TRUE,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    created_by_user_id UUID NULL REFERENCES users(id) ON DELETE SET NULL,
    note TEXT NULL
);

CREATE INDEX IF NOT EXISTS idx_admin_users_is_active ON admin_users(is_active);

CREATE TABLE IF NOT EXISTS admin_audit_logs (
    id BIGSERIAL PRIMARY KEY,
    occurred_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    actor_user_id UUID NULL REFERENCES users(id) ON DELETE SET NULL,
    endpoint TEXT NOT NULL,
    http_method TEXT NOT NULL,
    action TEXT NOT NULL,
    outcome TEXT NOT NULL CHECK (outcome IN ('success', 'denied', 'failed')),
    target_user_id UUID NULL REFERENCES users(id) ON DELETE SET NULL,
    details_json JSONB NOT NULL DEFAULT '{}'::jsonb
);

CREATE INDEX IF NOT EXISTS idx_admin_audit_logs_occurred ON admin_audit_logs(occurred_at DESC);
CREATE INDEX IF NOT EXISTS idx_admin_audit_logs_actor_occurred ON admin_audit_logs(actor_user_id, occurred_at DESC);
CREATE INDEX IF NOT EXISTS idx_admin_audit_logs_outcome_occurred ON admin_audit_logs(outcome, occurred_at DESC);

CREATE TABLE IF NOT EXISTS subscription_plans (
    plan_key TEXT PRIMARY KEY CHECK (plan_key IN ('free', 'starter', 'pro', 'enterprise')),
    display_name TEXT NOT NULL,
    description TEXT NOT NULL,
    is_public BOOLEAN NOT NULL DEFAULT TRUE,
    is_enterprise BOOLEAN NOT NULL DEFAULT FALSE,
    sort_order INT NOT NULL DEFAULT 0,
    limits_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    capabilities_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE TABLE IF NOT EXISTS user_plan_assignments (
    user_id UUID PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
    plan_key TEXT NOT NULL REFERENCES subscription_plans(plan_key),
    source TEXT NOT NULL DEFAULT 'default',
    assigned_by TEXT NULL,
    note TEXT NULL,
    assigned_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_user_plan_assignments_plan ON user_plan_assignments(plan_key, updated_at DESC);

CREATE TABLE IF NOT EXISTS saved_datasets (
    id UUID PRIMARY KEY,
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    provider TEXT NOT NULL,
    market_type TEXT NOT NULL,
    symbol TEXT NOT NULL,
    timeframe TEXT NOT NULL CHECK (timeframe IN ('5m', '15m', '30m', '1h', '4h')),
    train_start_date TEXT NOT NULL,
    train_end_date TEXT NOT NULL,
    backtest_start_date TEXT NOT NULL,
    backtest_end_date TEXT NOT NULL,
    data_inputs_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    source_groups_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    estimated_train_rows INT NOT NULL DEFAULT 0,
    estimated_backtest_rows INT NOT NULL DEFAULT 0,
    status TEXT NOT NULL CHECK (status IN ('ready')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_saved_datasets_user_updated ON saved_datasets(user_id, updated_at DESC);
CREATE UNIQUE INDEX IF NOT EXISTS uq_saved_datasets_user_name ON saved_datasets(user_id, name);

CREATE TABLE IF NOT EXISTS saved_feature_sets (
    id UUID PRIMARY KEY,
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    description TEXT NULL,
    feature_mode TEXT NOT NULL CHECK (feature_mode IN ('create', 'select')),
    feature_plan_ui_spec JSONB NOT NULL DEFAULT '{}'::jsonb,
    canonical_plan_payload_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    canonical_plan_hash TEXT NOT NULL,
    max_lookback_bars INT NOT NULL,
    schema_version INT NOT NULL,
    op_catalog_version INT NOT NULL,
    feature_columns_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    required_source_groups_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    status TEXT NOT NULL CHECK (status IN ('ready')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_saved_feature_sets_user_updated ON saved_feature_sets(user_id, updated_at DESC);
CREATE UNIQUE INDEX IF NOT EXISTS uq_saved_feature_sets_user_name ON saved_feature_sets(user_id, name);
CREATE INDEX IF NOT EXISTS idx_saved_feature_sets_plan_hash ON saved_feature_sets(canonical_plan_hash);

CREATE TABLE IF NOT EXISTS saved_strategies (
    id UUID PRIMARY KEY,
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    description TEXT NULL,
    dataset_id UUID NOT NULL REFERENCES saved_datasets(id) ON DELETE RESTRICT,
    feature_set_id UUID NOT NULL REFERENCES saved_feature_sets(id) ON DELETE RESTRICT,
    timeframe TEXT NOT NULL CHECK (timeframe IN ('5m', '15m', '30m', '1h', '4h')),
    direction TEXT NOT NULL CHECK (direction IN ('long_only', 'short_only', 'long_short')),
    entry_rules_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    exit_rules_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    required_features_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    canonical_strategy_payload_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    canonical_strategy_hash TEXT NOT NULL,
    schema_version INT NOT NULL,
    op_catalog_version INT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('ready')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_saved_strategies_user_updated ON saved_strategies(user_id, updated_at DESC);
CREATE UNIQUE INDEX IF NOT EXISTS uq_saved_strategies_user_name ON saved_strategies(user_id, name);
CREATE INDEX IF NOT EXISTS idx_saved_strategies_hash ON saved_strategies(canonical_strategy_hash);
CREATE INDEX IF NOT EXISTS idx_saved_strategies_dataset ON saved_strategies(dataset_id);
CREATE INDEX IF NOT EXISTS idx_saved_strategies_feature_set ON saved_strategies(feature_set_id);

CREATE TABLE IF NOT EXISTS saved_label_sets (
    id UUID PRIMARY KEY,
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    description TEXT NULL,
    label_spec_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    canonical_label_spec_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    label_spec_hash TEXT NOT NULL,
    objective TEXT NOT NULL CHECK (objective IN (
        'future_return',
        'direction',
        'long_tp_sl_outcome',
        'short_tp_sl_outcome'
    )),
    output_format TEXT NOT NULL CHECK (output_format IN (
        'regression',
        'binary_classification',
        'three_class_classification',
        'multi_class_classification'
    )),
    target_column TEXT NOT NULL,
    class_mapping_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    required_source_fields_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    required_source_groups_json JSONB NOT NULL DEFAULT '[]'::jsonb,
    horizon_bars INT NOT NULL CHECK (horizon_bars > 0),
    schema_version INT NOT NULL,
    label_engine_version TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('ready')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_saved_label_sets_user_updated ON saved_label_sets(user_id, updated_at DESC);
CREATE UNIQUE INDEX IF NOT EXISTS uq_saved_label_sets_user_name ON saved_label_sets(user_id, name);
CREATE INDEX IF NOT EXISTS idx_saved_label_sets_spec_hash ON saved_label_sets(label_spec_hash);
CREATE INDEX IF NOT EXISTS idx_saved_label_sets_output ON saved_label_sets(output_format);

CREATE TABLE IF NOT EXISTS saved_models (
    id UUID PRIMARY KEY,
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    name TEXT NOT NULL,
    description TEXT NULL,
    model_type TEXT NOT NULL,
    objective TEXT NOT NULL,
    validation_strategy TEXT NOT NULL,
    model_preset_key TEXT NULL,
    modeltrainer_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    status TEXT NOT NULL CHECK (status IN ('ready')),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_saved_models_user_updated ON saved_models(user_id, updated_at DESC);
CREATE UNIQUE INDEX IF NOT EXISTS uq_saved_models_user_name ON saved_models(user_id, name);

CREATE TABLE IF NOT EXISTS runs (
    id UUID PRIMARY KEY,
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    run_name TEXT NOT NULL,
    notes TEXT NULL,
    run_type TEXT NOT NULL DEFAULT 'model' CHECK (run_type IN ('model', 'rule_based')),
    dataset_id UUID NULL REFERENCES saved_datasets(id) ON DELETE SET NULL,
    feature_set_id UUID NULL REFERENCES saved_feature_sets(id) ON DELETE SET NULL,
    label_set_id UUID NULL REFERENCES saved_label_sets(id) ON DELETE SET NULL,
    model_id UUID NULL REFERENCES saved_models(id) ON DELETE SET NULL,
    strategy_id UUID NULL REFERENCES saved_strategies(id) ON DELETE SET NULL,
    dataset_snapshot_id UUID NOT NULL,
    dataset_snapshot_name TEXT NOT NULL,
    feature_set_snapshot_id UUID NOT NULL,
    feature_set_snapshot_name TEXT NOT NULL,
    label_set_snapshot_id UUID NULL,
    label_set_snapshot_name TEXT NULL,
    model_snapshot_id UUID NULL,
    model_snapshot_name TEXT NULL,
    strategy_snapshot_id UUID NULL,
    strategy_snapshot_name TEXT NULL,
    notify_on_completion BOOLEAN NOT NULL DEFAULT FALSE,
    plan_key_at_creation TEXT NULL REFERENCES subscription_plans(plan_key),
    entitlement_snapshot_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    limits_snapshot_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    usage_run_reservation_id UUID NULL,
    usage_optimizer_reservation_id UUID NULL,
    artifact_retention_days_at_creation INT NULL CHECK (artifact_retention_days_at_creation >= 0),
    status TEXT NOT NULL CHECK (status IN (
        'created',
        'queued',
        'running',
        'uploading_results',
        'completed',
        'failed',
        'canceled'
    )),
    current_step TEXT NULL CHECK (current_step IN (
        'queued',
        'worker',
        'dataset',
        'training',
        'backtest',
        'uploading_results',
        'completed',
        'failed',
        'canceled'
    )),
    progress_pct INT NULL CHECK (progress_pct >= 0 AND progress_pct <= 100),
    last_event_sequence BIGINT NOT NULL DEFAULT 0,
    display_message TEXT NULL,
    error_message TEXT NULL,
    symbol TEXT NOT NULL,
    timeframe TEXT NOT NULL CHECK (timeframe IN ('5m', '15m', '30m', '1h', '4h')),
    requested_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    started_at TIMESTAMPTZ NULL,
    finished_at TIMESTAMPTZ NULL,
    artifact_root_path TEXT NULL,
    artifact_expires_at TIMESTAMPTZ NULL,
    artifact_deleted_at TIMESTAMPTZ NULL,
    model_summary_path TEXT NULL,
    backtest_summary_path TEXT NULL,
    prediction_summary_path TEXT NULL,
    decision_summary_path TEXT NULL,
    broker_summary_path TEXT NULL,
    equity_curve_path TEXT NULL,
    wallet_summary_path TEXT NULL,
    debug_log_path TEXT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_runs_user_created ON runs(user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_runs_status ON runs(status);
CREATE INDEX IF NOT EXISTS idx_runs_status_updated ON runs(status, updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_runs_dataset_id ON runs(dataset_id);
CREATE INDEX IF NOT EXISTS idx_runs_feature_set_id ON runs(feature_set_id);
CREATE INDEX IF NOT EXISTS idx_runs_label_set_id ON runs(label_set_id);
CREATE INDEX IF NOT EXISTS idx_runs_model_id ON runs(model_id);
CREATE INDEX IF NOT EXISTS idx_runs_strategy_id ON runs(strategy_id);
CREATE INDEX IF NOT EXISTS idx_runs_run_type ON runs(run_type);
CREATE INDEX IF NOT EXISTS idx_runs_active_parallel ON runs(user_id, status, updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_runs_artifact_expiry ON runs(status, artifact_expires_at) WHERE artifact_expires_at IS NOT NULL AND artifact_deleted_at IS NULL;

CREATE TABLE IF NOT EXISTS run_configs (
    run_id UUID PRIMARY KEY REFERENCES runs(id) ON DELETE CASCADE,
    config_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    config_hash TEXT NULL,
    canonical_plan_hash TEXT NULL,
    label_spec_hash TEXT NULL,
    compiled_run_config BYTEA NULL,
    compiled_encoding TEXT NULL,
    schema_version INT NULL,
    op_catalog_version INT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_run_configs_config_hash ON run_configs(config_hash);
CREATE INDEX IF NOT EXISTS idx_run_configs_plan_hash ON run_configs(canonical_plan_hash);
CREATE INDEX IF NOT EXISTS idx_run_configs_label_hash ON run_configs(label_spec_hash);

CREATE TABLE IF NOT EXISTS dispatch_outbox (
    id UUID PRIMARY KEY,
    run_id UUID NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    dispatch_payload_json JSONB NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('pending', 'published', 'failed')),
    publish_attempts INT NOT NULL DEFAULT 0,
    last_error TEXT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    published_at TIMESTAMPTZ NULL
);

CREATE UNIQUE INDEX IF NOT EXISTS uq_dispatch_outbox_run_id ON dispatch_outbox(run_id);
CREATE INDEX IF NOT EXISTS idx_dispatch_outbox_status_created ON dispatch_outbox(status, created_at);
CREATE INDEX IF NOT EXISTS idx_dispatch_outbox_user_created ON dispatch_outbox(user_id, created_at DESC);

CREATE TABLE IF NOT EXISTS idempotency_keys (
    id BIGSERIAL PRIMARY KEY,
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    endpoint TEXT NOT NULL,
    idempotency_key TEXT NOT NULL,
    request_hash TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('in_progress', 'completed')) DEFAULT 'in_progress',
    response_json JSONB NULL,
    response_status_code INT NULL,
    expires_at TIMESTAMPTZ NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (user_id, endpoint, idempotency_key)
);

CREATE INDEX IF NOT EXISTS idx_idempotency_keys_expires_at ON idempotency_keys(expires_at);
CREATE INDEX IF NOT EXISTS idx_idempotency_keys_user_endpoint_created ON idempotency_keys(user_id, endpoint, created_at DESC);

CREATE TABLE IF NOT EXISTS run_events (
    id BIGSERIAL PRIMARY KEY,
    event_id TEXT NOT NULL,
    event_sequence BIGINT NOT NULL,
    run_id UUID NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    status TEXT NOT NULL CHECK (status IN (
        'queued',
        'running',
        'uploading_results',
        'completed',
        'failed',
        'canceled'
    )),
    event_type TEXT NOT NULL,
    step TEXT NOT NULL CHECK (step IN (
        'queued',
        'worker',
        'dataset',
        'training',
        'backtest',
        'uploading_results',
        'completed',
        'failed',
        'canceled'
    )),
    message TEXT NOT NULL,
    progress_pct INT NULL CHECK (progress_pct >= 0 AND progress_pct <= 100),
    error_code TEXT NULL,
    error_message TEXT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE UNIQUE INDEX IF NOT EXISTS uq_run_events_event_id ON run_events(event_id);
CREATE UNIQUE INDEX IF NOT EXISTS uq_run_events_run_id_event_sequence ON run_events(run_id, event_sequence);
CREATE INDEX IF NOT EXISTS idx_run_events_run_id_sequence ON run_events(run_id, event_sequence);
CREATE INDEX IF NOT EXISTS idx_run_events_run_id_id ON run_events(run_id, id);
CREATE INDEX IF NOT EXISTS idx_run_events_user_id_id ON run_events(user_id, id);

CREATE TABLE IF NOT EXISTS run_artifacts (
    id BIGSERIAL PRIMARY KEY,
    run_id UUID NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
    artifact_key TEXT NOT NULL,
    artifact_path TEXT NOT NULL,
    artifact_type TEXT NOT NULL,
    visibility TEXT NOT NULL CHECK (visibility IN ('user_visible', 'admin_only')) DEFAULT 'user_visible',
    size_bytes BIGINT NULL,
    expires_at TIMESTAMPTZ NULL,
    metadata_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (run_id, artifact_key, artifact_path)
);

CREATE INDEX IF NOT EXISTS idx_run_artifacts_run_id ON run_artifacts(run_id);
CREATE INDEX IF NOT EXISTS idx_run_artifacts_run_visibility_id ON run_artifacts(run_id, visibility, id DESC);
CREATE INDEX IF NOT EXISTS idx_run_artifacts_expiry ON run_artifacts(expires_at) WHERE expires_at IS NOT NULL;

CREATE TABLE IF NOT EXISTS run_trade_rows (
    id BIGSERIAL PRIMARY KEY,
    run_id UUID NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    trade_id TEXT NOT NULL,
    entry_ts TIMESTAMPTZ NOT NULL,
    exit_ts TIMESTAMPTZ NOT NULL,
    side TEXT NOT NULL CHECK (side IN ('long', 'short')),
    entry_price DOUBLE PRECISION NOT NULL,
    exit_price DOUBLE PRECISION NOT NULL,
    gross_bps DOUBLE PRECISION NOT NULL,
    fee_bps DOUBLE PRECISION NOT NULL,
    net_bps DOUBLE PRECISION NOT NULL,
    hold_bars INT NOT NULL DEFAULT 0 CHECK (hold_bars >= 0),
    status TEXT NOT NULL CHECK (status IN ('win', 'loss', 'flat')),
    -- Explainability: why the trade opened/closed + cost breakdown (fee + spread + slippage).
    entry_reason_code TEXT NULL,
    close_reason_code TEXT NULL,
    spread_bps DOUBLE PRECISION NULL,
    slippage_bps DOUBLE PRECISION NULL,
    est_cost_bps DOUBLE PRECISION NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_run_trade_rows_run_entry_desc ON run_trade_rows(run_id, entry_ts DESC);
CREATE INDEX IF NOT EXISTS idx_run_trade_rows_run_side_entry_desc ON run_trade_rows(run_id, side, entry_ts DESC);
CREATE INDEX IF NOT EXISTS idx_run_trade_rows_run_trade_id ON run_trade_rows(run_id, trade_id);

-- ============================================================================
-- LIVE (forward paper-trading) tables
-- Long-lived and stoppable, so they use separate tables and a separate status machine
-- instead of runs/dispatch_outbox (work queue). Command: live.control.v1, event: live.events.v1.
-- ============================================================================

CREATE TABLE IF NOT EXISTS live_sessions (
    id UUID PRIMARY KEY,
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    session_name TEXT NOT NULL,
    -- A live session is derived from a completed run (trained model + compiled_run_config).
    source_run_id UUID NULL REFERENCES runs(id) ON DELETE SET NULL,
    model_id UUID NULL REFERENCES saved_models(id) ON DELETE SET NULL,
    symbol TEXT NOT NULL,
    timeframe TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN (
        'starting', 'live_running', 'live_paused', 'stopping', 'stopped', 'error'
    )),
    worker_id TEXT NULL,
    last_heartbeat_at TIMESTAMPTZ NULL,
    last_event_sequence BIGINT NOT NULL DEFAULT 0,
    compiled_live_config BYTEA NULL,
    compiled_encoding TEXT NULL,
    entitlement_snapshot_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    limits_snapshot_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    artifact_root_path TEXT NULL,
    -- Automatic shutdown budget (seconds) based on the subscription. NULL means unlimited.
    -- Resolved from entitlements and written at creation time (the worker enforces it).
    max_duration_seconds INTEGER NULL,
    -- Stop reason: 'manual' (user), 'duration_limit' (automatic), 'error'.
    stop_reason TEXT NULL,
    error_message TEXT NULL,
    started_at TIMESTAMPTZ NULL,
    stopped_at TIMESTAMPTZ NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_live_sessions_user_updated ON live_sessions(user_id, updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_live_sessions_active ON live_sessions(user_id, status, updated_at DESC);
CREATE INDEX IF NOT EXISTS idx_live_sessions_status_heartbeat ON live_sessions(status, last_heartbeat_at);
CREATE INDEX IF NOT EXISTS idx_live_sessions_worker ON live_sessions(worker_id, status);

CREATE TABLE IF NOT EXISTS live_session_events (
    id BIGSERIAL PRIMARY KEY,
    event_id TEXT NOT NULL,
    event_sequence BIGINT NOT NULL,
    session_id UUID NOT NULL REFERENCES live_sessions(id) ON DELETE CASCADE,
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    status TEXT NOT NULL CHECK (status IN (
        'starting', 'live_running', 'live_paused', 'stopping', 'stopped', 'error'
    )),
    event_type TEXT NOT NULL,
    message TEXT NOT NULL,
    payload_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    error_code TEXT NULL,
    error_message TEXT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE UNIQUE INDEX IF NOT EXISTS uq_live_session_events_event_id ON live_session_events(event_id);
CREATE UNIQUE INDEX IF NOT EXISTS uq_live_session_events_seq ON live_session_events(session_id, event_sequence);
CREATE INDEX IF NOT EXISTS idx_live_session_events_session_id ON live_session_events(session_id, id);
CREATE INDEX IF NOT EXISTS idx_live_session_events_user_id ON live_session_events(user_id, id);

CREATE TABLE IF NOT EXISTS live_session_trade_rows (
    id BIGSERIAL PRIMARY KEY,
    session_id UUID NOT NULL REFERENCES live_sessions(id) ON DELETE CASCADE,
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    trade_id TEXT NOT NULL,
    entry_ts TIMESTAMPTZ NOT NULL,
    -- Exit/result fields may be NULL for a position that is still open (updated when it closes).
    exit_ts TIMESTAMPTZ NULL,
    side TEXT NOT NULL CHECK (side IN ('long', 'short')),
    entry_price DOUBLE PRECISION NOT NULL,
    exit_price DOUBLE PRECISION NULL,
    gross_bps DOUBLE PRECISION NULL,
    fee_bps DOUBLE PRECISION NULL,
    net_bps DOUBLE PRECISION NULL,
    hold_bars INT NOT NULL DEFAULT 0 CHECK (hold_bars >= 0),
    status TEXT NOT NULL CHECK (status IN ('open', 'win', 'loss', 'flat')),
    entry_reason_code TEXT NULL,
    close_reason_code TEXT NULL,
    spread_bps DOUBLE PRECISION NULL,
    slippage_bps DOUBLE PRECISION NULL,
    est_cost_bps DOUBLE PRECISION NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (session_id, trade_id)
);

CREATE INDEX IF NOT EXISTS idx_live_trade_rows_session_entry_desc ON live_session_trade_rows(session_id, entry_ts DESC);
CREATE INDEX IF NOT EXISTS idx_live_trade_rows_session_status ON live_session_trade_rows(session_id, status, entry_ts DESC);

-- FULL performance summary computed when a live session ends (manually or automatically).
-- Counterpart of the backtest's results/backtest_summary.json + equity_curve.json; backtest-specific
-- model explainability (SHAP/feature_importance) is NOT included -- performance metrics only.
-- Artifacts: artifacts/users/<user>/live/<session>/{paperbroker,results}/.
CREATE TABLE IF NOT EXISTS live_session_results (
    session_id UUID PRIMARY KEY REFERENCES live_sessions(id) ON DELETE CASCADE,
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    -- Durations / close
    duration_seconds INTEGER NOT NULL DEFAULT 0,
    stop_reason TEXT NULL,
    -- Key performance metrics (columns for lists/cards; the full set is in summary_json)
    trade_count INTEGER NOT NULL DEFAULT 0,
    win_rate_pct DOUBLE PRECISION NULL,
    avg_net_bps DOUBLE PRECISION NULL,
    cumulative_net_bps DOUBLE PRECISION NULL,
    net_pnl_quote DOUBLE PRECISION NULL,
    gross_pnl_quote DOUBLE PRECISION NULL,
    sharpe DOUBLE PRECISION NULL,
    sortino DOUBLE PRECISION NULL,
    calmar DOUBLE PRECISION NULL,
    profit_factor DOUBLE PRECISION NULL,
    max_drawdown_bps DOUBLE PRECISION NULL,
    max_drawdown_quote DOUBLE PRECISION NULL,
    final_equity DOUBLE PRECISION NULL,
    total_return_pct DOUBLE PRECISION NULL,
    -- Artifact paths (detailed, like backtests)
    artifact_root_path TEXT NULL,
    paperbroker_dir TEXT NULL,
    results_dir TEXT NULL,
    live_summary_path TEXT NULL,
    equity_curve_path TEXT NULL,
    trades_path TEXT NULL,
    wallet_timeline_path TEXT NULL,
    -- Full metric set + equity curve (the frontend reads it from one place)
    summary_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    equity_curve_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_live_session_results_user ON live_session_results(user_id, created_at DESC);

CREATE TABLE IF NOT EXISTS notifications (
    id BIGSERIAL PRIMARY KEY,
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    run_id UUID NULL REFERENCES runs(id) ON DELETE CASCADE,
    type TEXT NOT NULL,
    title TEXT NOT NULL,
    message TEXT NOT NULL,
    read_at TIMESTAMPTZ NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    UNIQUE (run_id, type)
);

CREATE INDEX IF NOT EXISTS idx_notifications_user_created ON notifications(user_id, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_notifications_user_unread ON notifications(user_id, read_at, created_at DESC);

CREATE TABLE IF NOT EXISTS monthly_usage_counters (
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    period_utc TEXT NOT NULL CHECK (period_utc ~ '^[0-9]{4}-(0[1-9]|1[0-2])$'),
    runs_reserved INT NOT NULL DEFAULT 0 CHECK (runs_reserved >= 0),
    runs_consumed INT NOT NULL DEFAULT 0 CHECK (runs_consumed >= 0),
    runs_released INT NOT NULL DEFAULT 0 CHECK (runs_released >= 0),
    optimizer_trials_reserved INT NOT NULL DEFAULT 0 CHECK (optimizer_trials_reserved >= 0),
    optimizer_trials_consumed INT NOT NULL DEFAULT 0 CHECK (optimizer_trials_consumed >= 0),
    optimizer_trials_released INT NOT NULL DEFAULT 0 CHECK (optimizer_trials_released >= 0),
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    PRIMARY KEY (user_id, period_utc)
);

CREATE INDEX IF NOT EXISTS idx_monthly_usage_counters_period ON monthly_usage_counters(period_utc, updated_at DESC);

CREATE TABLE IF NOT EXISTS usage_reservations (
    id UUID PRIMARY KEY,
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    run_id UUID NULL REFERENCES runs(id) ON DELETE CASCADE,
    period_utc TEXT NOT NULL CHECK (period_utc ~ '^[0-9]{4}-(0[1-9]|1[0-2])$'),
    metric_key TEXT NOT NULL CHECK (metric_key IN ('runs', 'optimizer_trials')),
    amount INT NOT NULL CHECK (amount > 0),
    consumed_amount INT NOT NULL DEFAULT 0 CHECK (consumed_amount >= 0),
    released_amount INT NOT NULL DEFAULT 0 CHECK (released_amount >= 0),
    status TEXT NOT NULL CHECK (status IN ('reserved', 'consumed', 'released')),
    source TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_usage_reservations_user_period ON usage_reservations(user_id, period_utc, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_usage_reservations_run ON usage_reservations(run_id);

CREATE TABLE IF NOT EXISTS usage_events (
    id BIGSERIAL PRIMARY KEY,
    user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    run_id UUID NULL REFERENCES runs(id) ON DELETE SET NULL,
    reservation_id UUID NULL REFERENCES usage_reservations(id) ON DELETE SET NULL,
    period_utc TEXT NOT NULL CHECK (period_utc ~ '^[0-9]{4}-(0[1-9]|1[0-2])$'),
    event_type TEXT NOT NULL CHECK (event_type IN (
        'run_reserved',
        'run_consumed',
        'run_released',
        'optimizer_trials_reserved',
        'optimizer_trials_consumed',
        'optimizer_trials_released',
        'manual_adjustment'
    )),
    metric_key TEXT NOT NULL CHECK (metric_key IN ('runs', 'optimizer_trials')),
    delta INT NOT NULL,
    metadata_json JSONB NOT NULL DEFAULT '{}'::jsonb,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_usage_events_user_period ON usage_events(user_id, period_utc, created_at DESC);
CREATE INDEX IF NOT EXISTS idx_usage_events_run ON usage_events(run_id, created_at DESC);

CREATE TABLE IF NOT EXISTS stripe_webhook_events (
    id BIGSERIAL PRIMARY KEY,
    stripe_event_id TEXT NOT NULL UNIQUE,
    event_type TEXT NOT NULL,
    livemode BOOLEAN NULL,
    payload_json JSONB NOT NULL,
    received_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    processed_at TIMESTAMPTZ NULL,
    process_status TEXT NOT NULL DEFAULT 'received' CHECK (process_status IN ('received', 'processed', 'ignored', 'failed')),
    process_error TEXT NULL
);

CREATE INDEX IF NOT EXISTS idx_stripe_webhook_events_type_received ON stripe_webhook_events(event_type, received_at DESC);

INSERT INTO subscription_plans (
    plan_key,
    display_name,
    description,
    is_public,
    is_enterprise,
    sort_order,
    limits_json,
    capabilities_json,
    created_at,
    updated_at
)
VALUES
(
    'free',
    'Free',
    'Try the product with strict guardrails.',
    TRUE,
    FALSE,
    10,
    '{
        "max_datasets": 2,
        "max_feature_sets": 3,
        "max_label_sets": 3,
        "max_models": 3,
        "max_strategies": 10,
        "max_strategy_entry_rules": 4,
        "max_strategy_exit_rules": 4,
        "max_strategy_conditions_per_rule": 4,
        "max_strategy_total_conditions": 16,
        "max_train_days": 120,
        "max_backtest_days": 60,
        "max_parallel_runs": 1,
        "max_active_live_sessions": 1,
        "max_live_session_duration_seconds": 21600,
        "monthly_run_limit": 20,
        "monthly_optimizer_trials": 0,
        "optimizer_max_runs_per_campaign": 0,
        "max_features_per_set": 12,
        "max_nodes_per_feature": 24,
        "max_operation_nodes_per_feature": 10,
        "max_sources_per_feature": 3,
        "allowed_source_groups": ["aggtrade"],
        "allowed_opset_profile": "basic",
        "allowed_builtins": ["rsi", "ema", "sma", "wma", "atr", "natr", "adx", "cci", "mfi", "obv", "roc", "mom", "willr", "stoch", "stochrsi", "bbands", "macd", "trix", "ultosc", "adosc"],
        "export_tier": "none",
        "metrics_tier": "basic",
        "artifact_retention_days": 7,
        "hyperparam_tier": "preset_only",
        "allowed_model_types": ["LightGBM"]
    }'::jsonb,
    '{
        "allow_basic_run": true,
        "allow_advanced_run": true,
        "allow_rule_based_run": true,
        "allow_optimizer": false,
        "allow_shap": false,
        "allow_live": true,
        "allow_artifact_download": false
    }'::jsonb,
    NOW(),
    NOW()
),
(
    'starter',
    'Starter',
    'Paid individual plan for regular research usage.',
    TRUE,
    FALSE,
    20,
    '{
        "max_datasets": 20,
        "max_feature_sets": 30,
        "max_label_sets": 20,
        "max_models": 20,
        "max_strategies": 60,
        "max_strategy_entry_rules": 12,
        "max_strategy_exit_rules": 12,
        "max_strategy_conditions_per_rule": 8,
        "max_strategy_total_conditions": 96,
        "max_train_days": 365,
        "max_backtest_days": 180,
        "max_parallel_runs": 2,
        "max_active_live_sessions": 2,
        "max_live_session_duration_seconds": 86400,
        "monthly_run_limit": 120,
        "monthly_optimizer_trials": 500,
        "optimizer_max_runs_per_campaign": 50,
        "max_features_per_set": 40,
        "max_nodes_per_feature": 64,
        "max_operation_nodes_per_feature": 40,
        "max_sources_per_feature": 8,
        "allowed_source_groups": ["aggtrade", "metrics", "markprice"],
        "allowed_opset_profile": "all",
        "allowed_builtins": ["rsi", "ema", "sma", "wma", "atr", "natr", "adx", "cci", "mfi", "obv", "roc", "mom", "willr", "stoch", "stochrsi", "bbands", "macd", "trix", "ultosc", "adosc"],
        "export_tier": "summary",
        "metrics_tier": "standard",
        "artifact_retention_days": 30,
        "hyperparam_tier": "editable",
        "allowed_model_types": ["LightGBM"]
    }'::jsonb,
    '{
        "allow_basic_run": true,
        "allow_advanced_run": true,
        "allow_rule_based_run": true,
        "allow_optimizer": true,
        "allow_shap": false,
        "allow_live": true,
        "allow_artifact_download": true
    }'::jsonb,
    NOW(),
    NOW()
),
(
    'pro',
    'Pro',
    'Advanced plan for heavy and parallel workloads.',
    TRUE,
    FALSE,
    30,
    '{
        "max_datasets": 200,
        "max_feature_sets": 300,
        "max_label_sets": 100,
        "max_models": 100,
        "max_strategies": 600,
        "max_strategy_entry_rules": 40,
        "max_strategy_exit_rules": 40,
        "max_strategy_conditions_per_rule": 12,
        "max_strategy_total_conditions": 320,
        "max_train_days": 1460,
        "max_backtest_days": 1095,
        "max_parallel_runs": 6,
        "max_active_live_sessions": 5,
        "max_live_session_duration_seconds": 259200,
        "monthly_run_limit": 1000,
        "monthly_optimizer_trials": 10000,
        "optimizer_max_runs_per_campaign": 300,
        "max_features_per_set": 120,
        "max_nodes_per_feature": 128,
        "max_operation_nodes_per_feature": 90,
        "max_sources_per_feature": 12,
        "allowed_source_groups": ["aggtrade", "metrics", "markprice"],
        "allowed_opset_profile": "all",
        "allowed_builtins": ["rsi", "ema", "sma", "wma", "atr", "natr", "adx", "cci", "mfi", "obv", "roc", "mom", "willr", "stoch", "stochrsi", "bbands", "macd", "trix", "ultosc", "adosc"],
        "export_tier": "full",
        "metrics_tier": "advanced",
        "artifact_retention_days": 120,
        "hyperparam_tier": "editable",
        "allowed_model_types": ["LightGBM"]
    }'::jsonb,
    '{
        "allow_basic_run": true,
        "allow_advanced_run": true,
        "allow_rule_based_run": true,
        "allow_optimizer": true,
        "allow_shap": true,
        "allow_live": true,
        "allow_artifact_download": true
    }'::jsonb,
    NOW(),
    NOW()
),
(
    'enterprise',
    'Enterprise',
    'Manually assigned private enterprise plan.',
    FALSE,
    TRUE,
    40,
    '{
        "max_datasets": 10000,
        "max_feature_sets": 10000,
        "max_label_sets": 10000,
        "max_models": 10000,
        "max_strategies": 20000,
        "max_strategy_entry_rules": 120,
        "max_strategy_exit_rules": 120,
        "max_strategy_conditions_per_rule": 20,
        "max_strategy_total_conditions": 2400,
        "max_train_days": 3650,
        "max_backtest_days": 3650,
        "max_parallel_runs": 50,
        "max_active_live_sessions": 50,
        "max_live_session_duration_seconds": 2592000,
        "monthly_run_limit": 50000,
        "monthly_optimizer_trials": 500000,
        "optimizer_max_runs_per_campaign": 5000,
        "max_features_per_set": 400,
        "max_nodes_per_feature": 400,
        "max_operation_nodes_per_feature": 300,
        "max_sources_per_feature": 30,
        "allowed_source_groups": ["aggtrade", "metrics", "markprice"],
        "allowed_opset_profile": "all",
        "allowed_builtins": ["rsi", "ema", "sma", "wma", "atr", "natr", "adx", "cci", "mfi", "obv", "roc", "mom", "willr", "stoch", "stochrsi", "bbands", "macd", "trix", "ultosc", "adosc"],
        "export_tier": "full",
        "metrics_tier": "advanced",
        "artifact_retention_days": 365,
        "hyperparam_tier": "editable",
        "allowed_model_types": ["LightGBM"]
    }'::jsonb,
    '{
        "allow_basic_run": true,
        "allow_advanced_run": true,
        "allow_rule_based_run": true,
        "allow_optimizer": true,
        "allow_shap": true,
        "allow_live": true,
        "allow_artifact_download": true
    }'::jsonb,
    NOW(),
    NOW()
)
ON CONFLICT (plan_key)
DO UPDATE SET
    display_name = EXCLUDED.display_name,
    description = EXCLUDED.description,
    is_public = EXCLUDED.is_public,
    is_enterprise = EXCLUDED.is_enterprise,
    sort_order = EXCLUDED.sort_order,
    limits_json = EXCLUDED.limits_json,
    capabilities_json = EXCLUDED.capabilities_json,
    updated_at = NOW();

INSERT INTO user_plan_assignments (
    user_id,
    plan_key,
    source,
    assigned_by,
    note,
    assigned_at,
    updated_at
)
SELECT
    u.id,
    'free',
    'default',
    NULL,
    'Auto-assigned for existing users after schema apply.',
    NOW(),
    NOW()
FROM users u
ON CONFLICT (user_id) DO NOTHING;
