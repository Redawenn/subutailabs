from typing import Any, Dict, List, Literal, Optional
from uuid import UUID

from pydantic import BaseModel, Field, model_validator

from services.shared_contracts.run_contracts import (
    RunEventStatus,
    RunEventStep,
    RunState,
)


class UserResponse(BaseModel):
    id: str
    clerk_user_id: str
    email: Optional[str] = None
    display_name: Optional[str] = None


DatasetDataSource = Literal["ohlcv", "aggtrade", "metrics", "markprice"]
FeatureMode = Literal["create", "select"]
StrategyDirection = Literal["long_only", "short_only", "long_short"]
Timeframe = Literal["5m", "15m", "30m", "1h", "4h"]


class SavedDatasetCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    provider: str = Field(min_length=1, max_length=64)
    market_type: str = Field(min_length=1, max_length=64)
    symbol: str = Field(min_length=3, max_length=24)
    timeframe: Timeframe = "5m"
    train_start_date: str = Field(min_length=10, max_length=10)
    train_end_date: str = Field(min_length=10, max_length=10)
    backtest_start_date: str = Field(min_length=10, max_length=10)
    backtest_end_date: str = Field(min_length=10, max_length=10)


class SavedDatasetPatchRequest(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=128)
    provider: Optional[str] = Field(default=None, min_length=1, max_length=64)
    market_type: Optional[str] = Field(default=None, min_length=1, max_length=64)
    symbol: Optional[str] = Field(default=None, min_length=3, max_length=24)
    timeframe: Optional[Timeframe] = None
    train_start_date: Optional[str] = Field(default=None, min_length=10, max_length=10)
    train_end_date: Optional[str] = Field(default=None, min_length=10, max_length=10)
    backtest_start_date: Optional[str] = Field(default=None, min_length=10, max_length=10)
    backtest_end_date: Optional[str] = Field(default=None, min_length=10, max_length=10)


class SavedDatasetResponse(BaseModel):
    id: str
    name: str
    provider: str
    market_type: str
    symbol: str
    timeframe: Timeframe
    train_start_date: str
    train_end_date: str
    backtest_start_date: str
    backtest_end_date: str
    data_sources: List[DatasetDataSource] = Field(default_factory=list)
    source_groups: List[str] = Field(default_factory=list)
    estimated_train_rows: int = 0
    estimated_backtest_rows: int = 0
    status: Literal["ready"]
    created_at: str
    updated_at: str


class SavedFeatureSetCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    description: Optional[str] = Field(default=None, max_length=1000)
    feature_mode: FeatureMode
    feature_plan_ui_spec: Dict[str, Any] = Field(default_factory=dict)


class SavedFeatureSetPatchRequest(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=128)
    description: Optional[str] = Field(default=None, max_length=1000)
    feature_mode: Optional[FeatureMode] = None
    feature_plan_ui_spec: Optional[Dict[str, Any]] = None


class SavedFeatureSetResponse(BaseModel):
    id: str
    name: str
    description: Optional[str] = None
    feature_mode: FeatureMode
    feature_plan_ui_spec: Dict[str, Any] = Field(default_factory=dict)
    canonical_plan_hash: str
    max_lookback_bars: int
    schema_version: int
    op_catalog_version: int
    feature_columns: List[str] = Field(default_factory=list)
    required_source_groups: List[str] = Field(default_factory=list)
    status: Literal["ready"]
    created_at: str
    updated_at: str


class FeatureSetPreviewRequest(BaseModel):
    dataset_id: UUID
    feature_mode: FeatureMode
    feature_plan_ui_spec: Dict[str, Any] = Field(default_factory=dict)
    limit: int = Field(default=200, ge=1, le=2000)


class FeatureValidationCheck(BaseModel):
    key: str
    label: str
    status: Literal["passed", "failed"]
    message: Optional[str] = None


class FeatureValidationSummary(BaseModel):
    status: Literal["valid", "invalid"]
    checks: List[FeatureValidationCheck] = Field(default_factory=list)


class FeaturePreviewTable(BaseModel):
    columns: List[str] = Field(default_factory=list)
    row_count: int = 0
    rows: List[Dict[str, Any]] = Field(default_factory=list)


class FeatureSetPreviewResponse(BaseModel):
    feature_mode: FeatureMode
    timeframe: Timeframe
    schema_version: int
    op_catalog_version: int
    canonical_plan_hash: str
    max_lookback_bars: int
    feature_columns: List[str] = Field(default_factory=list)
    required_source_groups: List[str] = Field(default_factory=list)
    validation: FeatureValidationSummary
    preview: FeaturePreviewTable


class IndicatorCatalogParamResponse(BaseModel):
    name: str
    type: str
    default: Any = None
    min: Optional[float] = None
    max: Optional[float] = None
    options: Optional[List[str]] = None


class IndicatorCatalogItemResponse(BaseModel):
    key: str
    label: str
    category: str
    formula: str
    source_groups: List[str] = Field(default_factory=list)
    required_fields: List[str] = Field(default_factory=list)
    params: List[IndicatorCatalogParamResponse] = Field(default_factory=list)
    outputs: List[str] = Field(default_factory=list)
    default_output: Optional[str] = None


class SavedLabelSetCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    description: Optional[str] = Field(default=None, max_length=1000)
    label_spec: Dict[str, Any] = Field(default_factory=dict)


class SavedLabelSetPatchRequest(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=128)
    description: Optional[str] = Field(default=None, max_length=1000)
    label_spec: Optional[Dict[str, Any]] = None


class SavedLabelSetResponse(BaseModel):
    id: str
    name: str
    description: Optional[str] = None
    label_spec: Dict[str, Any] = Field(default_factory=dict)
    canonical_label_spec: Dict[str, Any] = Field(default_factory=dict)
    label_spec_hash: str
    objective: str
    output_format: str
    target_column: str
    class_mapping: Dict[str, str] = Field(default_factory=dict)
    required_source_groups: List[str] = Field(default_factory=list)
    status: Literal["ready"]
    created_at: str
    updated_at: str


class SavedModelCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    description: Optional[str] = Field(default=None, max_length=1000)
    model_type: str = Field(min_length=1, max_length=64)
    objective: str = Field(min_length=1, max_length=64)
    validation_strategy: str = Field(min_length=1, max_length=64)
    preset_key: Optional[str] = Field(default=None, min_length=1, max_length=32)
    modeltrainer: Dict[str, Any] = Field(default_factory=dict)


class SavedModelPatchRequest(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=128)
    description: Optional[str] = Field(default=None, max_length=1000)
    model_type: Optional[str] = Field(default=None, min_length=1, max_length=64)
    objective: Optional[str] = Field(default=None, min_length=1, max_length=64)
    validation_strategy: Optional[str] = Field(default=None, min_length=1, max_length=64)
    preset_key: Optional[str] = Field(default=None, min_length=1, max_length=32)
    modeltrainer: Optional[Dict[str, Any]] = None


class SavedModelResponse(BaseModel):
    id: str
    name: str
    description: Optional[str] = None
    model_type: str
    objective: str
    validation_strategy: str
    preset_key: Optional[str] = None
    modeltrainer: Dict[str, Any] = Field(default_factory=dict)
    status: Literal["ready"]
    created_at: str
    updated_at: str


class SavedStrategyCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=128)
    description: Optional[str] = Field(default=None, max_length=1000)
    dataset_id: UUID
    feature_set_id: UUID
    direction: StrategyDirection
    entry_rules: List[Dict[str, Any]] = Field(default_factory=list)
    exit_rules: List[Dict[str, Any]] = Field(default_factory=list)


class SavedStrategyPatchRequest(BaseModel):
    name: Optional[str] = Field(default=None, min_length=1, max_length=128)
    description: Optional[str] = Field(default=None, max_length=1000)
    dataset_id: Optional[UUID] = None
    feature_set_id: Optional[UUID] = None
    direction: Optional[StrategyDirection] = None
    entry_rules: Optional[List[Dict[str, Any]]] = None
    exit_rules: Optional[List[Dict[str, Any]]] = None


class SavedStrategyResponse(BaseModel):
    id: str
    name: str
    description: Optional[str] = None
    dataset_id: str
    dataset_name: Optional[str] = None
    feature_set_id: str
    feature_set_name: Optional[str] = None
    timeframe: Timeframe
    direction: StrategyDirection
    entry_rules: List[Dict[str, Any]] = Field(default_factory=list)
    exit_rules: List[Dict[str, Any]] = Field(default_factory=list)
    required_features: List[str] = Field(default_factory=list)
    canonical_strategy_hash: str
    schema_version: int
    op_catalog_version: int
    status: Literal["ready"]
    created_at: str
    updated_at: str


class StrategyValidationCheck(BaseModel):
    key: str
    label: str
    status: Literal["passed", "failed"]
    message: Optional[str] = None


class StrategyValidationSummary(BaseModel):
    status: Literal["valid", "invalid"]
    checks: List[StrategyValidationCheck] = Field(default_factory=list)


class StrategyPreviewRequest(BaseModel):
    dataset_id: UUID
    feature_set_id: UUID
    direction: StrategyDirection
    entry_rules: List[Dict[str, Any]] = Field(default_factory=list)
    exit_rules: List[Dict[str, Any]] = Field(default_factory=list)


class StrategyPreviewResponse(BaseModel):
    direction: StrategyDirection
    required_features: List[str] = Field(default_factory=list)
    canonical_strategy_hash: str
    schema_version: int
    op_catalog_version: int
    validation: StrategyValidationSummary


class RunDecisionCreateRequest(BaseModel):
    min_expected_net_return_pct: float = Field(ge=0, allow_inf_nan=False)
    min_signal_strength: float = Field(ge=0, allow_inf_nan=False)
    min_confidence: float = Field(default=0.5, ge=0, le=1, allow_inf_nan=False)
    uncertainty_floor_pct: float = Field(gt=0, allow_inf_nan=False)
    commission_pct: float = Field(ge=0, allow_inf_nan=False)
    spread_pct: float = Field(ge=0, allow_inf_nan=False)
    slippage_pct: float = Field(ge=0, allow_inf_nan=False)


class RunPaperbrokerCreateRequest(BaseModel):
    # Wallet (balance-based sizing): notional = equity_fraction * equity * leverage.
    initial_balance: float = Field(gt=0, allow_inf_nan=False)
    equity_fraction: float = Field(gt=0, le=1, allow_inf_nan=False)
    leverage: float = Field(ge=1, allow_inf_nan=False)


class RunOptimizerRequest(BaseModel):
    enabled: bool = False
    max_runs: Optional[int] = Field(default=None, ge=1)
    seed: Optional[int] = None

    @model_validator(mode="after")
    def _validate_enabled_requires_max_runs(self):
        if bool(self.enabled) and self.max_runs is None:
            raise ValueError("optimizer.max_runs is required (enabled=true)")
        return self


class RunShapRequest(BaseModel):
    enabled: bool = False


class RunEstimateProfileRequest(BaseModel):
    dataset_id: UUID
    feature_set_id: UUID
    label_set_id: UUID
    model_id: UUID
    optimizer: Optional[RunOptimizerRequest] = None
    shap: Optional[RunShapRequest] = None


class RunEstimateProfileResponse(BaseModel):
    complexity_tier: Literal["low", "medium", "high"]
    complexity_score: int = Field(ge=0, le=100)
    estimated_runtime_min_minutes: int = Field(ge=1)
    estimated_runtime_max_minutes: int = Field(ge=1)
    inputs_snapshot: Dict[str, Any] = Field(default_factory=dict)


class RunLaunchValidationCheck(BaseModel):
    key: str
    label: str
    status: Literal["passed", "failed"]
    message: Optional[str] = None


class RunLaunchValidationSummary(BaseModel):
    valid: bool = True
    checks: List[RunLaunchValidationCheck] = Field(default_factory=list)


class RunLaunchPreviewConfig(BaseModel):
    snapshot_config: Dict[str, Any] = Field(default_factory=dict)
    compiled_config: Dict[str, Any] = Field(default_factory=dict)
    config_hash: Optional[str] = None


class RunLaunchPreviewResponse(BaseModel):
    mode: Literal["advanced", "rule_based", "basic", "basic_rule_based"]
    run_type: Literal["model", "rule_based"]
    summary: Dict[str, Any] = Field(default_factory=dict)
    dataset: Dict[str, Any] = Field(default_factory=dict)
    feature_set: Dict[str, Any] = Field(default_factory=dict)
    label_set: Optional[Dict[str, Any]] = None
    model: Optional[Dict[str, Any]] = None
    strategy: Optional[Dict[str, Any]] = None
    execution: Dict[str, Any] = Field(default_factory=dict)
    config: RunLaunchPreviewConfig
    validation: RunLaunchValidationSummary = Field(default_factory=RunLaunchValidationSummary)
    estimate_profile: Optional[RunEstimateProfileResponse] = None


class RunCreateRequest(BaseModel):
    run_name: Optional[str] = Field(default=None, max_length=160)
    notes: Optional[str] = Field(default=None, max_length=5000)
    dataset_id: UUID
    feature_set_id: UUID
    label_set_id: UUID
    model_id: UUID
    decision: RunDecisionCreateRequest
    paperbroker: RunPaperbrokerCreateRequest
    optimizer: Optional[RunOptimizerRequest] = None
    shap: Optional[RunShapRequest] = None
    notify_on_completion: bool = False


class RuleBasedRunCreateRequest(BaseModel):
    run_name: Optional[str] = Field(default=None, max_length=160)
    notes: Optional[str] = Field(default=None, max_length=5000)
    strategy_id: UUID
    decision: RunDecisionCreateRequest
    paperbroker: RunPaperbrokerCreateRequest
    notify_on_completion: bool = False


class BasicRunOptionItem(BaseModel):
    key: str
    label: str
    description: Optional[str] = None


class BasicPredictionTargetOption(BasicRunOptionItem):
    horizon_bars: int = 3
    upper_threshold: float
    lower_threshold: float


class BasicRuleBasedTemplateOption(BasicRunOptionItem):
    direction: Literal["long_only", "short_only", "long_short"]


class BasicCostDefaults(BaseModel):
    min_expected_net_return_pct: float = Field(ge=0, allow_inf_nan=False)
    min_signal_strength: float = Field(ge=0, allow_inf_nan=False)
    uncertainty_floor_pct: float = Field(gt=0, allow_inf_nan=False)
    commission_pct: float = Field(ge=0, allow_inf_nan=False)
    spread_pct: float = Field(ge=0, allow_inf_nan=False)
    slippage_pct: float = Field(ge=0, allow_inf_nan=False)
    # Wallet (balance-based sizing): notional = equity_fraction * equity * leverage.
    initial_balance: float = Field(gt=0, allow_inf_nan=False)
    equity_fraction: float = Field(gt=0, le=1, allow_inf_nan=False)
    leverage: float = Field(ge=1, allow_inf_nan=False)


class BasicRunOptionsResponse(BaseModel):
    timeframe: Timeframe = "5m"
    timeframes: List[Timeframe] = Field(default_factory=list)
    symbols: List[str] = Field(default_factory=list)
    strategy_templates: List[BasicRunOptionItem] = Field(default_factory=list)
    rule_based_templates: List[BasicRuleBasedTemplateOption] = Field(default_factory=list)
    prediction_targets: List[BasicPredictionTargetOption] = Field(default_factory=list)
    model_presets: List[BasicRunOptionItem] = Field(default_factory=list)
    default_costs: BasicCostDefaults
    default_notify_on_completion: bool = True


class BasicRunCreateRequest(BaseModel):
    run_name: Optional[str] = Field(default=None, max_length=160)
    notes: Optional[str] = Field(default=None, max_length=5000)
    symbol: str = Field(min_length=3, max_length=24)
    timeframe: Timeframe = "5m"
    train_start_date: str = Field(min_length=10, max_length=10)
    train_end_date: str = Field(min_length=10, max_length=10)
    backtest_start_date: str = Field(min_length=10, max_length=10)
    backtest_end_date: str = Field(min_length=10, max_length=10)
    strategy_template: Literal[
        "balanced_starter",
        "trend_following",
        "mean_reversion",
        "volatility_breakout",
    ]
    prediction_target: Literal["price_direction", "strong_move"]
    model_preset: Literal["fast", "balanced", "deeper"]
    decision: RunDecisionCreateRequest
    paperbroker: RunPaperbrokerCreateRequest
    notify_on_completion: bool = True


class BasicRuleBasedRunCreateRequest(BaseModel):
    run_name: Optional[str] = Field(default=None, max_length=160)
    notes: Optional[str] = Field(default=None, max_length=5000)
    symbol: str = Field(min_length=3, max_length=24)
    timeframe: Timeframe = "5m"
    train_start_date: str = Field(min_length=10, max_length=10)
    train_end_date: str = Field(min_length=10, max_length=10)
    backtest_start_date: str = Field(min_length=10, max_length=10)
    backtest_end_date: str = Field(min_length=10, max_length=10)
    rule_template: Literal[
        "rb_mean_reversion_long",
        "rb_trend_long_short",
        "rb_vol_breakout_long",
    ]
    decision: RunDecisionCreateRequest
    paperbroker: RunPaperbrokerCreateRequest
    notify_on_completion: bool = True


class RunCompilePreviewRequest(BaseModel):
    feature_mode: Literal["create", "select"]
    feature_plan_ui_spec: Dict[str, Any] = Field(default_factory=dict)


class RunCompilePreviewResponse(BaseModel):
    feature_mode: Literal["create", "select"]
    schema_version: int
    op_catalog_version: int
    canonical_plan_hash: str
    max_lookback_bars: int
    feature_columns: List[str] = Field(default_factory=list)
    cards: List[Dict[str, Any]] = Field(default_factory=list)


class RunSummaryResponse(BaseModel):
    run_id: str
    run_name: str
    notes: Optional[str] = None
    run_type: Literal["model", "rule_based"]
    dataset_id: str
    feature_set_id: str
    label_set_id: Optional[str] = None
    model_id: Optional[str] = None
    strategy_id: Optional[str] = None
    dataset_name: Optional[str] = None
    provider: Optional[str] = None
    market_type: Optional[str] = None
    train_start_date: Optional[str] = None
    train_end_date: Optional[str] = None
    backtest_start_date: Optional[str] = None
    backtest_end_date: Optional[str] = None
    feature_set_name: Optional[str] = None
    label_set_name: Optional[str] = None
    model_name: Optional[str] = None
    validation_strategy: Optional[str] = None
    strategy_name: Optional[str] = None
    notify_on_completion: bool = False
    status: RunState
    current_step: Optional[str] = None
    progress_pct: Optional[int] = None
    display_message: Optional[str] = None
    error_message: Optional[str] = None
    symbol: str
    timeframe: str
    requested_at: str
    started_at: Optional[str] = None
    finished_at: Optional[str] = None
    optimizer_enabled: Optional[bool] = None
    shap_enabled: Optional[bool] = None


class RunCreateResponse(BaseModel):
    run_id: str
    status: RunState


class RunEventStreamSessionResponse(BaseModel):
    run_id: str
    expires_at: str


class RunEventResponse(BaseModel):
    id: int
    event_id: str
    event_sequence: int
    run_id: str
    user_id: str
    status: RunEventStatus
    event_type: str
    step: RunEventStep
    message: str
    progress_pct: Optional[int] = None
    error_code: Optional[str] = None
    error_message: Optional[str] = None
    created_at: str


class RunArtifactResponse(BaseModel):
    artifact_key: str
    artifact_type: str
    size_bytes: Optional[int] = None
    filename: str
    created_at: str
    can_download: bool = True


class RunDetailResponse(BaseModel):
    run: RunSummaryResponse
    timeline: List[RunEventResponse]
    results: Dict[str, Any] = Field(default_factory=dict)
    artifacts: List[RunArtifactResponse]


class RunTradeRowResponse(BaseModel):
    trade_id: str
    entry_ts: str
    exit_ts: str
    side: Literal["long", "short"]
    entry_price: float
    exit_price: float
    gross_bps: float
    fee_bps: float
    net_bps: float
    hold_bars: int
    status: Literal["win", "loss", "flat"]
    # Explainability (available on all plans): why the trade opened/closed + cost breakdown.
    entry_reason_code: Optional[str] = None
    close_reason_code: Optional[str] = None
    spread_bps: Optional[float] = None
    slippage_bps: Optional[float] = None
    est_cost_bps: Optional[float] = None


class RunTradesListResponse(BaseModel):
    rows: List[RunTradeRowResponse] = Field(default_factory=list)
    total: int = 0
    limit: int = 0
    offset: int = 0
    showing_from: int = 0
    showing_to: int = 0

class EquityCurvePointResponse(BaseModel):
    timestamp: str
    equity_pct: float
    benchmark_pct: Optional[float] = None
    drawdown_pct: Optional[float] = None


class RunCampaignActiveTrialContextResponse(BaseModel):
    trial_id: Optional[int] = None
    status: str = "unavailable"
    gate_passed: Optional[bool] = None
    has_model_outputs: bool = False
    has_full_outputs: bool = False
    is_selected_model_trial: bool = False
    message: str = ""


class RunCampaignParetoPointResponse(BaseModel):
    trial_id: Optional[int] = None
    values: List[float] = Field(default_factory=list)
    model_id: Optional[str] = None


class RunCampaignContextResponse(BaseModel):
    is_campaign: bool
    requested_runs: Optional[int] = None
    attempted_runs: Optional[int] = None
    successful_runs: Optional[int] = None
    failed_runs: Optional[int] = None
    gate_passed_count: Optional[int] = None
    gate_failed_count: Optional[int] = None
    selected_model: Optional[Dict[str, Any]] = None
    aggregate_metrics: Dict[str, Any] = Field(default_factory=dict)
    selected_trial_id: Optional[int] = None
    active_trial: Optional[RunCampaignActiveTrialContextResponse] = None
    pareto: List[RunCampaignParetoPointResponse] = Field(default_factory=list)


class RunAnalyticsResponse(BaseModel):
    run_id: str
    metrics: Dict[str, Any] = Field(default_factory=dict)
    backtest_summary: Dict[str, Any] = Field(default_factory=dict)
    equity_curve: List[EquityCurvePointResponse] = Field(default_factory=list)
    campaign: Optional[RunCampaignContextResponse] = None


class RunPriceSeriesPointResponse(BaseModel):
    timestamp_ms: int
    close: float


class RunPriceSeriesTradeResponse(BaseModel):
    trade_id: str
    entry_ts_ms: int
    exit_ts_ms: int
    side: str
    entry_price: float
    exit_price: float
    net_bps: float
    status: str


class RunPriceSeriesResponse(BaseModel):
    run_id: str
    points: List[RunPriceSeriesPointResponse] = Field(default_factory=list)
    trades: List[RunPriceSeriesTradeResponse] = Field(default_factory=list)


class RunModelInsightsFeatureRow(BaseModel):
    feature: str
    mean_abs_shap: Optional[float] = None
    max_abs_shap: Optional[float] = None
    signed_mean_shap: Optional[float] = None
    direction_corr: Optional[float] = None


class RunModelInsightsReconstructionStats(BaseModel):
    rows: int = 0
    mae: Optional[float] = None
    p95_abs: Optional[float] = None
    max_abs: Optional[float] = None


class RunModelInsightsShapBlock(BaseModel):
    enabled: bool = False
    available: bool = False
    message: str = ""
    ret_top_features: List[RunModelInsightsFeatureRow] = Field(default_factory=list)
    unc_top_features: List[RunModelInsightsFeatureRow] = Field(default_factory=list)
    reconstruction_ret: RunModelInsightsReconstructionStats = Field(default_factory=RunModelInsightsReconstructionStats)
    reconstruction_unc: RunModelInsightsReconstructionStats = Field(default_factory=RunModelInsightsReconstructionStats)
    distribution: Dict[str, Any] = Field(default_factory=dict)


class RunModelInsightsValidationBlock(BaseModel):
    strategy: str = "unknown"
    fold_count: int = 0
    fold_metrics: List[Dict[str, Any]] = Field(default_factory=list)
    coverage: Dict[str, Any] = Field(default_factory=dict)


# ============================================================================
# LIVE (forward paper-trading) models
# ============================================================================

LiveSessionStatus = Literal[
    "starting", "live_running", "live_paused", "stopping", "stopped", "error"
]


class LiveSessionCreateRequest(BaseModel):
    # A live session is derived from a completed run (trained model + config together).
    source_run_id: UUID
    session_name: Optional[str] = None


class LiveSessionCreateResponse(BaseModel):
    session_id: str
    status: LiveSessionStatus


class LiveSessionSummaryResponse(BaseModel):
    session_id: str
    session_name: str
    source_run_id: Optional[str] = None
    model_id: Optional[str] = None
    symbol: str
    timeframe: str
    status: LiveSessionStatus
    last_heartbeat_at: Optional[str] = None
    started_at: Optional[str] = None
    stopped_at: Optional[str] = None
    created_at: Optional[str] = None
    updated_at: Optional[str] = None
    # Automatic shutdown budget (seconds) based on the subscription, and the stop reason.
    max_duration_seconds: Optional[int] = None
    stop_reason: Optional[str] = None


class LiveSessionEventResponse(BaseModel):
    event_id: str
    event_sequence: int
    status: LiveSessionStatus
    type: str
    message: str = ""
    payload: Dict[str, Any] = Field(default_factory=dict)
    error_code: Optional[str] = None
    error_message: Optional[str] = None
    created_at: Optional[str] = None


class LiveSessionTradeRowResponse(BaseModel):
    trade_id: str
    entry_ts: Optional[str] = None
    exit_ts: Optional[str] = None
    side: str
    entry_price: float = 0.0
    exit_price: Optional[float] = None
    gross_bps: Optional[float] = None
    fee_bps: Optional[float] = None
    net_bps: Optional[float] = None
    hold_bars: int = 0
    status: str
    close_reason_code: Optional[str] = None


class LiveSessionResultResponse(BaseModel):
    """FULL performance summary computed when a live session ends (backtest counterpart).

    Backtest-specific model explainability (SHAP/feature_importance) is NOT included.
    """
    duration_seconds: int = 0
    stop_reason: Optional[str] = None
    trade_count: int = 0
    win_rate_pct: Optional[float] = None
    avg_net_bps: Optional[float] = None
    cumulative_net_bps: Optional[float] = None
    net_pnl_quote: Optional[float] = None
    gross_pnl_quote: Optional[float] = None
    sharpe: Optional[float] = None
    sortino: Optional[float] = None
    calmar: Optional[float] = None
    profit_factor: Optional[float] = None
    max_drawdown_bps: Optional[float] = None
    max_drawdown_quote: Optional[float] = None
    final_equity: Optional[float] = None
    total_return_pct: Optional[float] = None
    artifact_root_path: Optional[str] = None
    results_dir: Optional[str] = None
    paperbroker_dir: Optional[str] = None
    live_summary_path: Optional[str] = None
    equity_curve_path: Optional[str] = None
    summary: Dict[str, Any] = Field(default_factory=dict)
    equity_curve: Dict[str, Any] = Field(default_factory=dict)
    created_at: Optional[str] = None


class LiveSessionDetailResponse(BaseModel):
    session: LiveSessionSummaryResponse
    timeline: List[LiveSessionEventResponse] = Field(default_factory=list)
    recent_trades: List[LiveSessionTradeRowResponse] = Field(default_factory=list)
    result: Optional[LiveSessionResultResponse] = None


class LiveSessionListResponse(BaseModel):
    sessions: List[LiveSessionSummaryResponse] = Field(default_factory=list)


class LiveSessionStreamSessionResponse(BaseModel):
    session_id: str
    expires_at: str


class RunModelInsightsQualityFlags(BaseModel):
    selection_passed: Optional[bool] = None
    gate_passed: Optional[bool] = None
    gate_fail_reasons: List[str] = Field(default_factory=list)


class RunModelInsightsKpis(BaseModel):
    fold_count: int = 0
    oof_coverage_pct: Optional[float] = None
    rows_used: Optional[int] = None
    shap_ret_rows: Optional[int] = None
    shap_unc_rows: Optional[int] = None
    shap_reconstruction_mae_ret: Optional[float] = None
    ic_mean: Optional[float] = None
    ic_std: Optional[float] = None
    icir: Optional[float] = None


class RunModelInsightsResponse(BaseModel):
    run_id: str
    shap: RunModelInsightsShapBlock
    validation: RunModelInsightsValidationBlock
    quality_flags: RunModelInsightsQualityFlags
    kpis: RunModelInsightsKpis
    context: Dict[str, Any] = Field(default_factory=dict)


class CampaignTrialRowResponse(BaseModel):
    run_index: int
    trial_id: Optional[int] = None
    status: str
    gate_passed: Optional[bool] = None
    gate_fail_reasons: List[str] = Field(default_factory=list)
    rank: Optional[int] = None
    rank_score: Optional[float] = None
    model_id: Optional[str] = None
    baseline_mean_net_bps_all: Optional[float] = None
    baseline_worst_fold_mean_net_bps_all: Optional[float] = None
    baseline_top1_mean_net_bps_all: Optional[float] = None
    baseline_p1_5_mean_net_bps_all: Optional[float] = None
    baseline_trade_count: Optional[int] = None
    baseline_trade_rate: Optional[float] = None
    baseline_hit_rate: Optional[float] = None
    baseline_mean_net_bps_trade: Optional[float] = None
    active_feature_count: Optional[int] = None
    active_feature_count_by_tf: Dict[str, Any] = Field(default_factory=dict)
    included_subgroups: List[str] = Field(default_factory=list)
    excluded_subgroups: List[str] = Field(default_factory=list)
    started_utc: Optional[str] = None
    finished_utc: Optional[str] = None
    duration_sec: Optional[float] = None
    error: Optional[str] = None
    failure_reason: Optional[str] = None


class CampaignTrialsResponse(BaseModel):
    run_id: str
    is_campaign: bool
    total: int
    limit: int
    offset: int
    status_filter: str
    gate_filter: str
    sort: str
    rows: List[CampaignTrialRowResponse] = Field(default_factory=list)


class NotificationResponse(BaseModel):
    id: int
    run_id: Optional[str] = None
    type: str
    title: str
    message: str
    read_at: Optional[str] = None
    created_at: str


class SearchResultResponse(BaseModel):
    type: Literal["run", "dataset", "feature_set", "model", "strategy"]
    id: str
    label: str
    description: str
    href: str


class OverviewStatsResponse(BaseModel):
    active_runs: int = 0
    total_runs: int = 0
    queued_runs: int = 0
    completed_runs: int = 0
    failed_runs: int = 0
    success_rate_pct: float = 0.0
    datasets_ready: int = 0
    labels_ready: int = 0
    models_ready: int = 0
    strategies_ready: int = 0


class OverviewResponse(BaseModel):
    stats: OverviewStatsResponse
    current_run: Optional[RunSummaryResponse] = None
    recent_runs: List[RunSummaryResponse] = Field(default_factory=list)
    notifications: List[NotificationResponse] = Field(default_factory=list)
    equity_curve: List[EquityCurvePointResponse] = Field(default_factory=list)


class EntitlementMeResponse(BaseModel):
    user_id: str
    plan_key: str
    plan_name: str
    limits: Dict[str, Any] = Field(default_factory=dict)
    capabilities: Dict[str, Any] = Field(default_factory=dict)
    monthly_usage: Dict[str, int] = Field(default_factory=dict)
    remaining: Dict[str, int] = Field(default_factory=dict)
    current_period_utc: str


class PublicPlanResponse(BaseModel):
    plan_key: str
    display_name: str
    description: str
    sort_order: int
    highlights: List[str] = Field(default_factory=list)


class AdminPlanAssignRequest(BaseModel):
    target_user_id: UUID
    plan_key: str = Field(min_length=1, max_length=32)
    note: Optional[str] = Field(default=None, max_length=1000)


class AdminPlanAssignResponse(BaseModel):
    user_id: str
    plan_key: str
    source: str
    updated_at: str


class AdminMeResponse(BaseModel):
    user_id: str
    clerk_user_id: str
    email: Optional[str] = None
    display_name: Optional[str] = None
    is_active: bool = True


class AdminAuditLogResponse(BaseModel):
    id: int
    occurred_at: str
    actor_user_id: Optional[str] = None
    endpoint: str
    http_method: str
    action: str
    outcome: str
    target_user_id: Optional[str] = None
    details: Dict[str, Any] = Field(default_factory=dict)


class AdminAuditLogListResponse(BaseModel):
    rows: List[AdminAuditLogResponse] = Field(default_factory=list)
    total: int = 0
    limit: int = 0
    offset: int = 0
