"use client";

import { Activity, Play, Radio } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { formatRelativeTime } from "@/entities/run/status-utils";
import { useAuthedApi } from "@/shared/lib/use-authed-api";
import { KpiCard } from "@/shared/ui/kpi-card";
import { PageHeader } from "@/shared/ui/page-header";
import { RowActionsMenu } from "@/shared/ui/row-actions-menu";
import { TableCard } from "@/shared/ui/table-card";
import { useLiveSessionsData } from "../hooks/use-live-sessions-data";

const ACTIVE = ["starting", "live_running", "live_paused"];

function LiveStatusBadge(props: { status: string }) {
  const s = String(props.status || "").toLowerCase();
  const tone =
    s === "live_running" ? "green" : s === "error" ? "red" : s === "live_paused" ? "amber" : "muted";
  const pulse = s === "live_running";
  return (
    <span className={`badge badge--${tone}`}>
      {pulse ? <Radio size={12} className="pulse" /> : null} {props.status}
    </span>
  );
}

export function LiveSessionsScreen() {
  const { authedFetch, isLoaded, isSignedIn } = useAuthedApi();
  const data = useLiveSessionsData({ authedFetch, isLoaded, isSignedIn });
  const [selectedRun, setSelectedRun] = useState("");

  const canControl = (status: string) => ACTIVE.includes(String(status).toLowerCase());

  return (
    <section className="app-page">
      <PageHeader
        title="Live"
        description="Forward paper trading on live data. Start it from a completed run."
      />

      <div className="card muted">
        Live is in <strong>beta</strong>; there may be delays or glitches in some cases. Sessions
        run for as long as your subscription allows; they stop automatically when the time is up and the performance results are saved.
      </div>

      <div className="kpi-grid">
        <KpiCard icon={<Activity />} label="Active" value={data.activeCount} tone="green" />
        <KpiCard icon={<Radio />} label="Total" value={data.sessions.length} tone="purple" />
      </div>

      {!data.isLoaded ? <p className="muted">Auth loading...</p> : null}
      {data.isLoaded && !data.isSignedIn ? <p className="muted">Sign in required.</p> : null}
      {data.errorText ? <div className="card muted">{data.errorText}</div> : null}
      {data.message ? <div className="card muted">{data.message}</div> : null}

      <div className="card toolbar toolbar--with-action">
        <select value={selectedRun} onChange={(e) => setSelectedRun(e.target.value)} style={{ minWidth: 280 }}>
          <option value="">Select a completed run (model)...</option>
          {data.completedRuns.map((run) => (
            <option key={run.run_id} value={run.run_id}>
              {run.run_name} — {run.symbol} {run.timeframe}
            </option>
          ))}
        </select>
        <button
          type="button"
          className="button primary toolbar__action"
          disabled={!selectedRun || data.startPending}
          onClick={() => selectedRun && data.startLive(selectedRun)}
        >
          <Play size={18} /> Start Live
        </button>
      </div>

      <TableCard>
        <table>
          <thead>
            <tr>
              <th>Session</th>
              <th>Symbol</th>
              <th>TF</th>
              <th>Status</th>
              <th>Heartbeat</th>
              <th>Started</th>
              <th>Action</th>
            </tr>
          </thead>
          <tbody>
            {data.sessions.map((s) => (
              <tr key={s.session_id}>
                <td>
                  <Link href={`/live/${s.session_id}`}>
                    <strong>{s.session_name}</strong>
                  </Link>
                  <div className="muted" style={{ fontSize: "0.75rem" }}>{s.session_id.slice(0, 8)}</div>
                </td>
                <td>
                  <strong>{s.symbol}</strong>
                </td>
                <td>{s.timeframe}</td>
                <td>
                  <LiveStatusBadge status={s.status} />
                </td>
                <td className="muted">{s.last_heartbeat_at ? `${formatRelativeTime(s.last_heartbeat_at)} ago` : "-"}</td>
                <td className="muted">{s.started_at ? `${formatRelativeTime(s.started_at)} ago` : "-"}</td>
                <td>
                  <RowActionsMenu
                    actions={[
                      { label: "Open", href: `/live/${s.session_id}` },
                      {
                        label: s.status === "live_paused" ? "Resume" : "Pause",
                        onSelect: () =>
                          s.status === "live_paused" ? data.resumeLive(s.session_id) : data.pauseLive(s.session_id),
                        disabled: !canControl(s.status)
                      },
                      { label: "Stop", onSelect: () => data.stopLive(s.session_id), disabled: !canControl(s.status), danger: true }
                    ]}
                  />
                </td>
              </tr>
            ))}
            {data.sessions.length === 0 && !data.sessionsQuery.isLoading ? (
              <tr>
                <td colSpan={7} className="muted">
                  No live sessions yet. Select a completed run and start one.
                </td>
              </tr>
            ) : null}
          </tbody>
        </table>
      </TableCard>
    </section>
  );
}
