from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Dict, Iterable, List, Optional, Sequence, Set

import asyncpg
from fastapi import HTTPException, status

from services.shared_contracts.feature_engine import (
    collect_required_source_groups_from_compiled_cards,
    feature_source_group_for_field,
)

from ..utils.json_utils import parse_json_dict_lenient


PLAN_SEQUENCE = ("free", "starter", "pro", "enterprise")
PLAN_SEQUENCE_INDEX = {key: idx for idx, key in enumerate(PLAN_SEQUENCE)}
ACTIVE_PARALLEL_STATUSES = ("created", "queued", "running", "uploading_results")

# Safe plan-based defaults for live subscription limits. Used when the key is missing
# from the plan's limits_json (not fail-open; a reasonable ceiling).
DEFAULT_LIVE_DURATION_SECONDS_BY_PLAN = {
    "free": 6 * 3600,        # 6 hours
    "starter": 24 * 3600,    # 24 hours
    "pro": 72 * 3600,        # 72 hours
    "enterprise": 30 * 24 * 3600,  # 30 days
}
DEFAULT_MAX_ACTIVE_LIVE_SESSIONS_BY_PLAN = {
    "free": 1,
    "starter": 2,
    "pro": 5,
    "enterprise": 50,
}
FALLBACK_LIVE_DURATION_SECONDS = 6 * 3600
FALLBACK_MAX_ACTIVE_LIVE_SESSIONS = 1
SUMMARY_EXPORT_ARTIFACT_KEYS = {
    "model_summary",
    "backtest_summary",
    "prediction_summary",
    "decision_summary",
    "broker_summary",
    "equity_curve",
    "optimizer_summary",
    "optimizer_pareto",
    "optimizer_best_models",
}
MODEL_PRESET_KEYS = {"fast", "balanced", "deeper"}
OPERATION_NODE_TYPES = {"window_op", "transform_op", "binary_op", "compare_op", "logic_op", "if_else"}

OPSET_PROFILE_BASIC = {
    "allowed_node_types": {"source", "const", "window_op", "transform_op", "binary_op", "compare_op", "output"},
    "allowed_transform_ops": {"abs", "lag", "diff", "pct_change"},
}

DEFAULT_MONTHLY_COUNTERS = {
    "runs_reserved": 0,
    "runs_consumed": 0,
    "runs_released": 0,
    "optimizer_trials_reserved": 0,
    "optimizer_trials_consumed": 0,
    "optimizer_trials_released": 0,
}


@dataclass(frozen=True)
class EntitlementContext:
    user_id: str
    plan_key: str
    plan_name: str
    limits: Dict[str, Any]
    capabilities: Dict[str, Any]
    monthly_usage: Dict[str, int]
    current_period_utc: str


def current_utc_period() -> str:
    now = datetime.now(timezone.utc)
    return f"{now.year:04d}-{now.month:02d}"


def plan_rank(plan_key: str) -> int:
    return PLAN_SEQUENCE_INDEX.get(str(plan_key or "").strip().lower(), -1)


def parse_plan_key_or_default(plan_key: str, default: str = "free") -> str:
    normalized = str(plan_key or "").strip().lower()
    if normalized in PLAN_SEQUENCE_INDEX:
        return normalized
    return str(default)


def next_upgrade_plan(plan_key: str) -> Optional[str]:
    rank = plan_rank(plan_key)
    if rank < 0 or rank >= len(PLAN_SEQUENCE) - 1:
        return None
    return PLAN_SEQUENCE[rank + 1]


def _humanize_limit_key(limit_key: str) -> str:
    return str(limit_key or "").strip().replace("_", " ")


def _as_int_limit(value: Any, *, limit_key: str, ctx: EntitlementContext) -> int:
    try:
        parsed = int(value)
    except Exception as exc:
        raise _entitlement_http_error(
            code="CAPABILITY_FORBIDDEN",
            plan_key=ctx.plan_key,
            limit_key=limit_key,
            upgrade_hint=f"Plan config invalid for '{_humanize_limit_key(limit_key)}'.",
            status_code=status.HTTP_403_FORBIDDEN,
        ) from exc
    return parsed


def get_required_limit_int(ctx: EntitlementContext, limit_key: str) -> int:
    if limit_key not in ctx.limits:
        raise _entitlement_http_error(
            code="CAPABILITY_FORBIDDEN",
            plan_key=ctx.plan_key,
            limit_key=limit_key,
            upgrade_hint=f"Plan config missing '{_humanize_limit_key(limit_key)}'.",
            status_code=status.HTTP_403_FORBIDDEN,
        )
    return _as_int_limit(ctx.limits.get(limit_key), limit_key=limit_key, ctx=ctx)


def get_limit_string(
    ctx: EntitlementContext,
    limit_key: str,
    *,
    default: str = "",
    fail_closed: bool = True,
) -> str:
    value = ctx.limits.get(limit_key)
    if value is None:
        if fail_closed:
            raise _entitlement_http_error(
                code="CAPABILITY_FORBIDDEN",
                plan_key=ctx.plan_key,
                limit_key=limit_key,
                upgrade_hint=f"Plan config missing '{_humanize_limit_key(limit_key)}'.",
                status_code=status.HTTP_403_FORBIDDEN,
            )
        return default
    return str(value).strip()


def get_limit_list(
    ctx: EntitlementContext,
    limit_key: str,
    *,
    fail_closed: bool = True,
) -> List[str]:
    raw = ctx.limits.get(limit_key)
    if raw is None:
        if fail_closed:
            raise _entitlement_http_error(
                code="CAPABILITY_FORBIDDEN",
                plan_key=ctx.plan_key,
                limit_key=limit_key,
                upgrade_hint=f"Plan config missing '{_humanize_limit_key(limit_key)}'.",
                status_code=status.HTTP_403_FORBIDDEN,
            )
        return []
    if isinstance(raw, list):
        return [str(item).strip() for item in raw if str(item).strip()]
    if fail_closed:
        raise _entitlement_http_error(
            code="CAPABILITY_FORBIDDEN",
            plan_key=ctx.plan_key,
            limit_key=limit_key,
            upgrade_hint=f"Plan config invalid for '{_humanize_limit_key(limit_key)}'.",
            status_code=status.HTTP_403_FORBIDDEN,
        )
    return []


def live_session_duration_limit_seconds(ctx: EntitlementContext) -> int:
    """Maximum duration (seconds) of an active live session. Taken from the plan's
    limits_json, otherwise the plan default. Values <= 0 fall back to the default (no unlimited live)."""
    raw = ctx.limits.get("max_live_session_duration_seconds")
    try:
        value = int(raw)
        if value > 0:
            return value
    except (TypeError, ValueError):
        pass
    return DEFAULT_LIVE_DURATION_SECONDS_BY_PLAN.get(ctx.plan_key, FALLBACK_LIVE_DURATION_SECONDS)


def max_active_live_sessions_limit(ctx: EntitlementContext) -> int:
    """Ceiling for concurrent active live sessions. From the plan's limits_json, otherwise the plan default."""
    raw = ctx.limits.get("max_active_live_sessions")
    try:
        value = int(raw)
        if value >= 0:
            return value
    except (TypeError, ValueError):
        pass
    return DEFAULT_MAX_ACTIVE_LIVE_SESSIONS_BY_PLAN.get(ctx.plan_key, FALLBACK_MAX_ACTIVE_LIVE_SESSIONS)


def capability_enabled(ctx: EntitlementContext, key: str, *, default: bool = False) -> bool:
    raw = ctx.capabilities.get(key)
    if isinstance(raw, bool):
        return raw
    if raw is None:
        return bool(default)
    text = str(raw).strip().lower()
    if text in {"true", "1", "yes", "on"}:
        return True
    if text in {"false", "0", "no", "off"}:
        return False
    return bool(default)


def _effective_usage(monthly_usage: Dict[str, int], *, metric: str) -> int:
    if metric == "runs":
        reserved = int(monthly_usage.get("runs_reserved", 0))
        released = int(monthly_usage.get("runs_released", 0))
        return max(0, reserved - released)
    if metric == "optimizer_trials":
        reserved = int(monthly_usage.get("optimizer_trials_reserved", 0))
        released = int(monthly_usage.get("optimizer_trials_released", 0))
        return max(0, reserved - released)
    return 0


def monthly_remaining(ctx: EntitlementContext, *, limit_key: str, metric: str) -> int:
    limit = get_required_limit_int(ctx, limit_key)
    used = _effective_usage(ctx.monthly_usage, metric=metric)
    return max(0, limit - used)


def _entitlement_http_error(
    *,
    code: str,
    plan_key: str,
    limit_key: Optional[str] = None,
    current: Optional[Any] = None,
    limit: Optional[Any] = None,
    required_plan: Optional[str] = None,
    upgrade_hint: Optional[str] = None,
    status_code: int = status.HTTP_403_FORBIDDEN,
) -> HTTPException:
    detail: Dict[str, Any] = {
        "code": str(code),
        "plan_key": str(plan_key or "").strip().lower(),
    }
    if limit_key is not None:
        detail["limit_key"] = str(limit_key)
    if current is not None:
        detail["current"] = current
    if limit is not None:
        detail["limit"] = limit
    if required_plan is not None:
        detail["required_plan"] = str(required_plan)
    if upgrade_hint:
        detail["upgrade_hint"] = str(upgrade_hint)
    return HTTPException(status_code=status_code, detail=detail)


def _raise_limit_exceeded(
    *,
    ctx: EntitlementContext,
    limit_key: str,
    current: Any,
    limit: Any,
    required_plan: Optional[str] = None,
    status_code: int = status.HTTP_403_FORBIDDEN,
) -> None:
    next_plan = required_plan or next_upgrade_plan(ctx.plan_key)
    if next_plan:
        upgrade_hint = (
            f"{ctx.plan_name} plan allows up to {limit} {_humanize_limit_key(limit_key)}. "
            f"Upgrade to {next_plan.title()} to continue."
        )
    else:
        upgrade_hint = (
            f"{ctx.plan_name} plan limit reached for {_humanize_limit_key(limit_key)}."
        )
    raise _entitlement_http_error(
        code="PLAN_LIMIT_EXCEEDED",
        plan_key=ctx.plan_key,
        limit_key=limit_key,
        current=current,
        limit=limit,
        required_plan=next_plan,
        upgrade_hint=upgrade_hint,
        status_code=status_code,
    )


async def resolve_entitlement_context(
    conn: asyncpg.Connection,
    *,
    user_id: str,
    lock_user: bool = False,
) -> EntitlementContext:
    if lock_user:
        await conn.execute("SELECT pg_advisory_xact_lock(hashtext($1))", str(user_id))

    row = await conn.fetchrow(
        """
        SELECT
            p.plan_key,
            p.display_name,
            p.limits_json,
            p.capabilities_json
        FROM user_plan_assignments up
        JOIN subscription_plans p ON p.plan_key = up.plan_key
        WHERE up.user_id = $1::uuid
        """,
        user_id,
    )
    if row is None:
        raise _entitlement_http_error(
            code="CAPABILITY_FORBIDDEN",
            plan_key="unknown",
            upgrade_hint="No plan assignment found for this user.",
            status_code=status.HTTP_403_FORBIDDEN,
        )

    plan_key = parse_plan_key_or_default(str(row["plan_key"]), default="free")
    plan_name = str(row["display_name"] or plan_key.title()).strip() or plan_key.title()
    limits = parse_json_dict_lenient(row["limits_json"])
    capabilities = parse_json_dict_lenient(row["capabilities_json"])
    if not limits:
        raise _entitlement_http_error(
            code="CAPABILITY_FORBIDDEN",
            plan_key=plan_key,
            upgrade_hint="Plan limits could not be resolved.",
            status_code=status.HTTP_403_FORBIDDEN,
        )

    period_utc = current_utc_period()
    usage_row = await conn.fetchrow(
        """
        SELECT
            runs_reserved,
            runs_consumed,
            runs_released,
            optimizer_trials_reserved,
            optimizer_trials_consumed,
            optimizer_trials_released
        FROM monthly_usage_counters
        WHERE user_id = $1::uuid
          AND period_utc = $2
        """,
        user_id,
        period_utc,
    )
    monthly_usage = dict(DEFAULT_MONTHLY_COUNTERS)
    if usage_row is not None:
        for key in DEFAULT_MONTHLY_COUNTERS:
            monthly_usage[key] = int(usage_row[key] or 0)

    return EntitlementContext(
        user_id=str(user_id),
        plan_key=plan_key,
        plan_name=plan_name,
        limits=limits,
        capabilities=capabilities,
        monthly_usage=monthly_usage,
        current_period_utc=period_utc,
    )


async def ensure_entity_create_allowed(
    conn: asyncpg.Connection,
    *,
    ctx: EntitlementContext,
    table_name: str,
    limit_key: str,
) -> None:
    current_count = int(
        await conn.fetchval(
            f"SELECT COUNT(*) FROM {table_name} WHERE user_id = $1::uuid AND status = 'ready'",
            ctx.user_id,
        )
        or 0
    )
    limit = get_required_limit_int(ctx, limit_key)
    if limit < 0:
        raise _entitlement_http_error(
            code="CAPABILITY_FORBIDDEN",
            plan_key=ctx.plan_key,
            limit_key=limit_key,
            upgrade_hint="Negative limits are not allowed.",
        )
    if current_count >= limit:
        _raise_limit_exceeded(
            ctx=ctx,
            limit_key=limit_key,
            current=current_count,
            limit=limit,
            status_code=status.HTTP_409_CONFLICT,
        )


def _days_between_inclusive(start_dt: datetime, end_dt: datetime) -> int:
    if end_dt < start_dt:
        return 0
    return int((end_dt - start_dt).days + 1)


def ensure_dataset_window_limits(
    ctx: EntitlementContext,
    *,
    train_start: datetime,
    train_end: datetime,
    backtest_start: datetime,
    backtest_end: datetime,
) -> None:
    train_days = _days_between_inclusive(train_start, train_end)
    backtest_days = _days_between_inclusive(backtest_start, backtest_end)

    max_train_days = get_required_limit_int(ctx, "max_train_days")
    max_backtest_days = get_required_limit_int(ctx, "max_backtest_days")
    if train_days > max_train_days:
        _raise_limit_exceeded(
            ctx=ctx,
            limit_key="max_train_days",
            current=train_days,
            limit=max_train_days,
        )
    if backtest_days > max_backtest_days:
        _raise_limit_exceeded(
            ctx=ctx,
            limit_key="max_backtest_days",
            current=backtest_days,
            limit=max_backtest_days,
        )


async def ensure_parallel_run_capacity(conn: asyncpg.Connection, *, ctx: EntitlementContext) -> None:
    max_parallel_runs = get_required_limit_int(ctx, "max_parallel_runs")
    active_count = int(
        await conn.fetchval(
            """
            SELECT COUNT(*)
            FROM runs
            WHERE user_id = $1::uuid
              AND status = ANY($2::text[])
            """,
            ctx.user_id,
            list(ACTIVE_PARALLEL_STATUSES),
        )
        or 0
    )
    if active_count >= max_parallel_runs:
        raise _entitlement_http_error(
            code="PARALLEL_RUN_LIMIT_EXCEEDED",
            plan_key=ctx.plan_key,
            limit_key="max_parallel_runs",
            current=active_count,
            limit=max_parallel_runs,
            required_plan=next_upgrade_plan(ctx.plan_key),
            upgrade_hint=(
                f"{ctx.plan_name} plan allows up to {max_parallel_runs} parallel runs. "
                f"Stop an active run or upgrade your plan."
            ),
            status_code=status.HTTP_409_CONFLICT,
        )


def ensure_monthly_run_allowance(ctx: EntitlementContext, *, reserve_amount: int = 1) -> None:
    monthly_limit = get_required_limit_int(ctx, "monthly_run_limit")
    current_effective = _effective_usage(ctx.monthly_usage, metric="runs")
    projected = current_effective + int(reserve_amount)
    if projected > monthly_limit:
        raise _entitlement_http_error(
            code="MONTHLY_LIMIT_EXCEEDED",
            plan_key=ctx.plan_key,
            limit_key="monthly_run_limit",
            current=current_effective,
            limit=monthly_limit,
            required_plan=next_upgrade_plan(ctx.plan_key),
            upgrade_hint=(
                f"{ctx.plan_name} monthly run allowance is {monthly_limit}. "
                f"Upgrade to increase your monthly runs."
            ),
            status_code=status.HTTP_409_CONFLICT,
        )


def ensure_optimizer_request_allowed(
    ctx: EntitlementContext,
    *,
    optimizer_enabled: bool,
    requested_max_runs: Optional[int],
) -> None:
    if not optimizer_enabled:
        return
    if not capability_enabled(ctx, "allow_optimizer", default=False):
        raise _entitlement_http_error(
            code="CAPABILITY_FORBIDDEN",
            plan_key=ctx.plan_key,
            limit_key="optimizer",
            required_plan=next_upgrade_plan(ctx.plan_key),
            upgrade_hint="Optimizer is not available on your current plan.",
            status_code=status.HTTP_403_FORBIDDEN,
        )
    campaign_limit = get_required_limit_int(ctx, "optimizer_max_runs_per_campaign")
    requested = int(requested_max_runs or 0)
    if requested <= 0:
        raise _entitlement_http_error(
            code="PLAN_LIMIT_EXCEEDED",
            plan_key=ctx.plan_key,
            limit_key="optimizer_max_runs_per_campaign",
            current=requested,
            limit=campaign_limit,
            required_plan=next_upgrade_plan(ctx.plan_key),
            upgrade_hint="Optimizer max runs must be positive.",
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        )
    if requested > campaign_limit:
        _raise_limit_exceeded(
            ctx=ctx,
            limit_key="optimizer_max_runs_per_campaign",
            current=requested,
            limit=campaign_limit,
            status_code=status.HTTP_409_CONFLICT,
        )

    monthly_trials_limit = get_required_limit_int(ctx, "monthly_optimizer_trials")
    current_effective = _effective_usage(ctx.monthly_usage, metric="optimizer_trials")
    projected = current_effective + requested
    if projected > monthly_trials_limit:
        raise _entitlement_http_error(
            code="MONTHLY_LIMIT_EXCEEDED",
            plan_key=ctx.plan_key,
            limit_key="monthly_optimizer_trials",
            current=current_effective,
            limit=monthly_trials_limit,
            required_plan=next_upgrade_plan(ctx.plan_key),
            upgrade_hint=(
                f"{ctx.plan_name} monthly optimizer allowance is {monthly_trials_limit}. "
                f"Reduce max runs or upgrade your plan."
            ),
            status_code=status.HTTP_409_CONFLICT,
        )


def ensure_shap_request_allowed(
    ctx: EntitlementContext,
    *,
    shap_enabled: bool,
) -> None:
    if not shap_enabled:
        return
    if capability_enabled(ctx, "allow_shap", default=False):
        return
    raise _entitlement_http_error(
        code="CAPABILITY_FORBIDDEN",
        plan_key=ctx.plan_key,
        limit_key="allow_shap",
        required_plan="pro",
        upgrade_hint="SHAP is available only on Pro and Enterprise plans.",
        status_code=status.HTTP_403_FORBIDDEN,
    )


def ensure_feature_plan_allowed(
    ctx: EntitlementContext,
    *,
    compiled_cards: Sequence[Dict[str, Any]],
) -> None:
    max_features_per_set = get_required_limit_int(ctx, "max_features_per_set")
    if len(list(compiled_cards or [])) > max_features_per_set:
        _raise_limit_exceeded(
            ctx=ctx,
            limit_key="max_features_per_set",
            current=len(list(compiled_cards or [])),
            limit=max_features_per_set,
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        )

    max_nodes_per_feature = get_required_limit_int(ctx, "max_nodes_per_feature")
    max_operation_nodes_per_feature = get_required_limit_int(ctx, "max_operation_nodes_per_feature")
    max_sources_per_feature = get_required_limit_int(ctx, "max_sources_per_feature")
    allowed_source_groups = set(get_limit_list(ctx, "allowed_source_groups"))
    allowed_builtins = set(get_limit_list(ctx, "allowed_builtins"))
    profile = get_limit_string(ctx, "allowed_opset_profile", default="all").lower()

    compiled_cards_list = list(compiled_cards or [])
    required_groups = set(collect_required_source_groups_from_compiled_cards(compiled_cards_list))
    disallowed_groups = sorted(required_groups - allowed_source_groups) if allowed_source_groups else []
    if disallowed_groups:
        raise _entitlement_http_error(
            code="SOURCE_GROUP_FORBIDDEN",
            plan_key=ctx.plan_key,
            limit_key="allowed_source_groups",
            current=sorted(required_groups),
            limit=sorted(allowed_source_groups),
            required_plan=next_upgrade_plan(ctx.plan_key),
            upgrade_hint=(
                f"Your plan does not allow source groups: {', '.join(disallowed_groups)}."
            ),
            status_code=status.HTTP_403_FORBIDDEN,
        )

    for card in compiled_cards_list:
        card_kind = str(card.get("kind") or "").strip().lower()
        card_name = str(card.get("feature_name") or "")
        if card_kind == "builtin":
            builtin_key = str(card.get("builtin_key") or "").strip().lower()
            if allowed_builtins and builtin_key not in allowed_builtins:
                raise _entitlement_http_error(
                    code="CAPABILITY_FORBIDDEN",
                    plan_key=ctx.plan_key,
                    limit_key="allowed_builtins",
                    current=builtin_key,
                    limit=sorted(allowed_builtins),
                    required_plan=next_upgrade_plan(ctx.plan_key),
                    upgrade_hint=f"Built-in '{builtin_key}' is not available on your current plan.",
                    status_code=status.HTTP_403_FORBIDDEN,
                )
            continue

        node_count = int(card.get("node_count") or 0)
        source_count = int(card.get("source_count") or 0)
        if node_count > max_nodes_per_feature:
            _raise_limit_exceeded(
                ctx=ctx,
                limit_key="max_nodes_per_feature",
                current=node_count,
                limit=max_nodes_per_feature,
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            )
        if source_count > max_sources_per_feature:
            _raise_limit_exceeded(
                ctx=ctx,
                limit_key="max_sources_per_feature",
                current=source_count,
                limit=max_sources_per_feature,
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            )

        nodes = list(card.get("nodes") or [])
        operation_count = sum(1 for node in nodes if str(node.get("type") or "").strip().lower() in OPERATION_NODE_TYPES)
        if operation_count > max_operation_nodes_per_feature:
            _raise_limit_exceeded(
                ctx=ctx,
                limit_key="max_operation_nodes_per_feature",
                current=operation_count,
                limit=max_operation_nodes_per_feature,
                status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            )

        _ensure_opset_profile_allowed(
            ctx=ctx,
            profile=profile,
            nodes=nodes,
            feature_name=card_name,
        )

        if allowed_source_groups:
            source_groups_in_feature = set()
            for node in nodes:
                if str(node.get("type") or "").strip().lower() != "source":
                    continue
                source_name = str(node.get("source") or "")
                source_groups_in_feature.add(feature_source_group_for_field(source_name))
            disallowed_feature_groups = sorted(source_groups_in_feature - allowed_source_groups)
            if disallowed_feature_groups:
                raise _entitlement_http_error(
                    code="SOURCE_GROUP_FORBIDDEN",
                    plan_key=ctx.plan_key,
                    limit_key="allowed_source_groups",
                    current=sorted(source_groups_in_feature),
                    limit=sorted(allowed_source_groups),
                    required_plan=next_upgrade_plan(ctx.plan_key),
                    upgrade_hint=(
                        f"Feature '{card_name}' uses disallowed source groups: "
                        f"{', '.join(disallowed_feature_groups)}."
                    ),
                    status_code=status.HTTP_403_FORBIDDEN,
                )


def _ensure_opset_profile_allowed(
    *,
    ctx: EntitlementContext,
    profile: str,
    nodes: Sequence[Dict[str, Any]],
    feature_name: str,
) -> None:
    profile_norm = str(profile or "").strip().lower()
    if profile_norm in {"all", "standard", "full"}:
        return
    if profile_norm != "basic":
        raise _entitlement_http_error(
            code="OPSET_FORBIDDEN",
            plan_key=ctx.plan_key,
            limit_key="allowed_opset_profile",
            current=profile_norm,
            limit="basic|all",
            required_plan=next_upgrade_plan(ctx.plan_key),
            upgrade_hint="Unsupported opset profile configured for your plan.",
            status_code=status.HTTP_403_FORBIDDEN,
        )

    allowed_node_types = set(OPSET_PROFILE_BASIC["allowed_node_types"])
    allowed_transform_ops = set(OPSET_PROFILE_BASIC["allowed_transform_ops"])
    for node in list(nodes or []):
        node_type = str(node.get("type") or "").strip().lower()
        if node_type not in allowed_node_types:
            raise _entitlement_http_error(
                code="OPSET_FORBIDDEN",
                plan_key=ctx.plan_key,
                limit_key="allowed_opset_profile",
                current=node_type,
                limit="basic",
                required_plan=next_upgrade_plan(ctx.plan_key),
                upgrade_hint=f"Feature '{feature_name}' uses unsupported node type '{node_type}' for Free plan.",
                status_code=status.HTTP_403_FORBIDDEN,
            )
        if node_type == "transform_op":
            op_name = str(node.get("op") or "").strip().lower()
            if op_name not in allowed_transform_ops:
                raise _entitlement_http_error(
                    code="OPSET_FORBIDDEN",
                    plan_key=ctx.plan_key,
                    limit_key="allowed_opset_profile",
                    current=op_name,
                    limit=sorted(allowed_transform_ops),
                    required_plan=next_upgrade_plan(ctx.plan_key),
                    upgrade_hint=f"Transform op '{op_name}' is not available on Free plan.",
                    status_code=status.HTTP_403_FORBIDDEN,
                )


def ensure_model_type_allowed(ctx: EntitlementContext, *, model_type: str) -> None:
    allowed_model_types = {item.lower() for item in get_limit_list(ctx, "allowed_model_types")}
    current_type = str(model_type or "").strip().lower()
    if allowed_model_types and current_type not in {item.lower() for item in allowed_model_types}:
        raise _entitlement_http_error(
            code="MODEL_TYPE_FORBIDDEN",
            plan_key=ctx.plan_key,
            limit_key="allowed_model_types",
            current=model_type,
            limit=sorted(allowed_model_types),
            required_plan=next_upgrade_plan(ctx.plan_key),
            upgrade_hint=f"Model type '{model_type}' is not allowed on your current plan.",
        )


def ensure_hyperparam_tier_for_model_payload(
    ctx: EntitlementContext,
    *,
    preset_key: Optional[str],
    lightgbm_params: Dict[str, Any],
    preset_lightgbm_params: Optional[Dict[str, Any]] = None,
) -> None:
    tier = get_limit_string(ctx, "hyperparam_tier", default="editable").lower()
    if tier != "preset_only":
        return

    normalized_preset = str(preset_key or "").strip().lower()
    if normalized_preset not in MODEL_PRESET_KEYS:
        raise _entitlement_http_error(
            code="HYPERPARAM_TIER_FORBIDDEN",
            plan_key=ctx.plan_key,
            limit_key="hyperparam_tier",
            current=normalized_preset or None,
            limit="preset_only",
            required_plan=next_upgrade_plan(ctx.plan_key),
            upgrade_hint="Free plan requires selecting a preset model profile (Fast/Balanced/Deeper).",
            status_code=status.HTTP_403_FORBIDDEN,
        )

    current_params = {
        str(key): value
        for key, value in dict(lightgbm_params or {}).items()
        if value is not None
    }
    if not current_params:
        return

    if preset_lightgbm_params is not None:
        preset_params = {
            str(key): value
            for key, value in dict(preset_lightgbm_params or {}).items()
            if value is not None
        }
        if current_params == preset_params:
            return

    raise _entitlement_http_error(
        code="HYPERPARAM_TIER_FORBIDDEN",
        plan_key=ctx.plan_key,
        limit_key="hyperparam_tier",
        current="custom_hyperparams",
        limit="preset_only",
        required_plan=next_upgrade_plan(ctx.plan_key),
        upgrade_hint="Custom hyperparameters are not available on Free plan.",
        status_code=status.HTTP_403_FORBIDDEN,
    )


def ensure_saved_model_usable_for_run(
    ctx: EntitlementContext,
    *,
    model_type: str,
    model_preset_key: Optional[str],
) -> None:
    ensure_model_type_allowed(ctx, model_type=model_type)
    tier = get_limit_string(ctx, "hyperparam_tier", default="editable").lower()
    if tier != "preset_only":
        return
    normalized = str(model_preset_key or "").strip().lower()
    if normalized not in MODEL_PRESET_KEYS:
        raise _entitlement_http_error(
            code="HYPERPARAM_TIER_FORBIDDEN",
            plan_key=ctx.plan_key,
            limit_key="hyperparam_tier",
            current="custom_model",
            limit="preset_only",
            required_plan=next_upgrade_plan(ctx.plan_key),
            upgrade_hint="This model uses custom hyperparameters. Upgrade plan or select a preset model.",
            status_code=status.HTTP_403_FORBIDDEN,
        )


def export_tier(ctx: EntitlementContext) -> str:
    return get_limit_string(ctx, "export_tier", default="none").lower() or "none"


def artifact_allowed_for_export_tier(*, tier: str, artifact_key: str) -> bool:
    tier_norm = str(tier or "").strip().lower()
    key = str(artifact_key or "").strip().lower()
    if tier_norm == "full":
        return True
    if tier_norm == "summary":
        return key in SUMMARY_EXPORT_ARTIFACT_KEYS
    return False


def ensure_artifact_export_allowed(ctx: EntitlementContext, *, artifact_key: str) -> None:
    tier = export_tier(ctx)
    if artifact_allowed_for_export_tier(tier=tier, artifact_key=artifact_key):
        return
    required_plan = "starter" if tier == "none" else "pro"
    raise _entitlement_http_error(
        code="EXPORT_TIER_FORBIDDEN",
        plan_key=ctx.plan_key,
        limit_key="export_tier",
        current=tier,
        required_plan=required_plan,
        upgrade_hint=(
            "Artifact export is restricted on your current plan. "
            f"Upgrade to {required_plan.title()} for broader export access."
        ),
        status_code=status.HTTP_403_FORBIDDEN,
    )


def filter_artifact_keys_for_export_tier(ctx: EntitlementContext, artifact_keys: Iterable[str]) -> Set[str]:
    tier = export_tier(ctx)
    allowed: Set[str] = set()
    for key in artifact_keys:
        normalized = str(key or "").strip().lower()
        if artifact_allowed_for_export_tier(tier=tier, artifact_key=normalized):
            allowed.add(normalized)
    return allowed


def ensure_trades_csv_export_allowed(ctx: EntitlementContext) -> None:
    tier = export_tier(ctx)
    if tier in {"summary", "full"}:
        return
    raise _entitlement_http_error(
        code="EXPORT_TIER_FORBIDDEN",
        plan_key=ctx.plan_key,
        limit_key="export_tier",
        current=tier,
        required_plan="starter",
        upgrade_hint="CSV export is restricted on your current plan. Upgrade to Starter to export trades.",
        status_code=status.HTTP_403_FORBIDDEN,
    )
