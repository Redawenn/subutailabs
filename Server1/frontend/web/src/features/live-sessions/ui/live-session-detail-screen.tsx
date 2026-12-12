"use client";

import { ArrowLeft, Clock, Pause, Play, Radio, Square, Wifi, WifiOff } from "lucide-react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect, useState } from "react";
import { formatRelativeTime } from "@/entities/run/status-utils";
import { useAuthedApi } from "@/shared/lib/use-authed-api";
import { PageHeader } from "@/shared/ui/page-header";
import { TableCard } from "@/shared/ui/table-card";
import { useLiveSessionDetail } from "../hooks/use-live-session-detail";
import { LiveSessionChart } from "./live-session-chart";

const ACTIVE = ["starting", "live_running", "live_paused"];

function formatDuration(totalSeconds: number): string {
  const sec = Math.max(0, Math.floor(totalSeconds));
  const h = Math.floor(sec / 3600);
  const m = Math.floor((sec % 3600) / 60);
  const s = sec % 60;
  if (h > 0) return `${h}sa ${m}dk`;
  if (m > 0) return `${m}dk ${s}sn`;
  return `${s}sn`;
}

function fmtNum(value: number | null | undefined, digits = 2): string {
  return value !== null && value !== undefined && Number.isFinite(value) ? value.toFixed(digits) : "-";
}

// Heartbeat age: second-based (live "X s ago"). nowMs is fed by a 1s tick;
// the heartbeat is written to the DB every ~20s and the counter returns to ~0 as polling refreshes.
function formatAge(iso: string, nowMs: number): string {
  const t = Date.parse(iso);
  if (!Number.isFinite(t)) return "-";
  const sec = Math.max(0, Math.floor((nowMs - t) / 1000));
  if (sec < 60) return `${sec}s ago`;
  if (sec < 3600) return `${Math.floor(sec / 60)}m ${sec % 60}s ago`;
  return `${Math.floor(sec / 3600)}h ${Math.floor((sec % 3600) / 60)}m ago`;
}

export function LiveSessionDetailScreen() {
  const params = useParams<{ sessionId: string }>();
  const sessionId = Array.isArray(params?.sessionId) ? params.sessionId[0] : params?.sessionId || "";
  const { authedFetch, isLoaded, isSignedIn } = useAuthedApi();
  const data = useLiveSessionDetail({ sessionId, authedFetch, isLoaded, isSignedIn });
  const s = data.session;
  const connected = data.connStatus === "connected";
  const canControl = s ? ACTIVE.includes(String(s.status).toLowerCase()) : false;

  // 1s tick: show the remaining-time countdown live.
  const [nowMs, setNowMs] = useState(() => Date.now());
  useEffect(() => {
    if (!data.sessionActive) return;
    const id = setInterval(() => setNowMs(Date.now()), 1000);
    return () => clearInterval(id);
  }, [data.sessionActive]);

  const remainingSeconds =
    data.sessionActive && data.maxDurationSeconds && data.startedAtMs
      ? Math.max(0, data.maxDurationSeconds - (nowMs - data.startedAtMs) / 1000)
      : null;
  const result = data.result;

  return (
    <section className="app-page">
      <PageHeader
        title={s ? `${s.session_name}` : "Live session"}
        description={s ? `${s.symbol} ${s.timeframe} — ${s.status}` : ""}
      />

      <div className="card muted">Live is in <strong>beta</strong>; there may be delays or glitches in some cases.</div>

      {s ? (
        <div className="card muted" style={{ display: "flex", gap: 16, flexWrap: "wrap", alignItems: "center" }}>
          <span>Live ID: <strong>{s.session_id}</strong></span>
          {s.source_run_id ? (
            <span>
              Source run:{" "}
              <Link href={`/runs/${s.source_run_id}`}>
                <strong>{s.source_run_id.slice(0, 8)}</strong>
              </Link>
            </span>
          ) : null}
        </div>
      ) : null}

      {data.warmupActive ? (
        <div className="card muted">
          ⏳ Warming up — collecting enough history for the first prediction. This may take a few minutes if the data is not up to date.
        </div>
      ) : null}

      {data.maxDurationSeconds && data.sessionActive ? (
        <div className="card muted">
          <Clock size={14} /> Depending on your subscription, this session runs for at most{" "}
          <strong>{formatDuration(data.maxDurationSeconds)}</strong>; it stops automatically when the time is up and
          the results are saved.
          {remainingSeconds !== null ? <> Remaining: <strong>{formatDuration(remainingSeconds)}</strong></> : null}
        </div>
      ) : null}

      {s?.status === "stopped" && s?.stop_reason === "duration_limit" ? (
        <div className="card muted">⏱️ This session was stopped automatically because it reached the subscription time limit.</div>
      ) : null}

      <div className="card toolbar">
        <Link className="button" href="/live">
          <ArrowLeft size={16} /> Live
        </Link>
        <span className={`badge badge--${connected ? "green" : "muted"}`}>
          {connected ? <Wifi size={14} /> : <WifiOff size={14} />} {data.connStatus}
        </span>
        {s?.status === "live_running" ? <span className="badge badge--green"><Radio size={12} className="pulse" /> live</span> : null}
        <div style={{ flex: 1 }} />
        <button type="button" className="button" disabled={!canControl || data.controlPending} onClick={() => (s?.status === "live_paused" ? data.resumeLive() : data.pauseLive())}>
          {s?.status === "live_paused" ? <><Play size={16} /> Resume</> : <><Pause size={16} /> Pause</>}
        </button>
        <button type="button" className="button danger" disabled={!canControl || data.controlPending} onClick={() => data.stopLive()}>
          <Square size={16} /> Stop
        </button>
      </div>

      <div className="kpi-grid">
        <div className="card">
          <div className="muted">Equity</div>
          <strong>{data.latestEquity !== null ? data.latestEquity.toFixed(2) : "-"}</strong>
        </div>
        <div className="card">
          <div className="muted">Last bar</div>
          <strong>{data.lastBarMs ? new Date(data.lastBarMs).toISOString().replace("T", " ").slice(0, 19) : "-"}</strong>
        </div>
        <div className="card">
          <div className="muted">Heartbeat</div>
          <strong>{s?.last_heartbeat_at ? formatAge(s.last_heartbeat_at, nowMs) : "-"}</strong>
        </div>
        <div className="card">
          <div className="muted">Trades</div>
          <strong>{data.trades.length}</strong>
        </div>
        {remainingSeconds !== null ? (
          <div className="card">
            <div className="muted">Time remaining</div>
            <strong>{formatDuration(remainingSeconds)}</strong>
          </div>
        ) : null}
      </div>

      {data.sessionActive ? (
        <LiveSessionChart
          sessionId={sessionId}
          authedFetch={authedFetch}
          isLoaded={isLoaded}
          isSignedIn={isSignedIn}
          active={data.sessionActive}
          trades={data.trades}
          timeline={data.timeline}
          defaultTf={s?.timeframe ?? "1m"}
        />
      ) : null}

      {result ? (
        <div className="card">
          <div className="toolbar" style={{ marginBottom: 8 }}>
            <strong>Performance summary</strong>
            <span className="badge badge--muted">
              {result.stop_reason === "duration_limit" ? "duration limit" : result.stop_reason || "stopped"}
            </span>
            <span className="muted">Duration: {formatDuration(result.duration_seconds)}</span>
          </div>
          <div className="kpi-grid">
            <div className="card"><div className="muted">Trade</div><strong>{result.trade_count}</strong></div>
            <div className="card"><div className="muted">Win rate</div><strong>{fmtNum(result.win_rate_pct, 1)}%</strong></div>
            <div className="card"><div className="muted">Net PnL</div><strong>{fmtNum(result.net_pnl_quote)}</strong></div>
            <div className="card"><div className="muted">Total return</div><strong>{fmtNum(result.total_return_pct, 2)}%</strong></div>
            <div className="card"><div className="muted">Sharpe</div><strong>{fmtNum(result.sharpe)}</strong></div>
            <div className="card"><div className="muted">Sortino</div><strong>{fmtNum(result.sortino)}</strong></div>
            <div className="card"><div className="muted">Max DD (bps)</div><strong>{fmtNum(result.max_drawdown_bps, 1)}</strong></div>
            <div className="card"><div className="muted">Avg net (bps)</div><strong>{fmtNum(result.avg_net_bps, 1)}</strong></div>
            <div className="card"><div className="muted">Final equity</div><strong>{fmtNum(result.final_equity)}</strong></div>
          </div>
        </div>
      ) : null}

      <TableCard footer={<span className="muted">Last 100 trades</span>}>
        <table>
          <thead>
            <tr>
              <th>Trade</th>
              <th>Side</th>
              <th>Entry</th>
              <th>Exit</th>
              <th>Net bps</th>
              <th>Status</th>
            </tr>
          </thead>
          <tbody>
            {data.trades.map((t) => (
              <tr key={t.trade_id}>
                <td className="muted">{t.trade_id.slice(0, 8)}</td>
                <td>{t.side}</td>
                <td>{t.entry_price.toFixed(2)}</td>
                <td>{t.exit_price !== null && t.exit_price !== undefined ? t.exit_price.toFixed(2) : "-"}</td>
                <td className={Number(t.net_bps) > 0 ? "run-result run-result--positive" : Number(t.net_bps) < 0 ? "run-result run-result--negative" : ""}>
                  {t.net_bps !== null && t.net_bps !== undefined ? t.net_bps.toFixed(1) : "-"}
                </td>
                <td>{t.status}</td>
              </tr>
            ))}
            {data.trades.length === 0 ? (
              <tr>
                <td colSpan={6} className="muted">No trades yet.</td>
              </tr>
            ) : null}
          </tbody>
        </table>
      </TableCard>

      <TableCard footer={<span className="muted">Event timeline</span>}>
        <table>
          <thead>
            <tr>
              <th>#</th>
              <th>Type</th>
              <th>Status</th>
              <th>Message</th>
              <th>Time</th>
            </tr>
          </thead>
          <tbody>
            {[...data.timeline].reverse().slice(0, 100).map((e) => (
              <tr key={e.event_id}>
                <td className="muted">{e.event_sequence}</td>
                <td>{e.type}</td>
                <td>{e.status}</td>
                <td className="muted">{e.message}</td>
                <td className="muted">{e.created_at ? `${formatRelativeTime(e.created_at)} ago` : "-"}</td>
              </tr>
            ))}
            {data.timeline.length === 0 ? (
              <tr>
                <td colSpan={5} className="muted">No events.</td>
              </tr>
            ) : null}
          </tbody>
        </table>
      </TableCard>
    </section>
  );
}
