import json
from pathlib import Path
from typing import Any, Dict, List, Optional

import asyncpg
from fastapi import APIRouter, Depends

from ..database import get_db_pool
from ..dependencies import get_current_user
from ..models import NotificationResponse, OverviewResponse, OverviewStatsResponse, RunSummaryResponse
from ..repositories import row_to_iso_str, run_row_to_summary


router = APIRouter(prefix="/api/v1/overview", tags=["overview"])
ACTIVE_STATES = ("queued", "running", "uploading_results")


def _notification_row(row: asyncpg.Record) -> NotificationResponse:
    return NotificationResponse(
        id=int(row["id"]),
        run_id=str(row["run_id"]) if row["run_id"] is not None else None,
        type=str(row["type"]),
        title=str(row["title"]),
        message=str(row["message"]),
        read_at=row_to_iso_str(row["read_at"]),
        created_at=row_to_iso_str(row["created_at"]) or "",
    )


def _load_equity_curve(path_value: str) -> List[Dict[str, Any]]:
    raw = str(path_value or "").strip()
    if not raw:
        return []
    path = Path(raw).expanduser().resolve()
    if not path.exists() or not path.is_file():
        return []
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return []
    points = payload.get("points") if isinstance(payload, dict) else payload
    if not isinstance(points, list):
        return []
    output = []
    for item in points:
        if not isinstance(item, dict):
            continue
        try:
            output.append(
                {
                    "timestamp": str(item.get("timestamp") or ""),
                    "equity_pct": float(item.get("equity_pct") or 0.0),
                    "benchmark_pct": None
                    if item.get("benchmark_pct") is None
                    else float(item.get("benchmark_pct")),
                    "drawdown_pct": None if item.get("drawdown_pct") is None else float(item.get("drawdown_pct")),
                }
            )
        except Exception:
            continue
    return [point for point in output if point["timestamp"]]


def _success_rate(completed: int, failed: int) -> float:
    total = int(completed) + int(failed)
    if total <= 0:
        return 0.0
    return round((float(completed) / float(total)) * 100.0, 1)


def _build_research_momentum_curve(rows: List[asyncpg.Record]) -> List[Dict[str, Any]]:
    completed = 0
    failed = 0
    points: List[Dict[str, Any]] = []
    for row in rows:
        status = str(row["status"] or "").strip().lower()
        finished_at = row_to_iso_str(row["finished_at"])
        if not finished_at:
            continue
        if status == "failed":
            failed += 1
            continue
        if status != "completed":
            continue
        completed += 1
        total = completed + failed
        score = 0.0 if total <= 0 else round((float(completed) / float(total)) * 100.0, 2)
        points.append(
            {
                "timestamp": finished_at,
                "equity_pct": float(score),
                "benchmark_pct": None,
                "drawdown_pct": None,
            }
        )
    return points


async def _fetch_run_rows(conn: asyncpg.Connection, user_id: str, *, only_active: bool = False, limit: int = 6):
    return await conn.fetch(
        """
        SELECT
            r.id,
            r.run_name,
            r.notes,
            r.run_type,
            COALESCE(r.dataset_id::text, r.dataset_snapshot_id::text) AS dataset_id,
            COALESCE(r.feature_set_id::text, r.feature_set_snapshot_id::text) AS feature_set_id,
            COALESCE(r.label_set_id::text, r.label_set_snapshot_id::text) AS label_set_id,
            COALESCE(r.model_id::text, r.model_snapshot_id::text) AS model_id,
            COALESCE(r.strategy_id::text, r.strategy_snapshot_id::text) AS strategy_id,
            r.notify_on_completion,
            r.status,
            r.current_step,
            r.progress_pct,
            r.display_message,
            r.error_message,
            r.symbol,
            r.timeframe,
            r.artifact_root_path,
            r.model_summary_path,
            r.backtest_summary_path,
            r.prediction_summary_path,
            r.decision_summary_path,
            r.broker_summary_path,
            r.equity_curve_path,
            r.wallet_summary_path,
            r.debug_log_path,
            r.requested_at,
            r.started_at,
            r.finished_at,
            COALESCE(d.name, r.dataset_snapshot_name) AS dataset_name,
            COALESCE(f.name, r.feature_set_snapshot_name) AS feature_set_name,
            COALESCE(l.name, r.label_set_snapshot_name) AS label_set_name,
            COALESCE(m.name, r.model_snapshot_name) AS model_name,
            COALESCE(s.name, r.strategy_snapshot_name) AS strategy_name
        FROM runs r
        LEFT JOIN saved_datasets d ON d.id = r.dataset_id
        LEFT JOIN saved_feature_sets f ON f.id = r.feature_set_id
        LEFT JOIN saved_label_sets l ON l.id = r.label_set_id
        LEFT JOIN saved_models m ON m.id = r.model_id
        LEFT JOIN saved_strategies s ON s.id = r.strategy_id
        WHERE r.user_id = $1::uuid
          AND ($2::boolean = FALSE OR r.status = ANY($3::text[]))
        ORDER BY r.created_at DESC
        LIMIT $4
        """,
        user_id,
        bool(only_active),
        list(ACTIVE_STATES),
        limit,
    )


@router.get("", response_model=OverviewResponse)
async def get_overview(
    pool: asyncpg.Pool = Depends(get_db_pool),
    current_user=Depends(get_current_user),
):
    async with pool.acquire() as conn:
        status_counts = await conn.fetch(
            """
            SELECT status, COUNT(*) AS count
            FROM runs
            WHERE user_id = $1::uuid
            GROUP BY status
            """,
            current_user.id,
        )
        counts = {str(row["status"]): int(row["count"]) for row in status_counts}
        datasets_ready = await conn.fetchval(
            "SELECT COUNT(*) FROM saved_datasets WHERE user_id = $1::uuid AND status = 'ready'",
            current_user.id,
        )
        models_ready = await conn.fetchval(
            "SELECT COUNT(*) FROM saved_models WHERE user_id = $1::uuid AND status = 'ready'",
            current_user.id,
        )
        labels_ready = await conn.fetchval(
            "SELECT COUNT(*) FROM saved_label_sets WHERE user_id = $1::uuid AND status = 'ready'",
            current_user.id,
        )
        strategies_ready = await conn.fetchval(
            "SELECT COUNT(*) FROM saved_strategies WHERE user_id = $1::uuid AND status = 'ready'",
            current_user.id,
        )
        active_rows = await _fetch_run_rows(conn, current_user.id, only_active=True, limit=1)
        recent_rows = await _fetch_run_rows(conn, current_user.id, limit=6)
        momentum_rows = await conn.fetch(
            """
            SELECT status, finished_at
            FROM runs
            WHERE user_id = $1::uuid
              AND status = ANY($2::text[])
              AND finished_at IS NOT NULL
            ORDER BY finished_at ASC
            LIMIT 2000
            """,
            current_user.id,
            ["completed", "failed"],
        )
        notification_rows = await conn.fetch(
            """
            SELECT id, run_id, type, title, message, read_at, created_at
            FROM notifications
            WHERE user_id = $1::uuid
            ORDER BY created_at DESC
            LIMIT 5
            """,
            current_user.id,
        )

    current_source = active_rows[0] if active_rows else (recent_rows[0] if recent_rows else None)
    current_run: Optional[RunSummaryResponse] = None
    equity_curve: List[Dict[str, Any]] = []
    equity_curve = _build_research_momentum_curve(momentum_rows)
    if current_source is not None:
        summary = run_row_to_summary(current_source)
        current_run = RunSummaryResponse(**summary)

    stats = OverviewStatsResponse(
        active_runs=sum(counts.get(status, 0) for status in ACTIVE_STATES),
        total_runs=sum(int(count) for count in counts.values()),
        queued_runs=counts.get("queued", 0),
        completed_runs=counts.get("completed", 0),
        failed_runs=counts.get("failed", 0),
        success_rate_pct=_success_rate(counts.get("completed", 0), counts.get("failed", 0)),
        datasets_ready=int(datasets_ready or 0),
        labels_ready=int(labels_ready or 0),
        models_ready=int(models_ready or 0),
        strategies_ready=int(strategies_ready or 0),
    )
    return OverviewResponse(
        stats=stats,
        current_run=current_run,
        recent_runs=[RunSummaryResponse(**run_row_to_summary(row)) for row in recent_rows],
        notifications=[_notification_row(row) for row in notification_rows],
        equity_curve=equity_curve,
    )
