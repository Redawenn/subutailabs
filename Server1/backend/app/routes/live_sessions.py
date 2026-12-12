"""Live (forward paper-trading) session API.

Security: Clerk JWT (get_current_user), ownership isolation, the allow_live
capability, a concurrent session limit, rate limiting, idempotency and SSE stream tokens.
A live session is derived from a completed run; the user only picks the source run and
feature_plan/symbol/timeframe/decision/model are resolved automatically.
"""

import asyncio
import json
import uuid
from datetime import datetime
from typing import Any, Dict, List, Optional

import asyncpg
from fastapi import APIRouter, Depends, Header, HTTPException, Query, Request, Response, status
from fastapi.responses import StreamingResponse

from services.shared_contracts.feature_engine import (
    compress_compiled_run_config,
    decompress_compiled_run_config,
)
from services.shared_contracts.live_contracts import (
    LIVE_CHART_HISTORY_SUBJECT,
    LIVE_CONTROL_STREAM,
    LIVE_CONTROL_SUBJECT,
    LiveControlMessage,
)

from ..database import get_db_pool
from ..dependencies import get_current_user, get_settings
from ..idempotency import (
    build_request_hash,
    check_or_begin_idempotent_request,
    finalize_idempotent_request,
    normalize_idempotency_key,
)
from ..models import (
    LiveSessionCreateRequest,
    LiveSessionCreateResponse,
    LiveSessionDetailResponse,
    LiveSessionEventResponse,
    LiveSessionListResponse,
    LiveSessionResultResponse,
    LiveSessionStreamSessionResponse,
    LiveSessionSummaryResponse,
    LiveSessionTradeRowResponse,
)
from ..rate_limit import enforce_rate_limit
from ..security import issue_stream_token, verify_stream_token
from ..services.entitlements import (
    capability_enabled,
    live_session_duration_limit_seconds,
    max_active_live_sessions_limit,
    resolve_entitlement_context,
)

router = APIRouter(prefix="/api/v1/live-sessions", tags=["live-sessions"])

LIVE_CREATE_RATE_LIMIT_PER_MINUTE = 6
LIVE_STREAM_SESSION_RATE_LIMIT_PER_MINUTE = 30
LIVE_CREATE_IDEMPOTENCY_ENDPOINT = "live.sessions.create"
STREAM_POLL_INTERVAL_SECONDS = 1.0
ACTIVE_LIVE_STATUSES = ["starting", "live_running", "live_paused"]
# Chart history: supported timeframes; tf=1s comes from the buffer, the others from worker klines request/reply.
LIVE_CHART_HISTORY_TFS = {"1s", "1m", "5m", "15m", "30m", "1h", "4h"}
LIVE_CHART_HISTORY_TIMEOUT_SEC = 5.0


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _iso(value: Any) -> Optional[str]:
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%dT%H:%M:%SZ")
    if value is None:
        return None
    return str(value)


def _row_to_summary(row: asyncpg.Record) -> LiveSessionSummaryResponse:
    keys = row.keys()
    return LiveSessionSummaryResponse(
        session_id=str(row["id"]),
        session_name=str(row["session_name"] or ""),
        source_run_id=str(row["source_run_id"]) if row["source_run_id"] is not None else None,
        model_id=str(row["model_id"]) if row["model_id"] is not None else None,
        symbol=str(row["symbol"] or ""),
        timeframe=str(row["timeframe"] or ""),
        status=str(row["status"]),
        last_heartbeat_at=_iso(row["last_heartbeat_at"]),
        started_at=_iso(row["started_at"]),
        stopped_at=_iso(row["stopped_at"]),
        created_at=_iso(row["created_at"]),
        updated_at=_iso(row["updated_at"]),
        max_duration_seconds=(int(row["max_duration_seconds"]) if "max_duration_seconds" in keys and row["max_duration_seconds"] is not None else None),
        stop_reason=(str(row["stop_reason"]) if "stop_reason" in keys and row["stop_reason"] is not None else None),
    )


async def _enforce(request: Request, *, user_id: str, bucket: str, limit: int) -> None:
    await enforce_rate_limit(
        request, bucket=bucket, actor=f"user:{str(user_id).strip()}", limit=int(limit), window_seconds=60
    )


async def _get_owned_session(conn: asyncpg.Connection, session_id: str, user_id: str) -> asyncpg.Record:
    row = await conn.fetchrow(
        """
        SELECT id, user_id, session_name, source_run_id, model_id, symbol, timeframe, status,
               last_heartbeat_at, started_at, stopped_at, created_at, updated_at,
               max_duration_seconds, stop_reason
          FROM live_sessions
         WHERE id = $1::uuid AND user_id = $2::uuid
        """,
        session_id, user_id,
    )
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Live session not found")
    return row


async def _ensure_active_live_capacity(conn: asyncpg.Connection, *, ctx, user_id: str) -> None:
    limit = max_active_live_sessions_limit(ctx)
    active = int(
        await conn.fetchval(
            "SELECT COUNT(*) FROM live_sessions WHERE user_id = $1::uuid AND status = ANY($2::text[])",
            user_id, ACTIVE_LIVE_STATUSES,
        ) or 0
    )
    if active >= int(limit):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail={
                "code": "ACTIVE_LIVE_LIMIT_EXCEEDED",
                "limit_key": "max_active_live_sessions",
                "current": active,
                "limit": int(limit),
                "upgrade_hint": "The active live session limit has been reached. Stop a session or upgrade your plan.",
            },
        )


async def _build_compiled_live_config(
    conn: asyncpg.Connection, run: asyncpg.Record
) -> Dict[str, Any]:
    cfg_row = await conn.fetchrow(
        "SELECT compiled_run_config, compiled_encoding FROM run_configs WHERE run_id = $1::uuid",
        run["id"],
    )
    if cfg_row is None or cfg_row["compiled_run_config"] is None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Source run compiled config not found")
    src = decompress_compiled_run_config(
        bytes(cfg_row["compiled_run_config"]), encoding=str(cfg_row["compiled_encoding"] or "zstd")
    )

    max_lookback = 0
    try:
        ml = await conn.fetchval(
            "SELECT sf.max_lookback_bars FROM saved_feature_sets sf JOIN runs r ON r.feature_set_id = sf.id WHERE r.id = $1::uuid",
            run["id"],
        )
        max_lookback = int(ml or 0)
    except Exception:
        max_lookback = 0

    artifact_root = str(run["artifact_root_path"] or "").strip()
    model_id = str(run["model_id"])
    model_artifact_dir = f"{artifact_root}/models/{model_id}" if artifact_root else f"models/{model_id}"

    symbol = str(src.get("symbol") or run["symbol"] or "").upper().strip()
    timeframe = str(src.get("timeframe") or run["timeframe"] or "5m").strip().lower()

    live_cfg: Dict[str, Any] = {
        "symbol": symbol,
        "timeframe": timeframe,
        "feature_plan": src.get("feature_plan") or {},
        "feature_columns": src.get("feature_columns") or [],
        "label_spec": src.get("label_spec") or {},
        "decision": src.get("decision") or {},
        "paperbroker": src.get("paperbroker") or {},
        "model_artifact_dir": model_artifact_dir,
        "live_mode": True,
        "max_lookback_bars": max_lookback,
    }
    compiled, encoding = compress_compiled_run_config(live_cfg)
    return {
        "compiled": compiled, "encoding": encoding,
        "symbol": symbol, "timeframe": timeframe, "model_id": model_id,
    }


async def _publish_control(request: Request, *, action: str, session_id: str, user_id: str) -> None:
    nats_bus = getattr(request.app.state, "nats_bus", None)
    if nats_bus is None:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="NATS is not ready")
    msg = LiveControlMessage(
        control_id=str(uuid.uuid4()), action=action, session_id=session_id, user_id=user_id
    )
    await nats_bus.publish_json(
        subject=LIVE_CONTROL_SUBJECT, payload=msg.model_dump(mode="python"),
        msg_id=msg.control_id, stream=LIVE_CONTROL_STREAM,
    )


# ---------------------------------------------------------------------------
# Endpoints
# ---------------------------------------------------------------------------

@router.post("", response_model=LiveSessionCreateResponse, status_code=status.HTTP_201_CREATED)
async def create_live_session(
    payload: LiveSessionCreateRequest,
    request: Request,
    idempotency_key: Optional[str] = Header(default=None, alias="Idempotency-Key"),
    pool: asyncpg.Pool = Depends(get_db_pool),
    current_user=Depends(get_current_user),
):
    await _enforce(request, user_id=current_user.id, bucket=LIVE_CREATE_IDEMPOTENCY_ENDPOINT,
                   limit=LIVE_CREATE_RATE_LIMIT_PER_MINUTE)
    norm_key = normalize_idempotency_key(idempotency_key)
    request_hash = build_request_hash(payload.model_dump(mode="python")) if norm_key else ""

    created: Optional[LiveSessionCreateResponse] = None
    async with pool.acquire() as conn:
        async with conn.transaction():
            if norm_key is not None:
                decision = await check_or_begin_idempotent_request(
                    conn, user_id=current_user.id, endpoint=LIVE_CREATE_IDEMPOTENCY_ENDPOINT,
                    idempotency_key=norm_key, request_hash=request_hash,
                )
                if decision.action == "replay":
                    return LiveSessionCreateResponse.model_validate(dict(decision.response_payload or {}))

            ctx = await resolve_entitlement_context(conn, user_id=current_user.id, lock_user=True)
            if not capability_enabled(ctx, "allow_live", default=False):
                raise HTTPException(
                    status_code=status.HTTP_403_FORBIDDEN,
                    detail={"code": "CAPABILITY_FORBIDDEN", "plan_key": ctx.plan_key,
                            "limit_key": "allow_live", "upgrade_hint": "Live mode is not included in your plan."},
                )

            run = await conn.fetchrow(
                """
                SELECT id, user_id, status, symbol, timeframe, model_id, artifact_root_path
                  FROM runs WHERE id = $1::uuid AND user_id = $2::uuid
                """,
                str(payload.source_run_id), current_user.id,
            )
            if run is None:
                raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Source run not found")
            if str(run["status"]).strip().lower() != "completed":
                raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Source run is not completed")
            if run["model_id"] is None:
                raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="The source run does not contain a trained model")

            await _ensure_active_live_capacity(conn, ctx=ctx, user_id=current_user.id)

            # Automatic shutdown budget based on the subscription (enforced by the worker).
            max_duration_seconds = live_session_duration_limit_seconds(ctx)

            built = await _build_compiled_live_config(conn, run)
            session_id = str(uuid.uuid4())
            session_name = (payload.session_name or f"Live {built['symbol']} {built['timeframe']}").strip()

            await conn.execute(
                """
                INSERT INTO live_sessions
                    (id, user_id, session_name, source_run_id, model_id, symbol, timeframe,
                     status, last_event_sequence, compiled_live_config, compiled_encoding,
                     entitlement_snapshot_json, limits_snapshot_json, max_duration_seconds)
                VALUES ($1::uuid, $2::uuid, $3, $4::uuid, $5::uuid, $6, $7,
                        'starting', 0, $8, $9, $10::jsonb, $11::jsonb, $12)
                """,
                session_id, current_user.id, session_name, str(payload.source_run_id), built["model_id"],
                built["symbol"], built["timeframe"], built["compiled"], built["encoding"],
                json.dumps(dict(getattr(ctx, "capabilities", {})), default=str),
                json.dumps(dict(getattr(ctx, "limits", {})), default=str),
                int(max_duration_seconds),
            )

            created = LiveSessionCreateResponse(session_id=session_id, status="starting")
            if norm_key is not None:
                await finalize_idempotent_request(
                    conn, user_id=current_user.id, endpoint=LIVE_CREATE_IDEMPOTENCY_ENDPOINT,
                    idempotency_key=norm_key, request_hash=request_hash,
                    response_payload=created.model_dump(mode="python"),
                    response_status_code=status.HTTP_201_CREATED,
                )

    # After commit: publish the control message now so the worker can read it from the DB.
    await _publish_control(request, action="start", session_id=created.session_id, user_id=current_user.id)
    return created


@router.get("", response_model=LiveSessionListResponse)
async def list_live_sessions(
    pool: asyncpg.Pool = Depends(get_db_pool),
    current_user=Depends(get_current_user),
):
    rows = await pool.fetch(
        """
        SELECT id, user_id, session_name, source_run_id, model_id, symbol, timeframe, status,
               last_heartbeat_at, started_at, stopped_at, created_at, updated_at,
               max_duration_seconds, stop_reason
          FROM live_sessions WHERE user_id = $1::uuid
         ORDER BY updated_at DESC LIMIT 100
        """,
        current_user.id,
    )
    return LiveSessionListResponse(sessions=[_row_to_summary(r) for r in rows])


@router.get("/{session_id}", response_model=LiveSessionDetailResponse)
async def get_live_session(
    session_id: str,
    pool: asyncpg.Pool = Depends(get_db_pool),
    current_user=Depends(get_current_user),
):
    async with pool.acquire() as conn:
        row = await _get_owned_session(conn, session_id, current_user.id)
        events = await conn.fetch(
            """
            SELECT event_id, event_sequence, status, event_type, message, payload_json,
                   error_code, error_message, created_at
              FROM live_session_events WHERE session_id = $1::uuid
             ORDER BY id DESC LIMIT 100
            """,
            session_id,
        )
        trades = await conn.fetch(
            """
            SELECT trade_id, entry_ts, exit_ts, side, entry_price, exit_price, gross_bps,
                   fee_bps, net_bps, hold_bars, status, close_reason_code
              FROM live_session_trade_rows WHERE session_id = $1::uuid
             ORDER BY entry_ts DESC LIMIT 100
            """,
            session_id,
        )
        result_row = await conn.fetchrow(
            """
            SELECT duration_seconds, stop_reason, trade_count, win_rate_pct, avg_net_bps,
                   cumulative_net_bps, net_pnl_quote, gross_pnl_quote, sharpe, sortino, calmar,
                   profit_factor, max_drawdown_bps, max_drawdown_quote, final_equity,
                   total_return_pct, artifact_root_path, results_dir, paperbroker_dir,
                   live_summary_path, equity_curve_path, summary_json, equity_curve_json, created_at
              FROM live_session_results WHERE session_id = $1::uuid
            """,
            session_id,
        )
    timeline = [
        LiveSessionEventResponse(
            event_id=str(e["event_id"]), event_sequence=int(e["event_sequence"]),
            status=str(e["status"]), type=str(e["event_type"]), message=str(e["message"] or ""),
            payload=_parse_json(e["payload_json"]), error_code=e["error_code"],
            error_message=e["error_message"], created_at=_iso(e["created_at"]),
        )
        for e in reversed(events)
    ]
    recent_trades = [
        LiveSessionTradeRowResponse(
            trade_id=str(t["trade_id"]), entry_ts=_iso(t["entry_ts"]), exit_ts=_iso(t["exit_ts"]),
            side=str(t["side"]), entry_price=float(t["entry_price"] or 0.0),
            exit_price=(float(t["exit_price"]) if t["exit_price"] is not None else None),
            gross_bps=(float(t["gross_bps"]) if t["gross_bps"] is not None else None),
            fee_bps=(float(t["fee_bps"]) if t["fee_bps"] is not None else None),
            net_bps=(float(t["net_bps"]) if t["net_bps"] is not None else None),
            hold_bars=int(t["hold_bars"] or 0), status=str(t["status"]),
            close_reason_code=t["close_reason_code"],
        )
        for t in trades
    ]
    result = _row_to_result(result_row) if result_row is not None else None
    return LiveSessionDetailResponse(
        session=_row_to_summary(row), timeline=timeline, recent_trades=recent_trades, result=result
    )


def _row_to_result(row: asyncpg.Record) -> LiveSessionResultResponse:
    return LiveSessionResultResponse(
        duration_seconds=int(row["duration_seconds"] or 0),
        stop_reason=(str(row["stop_reason"]) if row["stop_reason"] is not None else None),
        trade_count=int(row["trade_count"] or 0),
        win_rate_pct=_of(row["win_rate_pct"]),
        avg_net_bps=_of(row["avg_net_bps"]),
        cumulative_net_bps=_of(row["cumulative_net_bps"]),
        net_pnl_quote=_of(row["net_pnl_quote"]),
        gross_pnl_quote=_of(row["gross_pnl_quote"]),
        sharpe=_of(row["sharpe"]),
        sortino=_of(row["sortino"]),
        calmar=_of(row["calmar"]),
        profit_factor=_of(row["profit_factor"]),
        max_drawdown_bps=_of(row["max_drawdown_bps"]),
        max_drawdown_quote=_of(row["max_drawdown_quote"]),
        final_equity=_of(row["final_equity"]),
        total_return_pct=_of(row["total_return_pct"]),
        artifact_root_path=(str(row["artifact_root_path"]) if row["artifact_root_path"] is not None else None),
        results_dir=(str(row["results_dir"]) if row["results_dir"] is not None else None),
        paperbroker_dir=(str(row["paperbroker_dir"]) if row["paperbroker_dir"] is not None else None),
        live_summary_path=(str(row["live_summary_path"]) if row["live_summary_path"] is not None else None),
        equity_curve_path=(str(row["equity_curve_path"]) if row["equity_curve_path"] is not None else None),
        summary=_parse_json(row["summary_json"]),
        equity_curve=_parse_json(row["equity_curve_json"]),
        created_at=_iso(row["created_at"]),
    )


def _of(value: Any) -> Optional[float]:
    if value is None:
        return None
    try:
        return float(value)
    except (TypeError, ValueError):
        return None


@router.post("/{session_id}/stop")
async def stop_live_session(
    session_id: str, request: Request,
    pool: asyncpg.Pool = Depends(get_db_pool), current_user=Depends(get_current_user),
):
    async with pool.acquire() as conn:
        await _get_owned_session(conn, session_id, current_user.id)
        await conn.execute(
            "UPDATE live_sessions SET status='stopping', updated_at=NOW() WHERE id=$1::uuid", session_id
        )
    await _publish_control(request, action="stop", session_id=session_id, user_id=current_user.id)
    return {"session_id": session_id, "status": "stopping"}


@router.post("/{session_id}/pause")
async def pause_live_session(
    session_id: str, request: Request,
    pool: asyncpg.Pool = Depends(get_db_pool), current_user=Depends(get_current_user),
):
    async with pool.acquire() as conn:
        await _get_owned_session(conn, session_id, current_user.id)
    await _publish_control(request, action="pause", session_id=session_id, user_id=current_user.id)
    return {"session_id": session_id, "status": "live_paused"}


@router.post("/{session_id}/resume")
async def resume_live_session(
    session_id: str, request: Request,
    pool: asyncpg.Pool = Depends(get_db_pool), current_user=Depends(get_current_user),
):
    async with pool.acquire() as conn:
        await _get_owned_session(conn, session_id, current_user.id)
    await _publish_control(request, action="resume", session_id=session_id, user_id=current_user.id)
    return {"session_id": session_id, "status": "live_running"}


@router.post("/{session_id}/events/session", response_model=LiveSessionStreamSessionResponse)
async def create_live_events_session(
    session_id: str, request: Request, response: Response,
    pool: asyncpg.Pool = Depends(get_db_pool), current_user=Depends(get_current_user),
    settings=Depends(get_settings),
):
    await _enforce(request, user_id=current_user.id, bucket="live.events.session",
                   limit=LIVE_STREAM_SESSION_RATE_LIMIT_PER_MINUTE)
    async with pool.acquire() as conn:
        await _get_owned_session(conn, session_id, current_user.id)
    issued = issue_stream_token(
        secret=settings.stream_token_secret, user_id=current_user.id,
        run_id=session_id, ttl_seconds=settings.stream_token_ttl_seconds,
    )
    response.set_cookie(
        key=settings.stream_cookie_name, value=issued["token"], httponly=True,
        secure=settings.stream_cookie_secure, samesite=settings.stream_cookie_samesite,
        max_age=settings.stream_token_ttl_seconds,
        path=f"/api/v1/live-sessions/{session_id}/events/stream",
    )
    return LiveSessionStreamSessionResponse(session_id=session_id, expires_at=issued["expires_at"])


@router.get("/{session_id}/events/stream")
async def stream_live_events(
    session_id: str, request: Request,
    last_event_id: int = Query(default=0, ge=0),
    pool: asyncpg.Pool = Depends(get_db_pool),
):
    settings = getattr(request.app.state, "settings", None)
    if settings is None:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Settings are not ready")
    token = str(request.cookies.get(settings.stream_cookie_name) or "").strip()
    if not token:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Event stream cookie not found")
    try:
        claims = verify_stream_token(token=token, secret=settings.stream_token_secret)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=f"Invalid cookie: {exc}") from exc

    claim_user_id = str(claims["user_id"])
    if str(claims.get("run_id")) != session_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Cookie does not match session_id")

    async with pool.acquire() as conn:
        await _get_owned_session(conn, session_id, claim_user_id)

    async def _gen():
        cursor = int(last_event_id)
        while True:
            if await request.is_disconnected():
                break
            rows = await pool.fetch(
                """
                SELECT id, event_id, event_sequence, status, event_type, message, payload_json,
                       error_code, error_message, created_at
                  FROM live_session_events
                 WHERE session_id = $1::uuid AND user_id = $2::uuid AND id > $3
                 ORDER BY id ASC LIMIT 200
                """,
                session_id, claim_user_id, cursor,
            )
            if rows:
                for row in rows:
                    cursor = max(cursor, int(row["id"]))
                    body = json.dumps({
                        "id": int(row["id"]), "event_id": str(row["event_id"]),
                        "event_sequence": int(row["event_sequence"]), "status": str(row["status"]),
                        "type": str(row["event_type"]), "message": str(row["message"] or ""),
                        "payload": _parse_json(row["payload_json"]),
                        "error_code": row["error_code"], "error_message": row["error_message"],
                        "created_at": _iso(row["created_at"]),
                    }, ensure_ascii=True)
                    yield f"id: {int(row['id'])}\n"
                    yield "event: live_event\n"
                    yield f"data: {body}\n\n"
                continue
            yield "event: ping\n"
            yield "data: {}\n\n"
            await asyncio.sleep(STREAM_POLL_INTERVAL_SECONDS)

    return StreamingResponse(
        _gen(), media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "Connection": "keep-alive", "X-Accel-Buffering": "no"},
    )


# ---------------------------------------------------------------------------
# Chart (live 1s candles) SSE -- same as the events/stream pattern, but fed from the
# in-memory ChartHub instead of the DB (not persisted). The cookie path is scoped to
# chart/stream (a different path from the events cookie, so the two never collide).
# ---------------------------------------------------------------------------

@router.post("/{session_id}/chart/session", response_model=LiveSessionStreamSessionResponse)
async def create_live_chart_session(
    session_id: str, request: Request, response: Response,
    pool: asyncpg.Pool = Depends(get_db_pool), current_user=Depends(get_current_user),
    settings=Depends(get_settings),
):
    await _enforce(request, user_id=current_user.id, bucket="live.chart.session",
                   limit=LIVE_STREAM_SESSION_RATE_LIMIT_PER_MINUTE)
    async with pool.acquire() as conn:
        await _get_owned_session(conn, session_id, current_user.id)
    issued = issue_stream_token(
        secret=settings.stream_token_secret, user_id=current_user.id,
        run_id=session_id, ttl_seconds=settings.stream_token_ttl_seconds,
    )
    response.set_cookie(
        key=settings.stream_cookie_name, value=issued["token"], httponly=True,
        secure=settings.stream_cookie_secure, samesite=settings.stream_cookie_samesite,
        max_age=settings.stream_token_ttl_seconds,
        path=f"/api/v1/live-sessions/{session_id}/chart/stream",
    )
    return LiveSessionStreamSessionResponse(session_id=session_id, expires_at=issued["expires_at"])


@router.get("/{session_id}/chart/stream")
async def stream_live_chart(
    session_id: str, request: Request,
    pool: asyncpg.Pool = Depends(get_db_pool),
):
    settings = getattr(request.app.state, "settings", None)
    if settings is None:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Settings are not ready")
    token = str(request.cookies.get(settings.stream_cookie_name) or "").strip()
    if not token:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Chart stream cookie not found")
    try:
        claims = verify_stream_token(token=token, secret=settings.stream_token_secret)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail=f"Invalid cookie: {exc}") from exc

    claim_user_id = str(claims["user_id"])
    if str(claims.get("run_id")) != session_id:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Cookie does not match session_id")

    async with pool.acquire() as conn:
        await _get_owned_session(conn, session_id, claim_user_id)

    chart_hub = getattr(request.app.state, "chart_hub", None)
    if chart_hub is None:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail="Chart is not ready")

    history, queue = chart_hub.subscribe_session(session_id)

    async def _gen():
        try:
            # On connect, first send the history (ring buffer) as a single snapshot event, then live candles.
            snapshot = json.dumps({"candles": history}, ensure_ascii=True)
            yield "event: chart_snapshot\n"
            yield f"data: {snapshot}\n\n"
            while True:
                if await request.is_disconnected():
                    break
                try:
                    item = await asyncio.wait_for(queue.get(), timeout=STREAM_POLL_INTERVAL_SECONDS)
                except asyncio.TimeoutError:
                    yield "event: ping\n"
                    yield "data: {}\n\n"
                    continue
                yield "event: chart_candle\n"
                yield f"data: {json.dumps(item, ensure_ascii=True)}\n\n"
        finally:
            chart_hub.unsubscribe_session(session_id, queue)

    return StreamingResponse(
        _gen(), media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "Connection": "keep-alive", "X-Accel-Buffering": "no"},
    )


@router.get("/{session_id}/chart/history")
async def get_live_chart_history(
    session_id: str,
    request: Request,
    tf: str = Query(default="1s"),
    limit: int = Query(default=300, ge=1, le=1500),
    pool: asyncpg.Pool = Depends(get_db_pool),
    current_user=Depends(get_current_user),
):
    """Chart history candles. All timeframes go to the worker over NATS request/reply: tf>=1m -> the
    SAME feed.fetch_klines used by warmup; tf=1s -> 1s bars from feed.fetch_agg_trades (Futures has no 1s klines).
    For tf=1s, fall back to the ChartHub in-memory ring if the worker is down/empty. No new backend HTTP client."""
    tf = str(tf).strip().lower()
    if tf not in LIVE_CHART_HISTORY_TFS:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid timeframe")
    await _enforce(request, user_id=current_user.id, bucket="live.chart.history", limit=60)
    async with pool.acquire() as conn:
        row = await _get_owned_session(conn, session_id, current_user.id)
    symbol = str(row["symbol"] or "").upper()

    # Worker klines/aggTrades request/reply (worker down/timeout -> empty, the frontend fills in from the live stream).
    candles: list = []
    nats_bus = getattr(request.app.state, "nats_bus", None)
    if nats_bus is not None:
        try:
            resp = await nats_bus.request_json(
                LIVE_CHART_HISTORY_SUBJECT,
                {"request_id": str(uuid.uuid4()), "symbol": symbol, "interval": tf, "limit": int(limit)},
                timeout=LIVE_CHART_HISTORY_TIMEOUT_SEC,
            )
            if isinstance(resp, dict) and resp.get("ok"):
                candles = resp.get("candles") or []
        except Exception:
            candles = []

    # tf=1s fallback: if the worker does not reply, use the existing in-memory ring (accumulated since the session started).
    if tf == "1s" and not candles:
        chart_hub = getattr(request.app.state, "chart_hub", None)
        if chart_hub is not None:
            candles = chart_hub.history(session_id, limit)

    return {"candles": candles}


def _parse_json(value: Any) -> Dict[str, Any]:
    if isinstance(value, dict):
        return value
    if value is None:
        return {}
    try:
        out = json.loads(value)
        return out if isinstance(out, dict) else {}
    except (TypeError, ValueError):
        return {}
