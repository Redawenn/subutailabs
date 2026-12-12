"""LiveSessionSupervisor -- lifecycle of a single live session.

Responsibility: build the runners from the compiled live config (DecisionRunner/PaperBrokerRunner
with the SAME setup builders as the backtest), warm up, register with the shared hub, run the
forward pipeline on every tf bar, and publish trade/equity/heartbeat events.

Reuses: engine.main._build_decision_setup/_build_paperbroker_setup/_extract_tp_sl/_ev,
engine.live.live_forward_pipeline, live_warmup, live_ring_buffer.
"""

from __future__ import annotations

import asyncio
import logging
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Awaitable, Callable, Dict, List, Optional

_SERVER2_ROOT = Path(__file__).resolve().parents[3]
if str(_SERVER2_ROOT) not in sys.path:
    sys.path.insert(0, str(_SERVER2_ROOT))

from engine.main import (  # noqa: E402
    _build_decision_setup,
    _build_paperbroker_setup,
    _extract_label_ev_params,
    _extract_tp_sl_from_label_spec,
)
from engine.decision_runner import DecisionRunner  # noqa: E402
from engine.paper_broker_runner import PaperBrokerRunner  # noqa: E402
from engine.market_data_paths import timeframe_to_ms  # noqa: E402
from engine.shared.model_runtime import ArtifactPredictor  # noqa: E402
from engine.training.feature_plan_pipeline_runner import (  # noqa: E402
    FeaturePlanPipelineRunner,
    _collect_feature_plan_source_fields,
    _feature_plan_uses_builtin_card,
)
from engine.live.live_ring_buffer import LiveBarRing, LiveQuoteRing  # noqa: E402
from engine.live.live_forward_pipeline import LiveForwardPipeline  # noqa: E402
from engine.live import live_warmup  # noqa: E402
from engine.live import live_results  # noqa: E402

logger = logging.getLogger(__name__)

EmitEvent = Callable[..., Awaitable[None]]  # (type, status, message, payload)
EmitChart = Callable[[Dict[str, Any]], Awaitable[None]]  # (candle {t,o,h,l,c,v,closed})
Heartbeat = Callable[[], Awaitable[None]]
AutoStop = Callable[[str], Awaitable[None]]  # (reason)


def _sanitize_path_token(token: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_.-]", "_", str(token or "").strip())
    return cleaned or "unknown"


class LiveSessionSupervisor:
    def __init__(
        self,
        *,
        session_id: str,
        user_id: str,
        live_config: Dict[str, Any],
        hub: Any,
        emit_event: EmitEvent,
        heartbeat: Heartbeat,
        emit_chart: Optional[EmitChart] = None,
        heartbeat_interval_sec: float = 20.0,
        workspace_dir: Optional[str] = None,
        max_duration_seconds: Optional[int] = None,
        session_started_at_ms: Optional[int] = None,
        source_run_id: Optional[str] = None,
        on_auto_stop: Optional[AutoStop] = None,
    ) -> None:
        self.session_id = str(session_id)
        self.user_id = str(user_id)
        self.source_run_id = str(source_run_id).strip() if source_run_id else None
        self.cfg = dict(live_config or {})
        self.hub = hub
        self._emit = emit_event
        self._emit_chart = emit_chart
        self._heartbeat = heartbeat
        self._heartbeat_interval = float(heartbeat_interval_sec)
        self._workspace_dir = str(workspace_dir or "").strip()
        self.max_duration_seconds = int(max_duration_seconds) if max_duration_seconds else None
        self._session_started_at_ms = int(session_started_at_ms) if session_started_at_ms else None
        self._on_auto_stop = on_auto_stop

        self.symbol = str(self.cfg.get("symbol") or "").upper().strip()
        self.timeframe = str(self.cfg.get("timeframe") or "5m").strip().lower()
        self.timeframe_ms = int(timeframe_to_ms(self.timeframe))

        self.paused = False
        self._running = False
        self._hb_task: Optional[asyncio.Task] = None
        self._duration_task: Optional[asyncio.Task] = None
        self._trade_cursor = 0
        self._opened_seen: set = set()  # position ids already published as trade_opened
        self._finalized = False

        # Artifact roots: artifacts/users/<user>/live/<session_id>/{paperbroker,results}/
        self.live_dir: Optional[Path] = None
        self.started_at_ms: Optional[int] = None
        self.stop_reason: Optional[str] = None

        self.predictor: Any = None
        self.decision_runner: Optional[DecisionRunner] = None
        self.paper_runner: Optional[PaperBrokerRunner] = None
        self.forward: Optional[LiveForwardPipeline] = None
        self.required_fields: set = set()
        self.required_groups: set = set()

    def _resolve_live_dir(self) -> Optional[Path]:
        """Live artifact root. A live session belongs to its source run, so it is nested under
        that run's folder with its own session UUID:
            artifacts/users/<user>/runs/<source_run_id>/live/<session_id>/
        This groups multiple live sessions of the same run under one 'live/' folder without collisions.
        If source_run_id is missing (defensive), it falls back to the old user-level live/ path."""
        if not self._workspace_dir:
            return None
        base = Path(self._workspace_dir).resolve() / "artifacts" / "users" / _sanitize_path_token(self.user_id)
        if self.source_run_id:
            return base / "runs" / _sanitize_path_token(self.source_run_id) / "live" / _sanitize_path_token(self.session_id)
        return base / "live" / _sanitize_path_token(self.session_id)

    # -- lifecycle --------------------------------------------------------

    async def start(self) -> None:
        feature_plan = dict(self.cfg.get("feature_plan") or {})
        feature_columns = list(self.cfg.get("feature_columns") or [])
        label_spec = self.cfg.get("label_spec") or {}
        decision_cfg = dict(self.cfg.get("decision") or {})
        paper_cfg = dict(self.cfg.get("paperbroker") or {})
        model_artifact_dir = str(self.cfg.get("model_artifact_dir") or "")
        max_lookback = int(self.cfg.get("max_lookback_bars") or 0)

        # model_artifact_dir arrives in the compiled config with the saved_models id (.../models/<model_id>);
        # the actual trained model directory under models/ may have a DIFFERENT id. The path is resolved in ONE
        # place and the same resolved path is given to BOTH the predictor and the decision_runner; otherwise the
        # decision_runner cannot find the raw path and fails with "model_artifact_dir is invalid or not found".
        resolved_model_artifact_dir = _resolve_model_artifact_dir(model_artifact_dir)

        # Predictor (the features/timeframe are already known from the model files).
        self.predictor = ArtifactPredictor(resolved_model_artifact_dir)

        # Source dirs + required source groups (feature plan -> source fields).
        runner = FeaturePlanPipelineRunner()
        runner._resolve_source_dirs(symbol=self.symbol, timeframe=self.timeframe)
        source_fields = _collect_feature_plan_source_fields(feature_plan)
        include_builtin = _feature_plan_uses_builtin_card(feature_plan)
        self.required_fields, self.required_groups = runner._resolve_required_source_groups(
            requested_source_fields=source_fields, include_builtin_price=include_builtin
        )
        self.runner = runner

        # Decision/Broker -- the SAME setup builders as the backtest.
        tp_sl = _extract_tp_sl_from_label_spec(label_spec)
        ev_params = _extract_label_ev_params(label_spec)
        self.decision_runner = DecisionRunner()
        await self.decision_runner.configure(
            _build_decision_setup(
                model_artifact_dir=resolved_model_artifact_dir, decision_cfg=decision_cfg, ev_params=ev_params
            )
        )

        now_ms = _now_ms_aligned(self.timeframe_ms)
        warmup_start_dt = datetime.fromtimestamp((now_ms - max(max_lookback, 1) * self.timeframe_ms) / 1000, tz=timezone.utc)
        far_future_dt = datetime.fromtimestamp((now_ms + 3650 * 24 * 3600 * 1000) / 1000, tz=timezone.utc)
        paper_setup = _build_paperbroker_setup(
            symbol=self.symbol, timeframe=self.timeframe,
            backtest_start_dt=warmup_start_dt, backtest_end_dt=far_future_dt,
            paper_cfg=paper_cfg, tp_sl=tp_sl,
        )
        paper_setup["live_mode"] = True
        paper_setup["force_close_on_stop"] = False
        # Artifacts go under live/<session_id>/paperbroker (the backtest paperbroker counterpart).
        # The real session identity is in the path (live_dir); the broker's internal 'paperbroker' label
        # is only the folder name (DB live trades are written with the manager's session_id).
        self.live_dir = self._resolve_live_dir()
        if self.live_dir is not None:
            paper_setup["artifact_root"] = str(self.live_dir)
            paper_setup["session_id"] = "paperbroker"
        else:
            paper_setup["session_id"] = self.session_id
        self.paper_runner = PaperBrokerRunner()
        await self.paper_runner.configure(paper_setup)
        await self.paper_runner.start()

        # Ring buffers + warm-up.
        holding_bars = int(decision_cfg.get("holding_bars") or self.cfg.get("holding_bars") or 3)
        bar_maxlen = max(int(max_lookback) + 50, 256)
        quote_maxlen = int(holding_bars * (self.timeframe_ms // 60_000)) + 64
        bar_ring = LiveBarRing(symbol=self.symbol, timeframe_ms=self.timeframe_ms, maxlen=bar_maxlen)
        quote_ring = LiveQuoteRing(symbol=self.symbol, maxlen=max(quote_maxlen, 64))

        await self._warmup(bar_ring, quote_ring, now_ms, max_lookback)

        self.forward = LiveForwardPipeline(
            symbol=self.symbol, timeframe=self.timeframe,
            predictor=self.predictor, decision_runner=self.decision_runner,
            paper_runner=self.paper_runner, runner=self.runner,
            bar_ring=bar_ring, quote_ring=quote_ring,
            feature_plan=feature_plan, feature_columns=feature_columns,
            required_fields=self.required_fields, required_groups=self.required_groups,
            warmup_min_bars=int(max_lookback),
        )

        await self.hub.register(
            symbol=self.symbol, timeframe_ms=self.timeframe_ms,
            required_groups=self.required_groups,
            on_tf_bar=self._on_tf_bar, on_quote_1m=self._on_quote_1m,
        )
        # 1s chart candle stream (independent of the model/broker; only when emit_chart is connected).
        if self._emit_chart is not None:
            try:
                await self.hub.register_chart(symbol=self.symbol, on_candle=self._on_chart_candle)
            except Exception as exc:
                logger.warning("Chart register error (%s): %s", self.session_id, exc)

        self._running = True
        # The duration budget counts from the original DB started_at (it is not reset on restart/resume).
        self.started_at_ms = self._session_started_at_ms or int(time.time() * 1000)
        self._hb_task = asyncio.create_task(self._heartbeat_loop(), name=f"live-hb-{self.session_id}")
        if self.max_duration_seconds and self.max_duration_seconds > 0:
            self._duration_task = asyncio.create_task(
                self._duration_watchdog(), name=f"live-dur-{self.session_id}"
            )
        # Initial KPIs: equity and the last bar should not stay empty until the first live bar (the next
        # tf close) arrives. equity = the wallet's starting balance; last bar = the last CLOSED bar of the
        # current tf (now_ms - tf; e.g. 04:55 at 05:03).
        initial_equity: Optional[float] = None
        if self.paper_runner is not None and getattr(self.paper_runner, "wallet", None) is not None:
            try:
                initial_equity = float(getattr(self.paper_runner.wallet, "equity", 0.0))
            except (TypeError, ValueError):
                initial_equity = None
        initial_last_bar_ms = int(now_ms - self.timeframe_ms)
        await self._emit(type="session_started", status="live_running",
                         message=f"Live session started: {self.symbol} {self.timeframe}",
                         payload={
                             "symbol": self.symbol, "timeframe": self.timeframe,
                             "max_duration_seconds": self.max_duration_seconds,
                             "started_at_ms": self.started_at_ms,
                             "equity": initial_equity,
                             "bar_open_ms": initial_last_bar_ms,
                         })

    async def _duration_watchdog(self) -> None:
        """Triggers an automatic stop when the subscription duration runs out (the manager finalizes and persists)."""
        budget = int(self.max_duration_seconds or 0)
        if budget <= 0:
            return
        deadline = (self.started_at_ms or int(time.time() * 1000)) + budget * 1000
        try:
            while self._running:
                remaining_ms = deadline - int(time.time() * 1000)
                if remaining_ms <= 0:
                    break
                await asyncio.sleep(min(max(remaining_ms / 1000.0, 1.0), 30.0))
            if not self._running:
                return
            logger.info("Live session time limit reached, auto-stopping: %s", self.session_id)
            await self._emit(
                type="duration_limit_reached", status="stopping",
                message="Subscription time limit reached, closing the session",
                payload={"max_duration_seconds": budget},
            )
            if self._on_auto_stop is not None:
                await self._on_auto_stop("duration_limit")
        except asyncio.CancelledError:
            return
        except Exception as exc:
            logger.warning("Duration watchdog error (%s): %s", self.session_id, exc)

    async def _warmup(self, bar_ring, quote_ring, now_ms: int, max_lookback: int) -> None:
        need = max(int(max_lookback), 1)
        warm = False
        source = "none"
        # For price-based models (RSI/MACD/Bollinger...) fill instantly from REST klines ->
        # no ~70 min wait. Skip this for rich models (vwap/taker_imbalance/metrics/markprice).
        price_only = live_warmup.is_price_only_warmable(self.required_groups, self.required_fields)
        if price_only:
            try:
                n = await live_warmup.warmup_bar_ring_from_rest_klines(
                    feed=self.hub.feed, ring=bar_ring, symbol=self.symbol,
                    timeframe=self.timeframe, timeframe_ms=self.timeframe_ms,
                    end_ms=now_ms, max_lookback=max_lookback,
                )
                if n >= need:
                    warm = True
                    source = "rest_klines"
            except Exception as exc:
                logger.warning("REST klines bar warm-up failed: %s", exc)

        # If REST did not fill it (or for rich models): try parquet.
        if not warm:
            try:
                n = live_warmup.warmup_bar_ring(
                    runner=self.runner, ring=bar_ring, symbol=self.symbol,
                    timeframe_ms=self.timeframe_ms, end_ms=now_ms,
                    max_lookback=max_lookback, required_groups=self.required_groups,
                )
                if n >= need:
                    warm = True
                    source = "parquet"
            except Exception as exc:
                logger.warning("Parquet bar warm-up failed (will warm up with live bars): %s", exc)

        # The broker quote ring (1m OHLCV) is always filled from REST.
        try:
            await live_warmup.warmup_quote_ring_from_rest(
                feed=self.hub.feed, quote_ring=quote_ring, symbol=self.symbol,
                limit=min(max_lookback * (self.timeframe_ms // 60_000) + 120, 1000), end_ms=now_ms,
            )
            if self.paper_runner is not None and len(quote_ring) > 0:
                self.paper_runner.append_quote_bar(quote_ring.frame())
        except Exception as exc:
            logger.warning("Quote warm-up failed: %s", exc)

        await self._emit(
            type="warmup_completed", status="live_running",
            message="Warm-up completed" if warm else "Warm-up: will warm up with live bars",
            payload={"bars": len(bar_ring), "warm": warm, "source": source, "price_only": price_only},
        )

    async def finalize(self, *, stop_reason: str = "manual") -> Optional[Dict[str, Any]]:
        """Produces the FULL performance summary + artifacts when the session ends (backtest counterpart).

        Flushes the broker's parquet files, computes the equity analysis, writes json under
        results/ and returns the payload to be written to the DB. Idempotent (runs once).
        Open positions are NOT force-closed (live force_close_on_stop=False) -> the metrics
        reflect the realized closed trades.
        """
        if self._finalized:
            return None
        self._finalized = True
        self.stop_reason = str(stop_reason or "manual")
        if self.paper_runner is None or self.live_dir is None:
            return None
        try:
            await self.paper_runner.finalize()  # parquet flush
        except Exception as exc:
            logger.warning("Broker finalize/flush error (%s): %s", self.session_id, exc)
        try:
            stats = self.paper_runner.get_stats()
        except Exception as exc:
            logger.warning("Broker get_stats error (%s): %s", self.session_id, exc)
            return None
        stopped_ms = int(time.time() * 1000)
        duration_seconds = (
            int((stopped_ms - self.started_at_ms) / 1000) if self.started_at_ms else 0
        )
        session_dir = str(stats.get("session_dir") or (self.live_dir / "paperbroker"))
        results_dir = str(self.live_dir / "results")
        try:
            payload = live_results.finalize_live_results(
                session_dir=session_dir, results_dir=results_dir, stats=stats,
                symbol=self.symbol, timeframe=self.timeframe,
                started_at_ms=self.started_at_ms, stopped_at_ms=stopped_ms,
                duration_seconds=duration_seconds, stop_reason=self.stop_reason,
                artifact_root_path=str(self.live_dir),
            )
        except Exception as exc:
            logger.warning("Building the live results failed (%s): %s", self.session_id, exc)
            return None
        await self._emit(
            type="results_saved", status="stopping",
            message="Performance summary saved",
            payload={
                "headline": payload.get("headline", {}),
                "duration_seconds": duration_seconds,
                "stop_reason": self.stop_reason,
                "results_dir": results_dir,
            },
        )
        return payload

    async def stop(self) -> None:
        self._running = False
        if self._duration_task is not None:
            self._duration_task.cancel()
            await asyncio.gather(self._duration_task, return_exceptions=True)
            self._duration_task = None
        if self._hb_task is not None:
            self._hb_task.cancel()
            await asyncio.gather(self._hb_task, return_exceptions=True)
            self._hb_task = None
        try:
            if self.forward is not None:
                await self.hub.unregister(
                    symbol=self.symbol, timeframe_ms=self.timeframe_ms,
                    required_groups=self.required_groups,
                    on_tf_bar=self._on_tf_bar, on_quote_1m=self._on_quote_1m,
                )
        except Exception:
            pass
        if self._emit_chart is not None:
            try:
                await self.hub.unregister_chart(symbol=self.symbol, on_candle=self._on_chart_candle)
            except Exception:
                pass
        if self.paper_runner is not None:
            await self.paper_runner.stop()
        await self._emit(type="stopped", status="stopped", message="Live session stopped",
                         payload={"stop_reason": self.stop_reason or "manual"})

    async def set_paused(self, paused: bool) -> None:
        self.paused = bool(paused)
        if paused:
            await self._emit(type="paused", status="live_paused", message="Paused", payload={})
        else:
            await self._emit(type="resumed", status="live_running", message="Resumed", payload={})

    # -- hub fan-out callbacks --------------------------------------------

    async def _on_quote_1m(self, frame) -> None:
        if self.forward is not None:
            await self.forward.on_quote_1m(frame)

    async def _on_chart_candle(self, candle: Dict[str, Any]) -> None:
        """Forwards a 1s candle from the hub to the chart channel (best-effort; the model/broker are unaffected)."""
        if self._emit_chart is not None:
            await self._emit_chart(candle)

    async def _on_tf_bar(self, bar_open_ms: int, group_rows: Dict[str, Any]) -> None:
        if self.paused or self.forward is None:
            return
        try:
            result = await self.forward.on_tf_bar(timestamp=int(bar_open_ms), group_rows=group_rows)
        except Exception as exc:
            logger.warning("Forward bar processing error (%s): %s", self.session_id, exc)
            return
        await self._emit_new_trades()
        # Publish equity on EVERY bar (even without trades). The frontend reads it from the polling
        # timeline, so the "Equity" card is filled without SSE and without trades.
        equity: Optional[float] = None
        if self.paper_runner is not None and getattr(self.paper_runner, "wallet", None) is not None:
            try:
                equity = float(getattr(self.paper_runner.wallet, "equity", 0.0))
            except (TypeError, ValueError):
                equity = None
        await self._emit(
            type="bar_processed", status="live_running",
            message=f"bar {bar_open_ms}",
            payload={"bar_open_ms": int(bar_open_ms), "status": result.get("status"), "equity": equity},
        )

    async def _emit_new_trades(self) -> None:
        """Publishes the PaperBroker's newly OPENED (trade_opened) and closed (trade_closed) trades.

        trade_opened is needed to show the entry marker of an OPEN position on the live chart before it
        closes (the broker only produces trade_closed on close). Additive; it does not write a trade_row
        to the DB (timeline event only)."""
        if self.paper_runner is None:
            return
        # Newly opened positions -> trade_opened (live entry marker).
        for tid, pos in list(getattr(self.paper_runner, "positions", {}).items()):
            trade_id = str(getattr(pos, "trade_id", "") or tid)
            if trade_id in self._opened_seen:
                continue
            self._opened_seen.add(trade_id)
            side_int = int(getattr(pos, "side", 0) or 0)
            await self._emit(
                type="trade_opened", status="live_running", message="trade opened",
                payload={
                    "trade_id": trade_id,
                    "entry_ts": int(getattr(pos, "entry_ts", 0) or 0),
                    "entry_price": float(getattr(pos, "entry_price", 0.0) or 0.0),
                    "side": "long" if side_int > 0 else "short",
                    "entry_reason_code": str(getattr(pos, "entry_reason_code", "") or ""),
                },
            )
        records = list(self.paper_runner.trades_closed_records)
        new = records[self._trade_cursor:]
        self._trade_cursor = len(records)
        for rec in new:
            await self._emit(type="trade_closed", status="live_running",
                             message="trade closed", payload=dict(rec))
        if new and self.paper_runner.wallet is not None:
            await self._emit(
                type="equity_snapshot", status="live_running", message="equity",
                payload={"equity": float(getattr(self.paper_runner.wallet, "equity", 0.0))},
            )

    async def _heartbeat_loop(self) -> None:
        while self._running:
            try:
                await self._heartbeat()
            except Exception as exc:
                logger.warning("Heartbeat error (%s): %s", self.session_id, exc)
            await asyncio.sleep(self._heartbeat_interval)


def _now_ms_aligned(timeframe_ms: int) -> int:
    now = int(time.time() * 1000)
    return (now // int(timeframe_ms)) * int(timeframe_ms)


def _resolve_model_artifact_dir(raw: str) -> str:
    """Resolves the trained model directory. If the given path does not contain feature_manifest.json,
    it finds the single subdirectory under 'models/' that contains a manifest (the trained model_id may
    differ from the saved_models id in the run config)."""
    p = Path(str(raw or "").strip())
    if (p / "feature_manifest.json").is_file():
        return str(p)
    models_dir = p.parent if p.name and p.parent.name == "models" else (p if p.name == "models" else p.parent)
    try:
        if models_dir.is_dir():
            candidates = [d for d in models_dir.iterdir() if d.is_dir() and (d / "feature_manifest.json").is_file()]
            if len(candidates) == 1:
                return str(candidates[0])
    except Exception:
        pass
    return str(p)
