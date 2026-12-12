import { useMemo, useState } from "react";
import { type RunEvent } from "@/shared/lib/schemas";

type TimelinePanelProps = {
  timeline: RunEvent[];
  runtimeDuration?: string;
  runId?: string;
};

function formatUtcTimestamp(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.valueOf())) return value;
  const y = date.getUTCFullYear();
  const m = String(date.getUTCMonth() + 1).padStart(2, "0");
  const d = String(date.getUTCDate()).padStart(2, "0");
  const hh = String(date.getUTCHours()).padStart(2, "0");
  const mm = String(date.getUTCMinutes()).padStart(2, "0");
  const ss = String(date.getUTCSeconds()).padStart(2, "0");
  return `${y}-${m}-${d} ${hh}:${mm}:${ss}`;
}

export function TimelinePanel({ timeline, runtimeDuration, runId }: TimelinePanelProps) {
  const [search, setSearch] = useState("");
  const [stage, setStage] = useState("all");
  const [severity, setSeverity] = useState<"all" | "errors" | "non_errors">("all");

  const recent = [...timeline].reverse();
  const stageOptions = useMemo(() => {
    const set = new Set<string>();
    for (const event of recent) {
      const value = String(event.step || "").trim();
      if (value) set.add(value);
    }
    return ["all", ...Array.from(set)];
  }, [recent]);

  const filtered = useMemo(() => {
    const q = search.trim().toLowerCase();
    return recent.filter((event) => {
      if (stage !== "all" && String(event.step || "-") !== stage) return false;
      const status = String(event.status || "").toLowerCase();
      const isError = status === "failed" || status === "canceled" || Boolean(event.error_code) || Boolean(event.error_message);
      if (severity === "errors" && !isError) return false;
      if (severity === "non_errors" && isError) return false;
      if (!q) return true;
      const haystack = `${event.step || ""} ${event.status || ""} ${event.message || ""}`.toLowerCase();
      return haystack.includes(q);
    });
  }, [recent, search, stage, severity]);

  const kpis = useMemo(() => {
    let errorCount = 0;
    let warningCount = 0;
    let successCount = 0;
    let infoCount = 0;
    for (const event of timeline) {
      const status = String(event.status || "").toLowerCase();
      const eventType = String(event.event_type || "").toLowerCase();
      const message = String(event.message || "").toLowerCase();
      const isError = status === "failed" || status === "canceled" || Boolean(event.error_code) || Boolean(event.error_message);
      const isWarning = !isError && (eventType.includes("warn") || message.includes("warn"));
      const isSuccess = !isError && !isWarning && status === "completed";
      if (isError) {
        errorCount += 1;
      } else if (isWarning) {
        warningCount += 1;
      } else if (isSuccess) {
        successCount += 1;
      } else {
        infoCount += 1;
      }
    }
    return {
      total: timeline.length,
      errorCount,
      warningCount,
      successCount,
      infoCount,
    };
  }, [timeline]);

  const stageSummary = useMemo(() => {
    const counts = new Map<string, number>();
    for (const event of filtered) {
      const key = String(event.step || "-");
      counts.set(key, (counts.get(key) || 0) + 1);
    }
    const total = filtered.length;
    return Array.from(counts.entries())
      .map(([name, count]) => ({
        name,
        count,
        pct: total > 0 ? (count / total) * 100 : 0,
      }))
      .sort((a, b) => b.count - a.count);
  }, [filtered]);

  const downloadLogs = () => {
    const rows = [...timeline]
      .sort((a, b) => {
        const left = Date.parse(String(a.created_at || ""));
        const right = Date.parse(String(b.created_at || ""));
        if (!Number.isFinite(left) && !Number.isFinite(right)) return a.id - b.id;
        if (!Number.isFinite(left)) return -1;
        if (!Number.isFinite(right)) return 1;
        return left - right;
      })
      .map((event) => {
        const ts = formatUtcTimestamp(String(event.created_at || ""));
        const stageLabel = String(event.step || "-");
        const statusLabel = String(event.status || "-");
        const message = String(event.message || "");
        return `${ts} UTC | stage=${stageLabel} | status=${statusLabel} | ${message}`;
      })
      .join("\n");
    const blob = new Blob([rows], { type: "text/plain;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const anchor = document.createElement("a");
    anchor.href = url;
    const safeRunId = String(runId || "run").trim() || "run";
    anchor.download = `${safeRunId}.log`;
    document.body.appendChild(anchor);
    anchor.click();
    anchor.remove();
    URL.revokeObjectURL(url);
  };

  return (
    <div className="dashboard-stack">
      <div className="kpi-grid">
        <article className="kpi-card"><div><span className="muted">Total Events</span><strong className="kpi-value">{kpis.total}</strong></div></article>
        <article className="kpi-card"><div><span className="muted">Error</span><strong className="kpi-value">{kpis.errorCount}</strong></div></article>
        <article className="kpi-card"><div><span className="muted">Info</span><strong className="kpi-value">{kpis.infoCount}</strong></div></article>
        <article className="kpi-card"><div><span className="muted">Success</span><strong className="kpi-value">{kpis.successCount}</strong></div></article>
        <article className="kpi-card"><div><span className="muted">Warning</span><strong className="kpi-value">{kpis.warningCount}</strong></div></article>
        <article className="kpi-card"><div><span className="muted">Runtime</span><strong className="kpi-value">{runtimeDuration && runtimeDuration !== "-" ? runtimeDuration : "-"}</strong></div></article>
      </div>

      <div style={{ display: "grid", gridTemplateColumns: "1.8fr 1fr", gap: 12 }}>
        <div className="card">
          <div style={{ display: "grid", gridTemplateColumns: "1.6fr 1fr 1fr", gap: 10 }}>
            <input
              type="text"
              value={search}
              placeholder="Search logs"
              onChange={(event) => setSearch(event.target.value)}
            />
            <select value={stage} onChange={(event) => setStage(event.target.value)}>
              {stageOptions.map((option) => (
                <option key={option} value={option}>{option === "all" ? "All stages" : option}</option>
              ))}
            </select>
            <select value={severity} onChange={(event) => setSeverity(event.target.value as "all" | "errors" | "non_errors")}>
              <option value="all">All severities</option>
              <option value="errors">Errors only</option>
              <option value="non_errors">Non-errors</option>
            </select>
          </div>
        </div>
        <div className="card" style={{ display: "flex", alignItems: "center", justifyContent: "flex-end" }}>
          <button type="button" className="button secondary" onClick={downloadLogs}>Download Logs</button>
        </div>
      </div>

      <div style={{ display: "grid", gridTemplateColumns: "1.8fr 1fr", gap: 12 }}>
        <div className="table-wrap card">
          <table>
            <thead>
              <tr>
                <th>Time (UTC)</th>
                <th>Stage</th>
                <th>Status</th>
                <th>Message</th>
              </tr>
            </thead>
            <tbody>
              {filtered.map((event) => (
                <tr key={event.id}>
                  <td>{formatUtcTimestamp(event.created_at)}</td>
                  <td>{event.step || "-"}</td>
                  <td>{event.status}</td>
                  <td>{event.message}</td>
                </tr>
              ))}
              {filtered.length === 0 ? (
                <tr>
                  <td colSpan={4} className="muted">No matching log entries.</td>
                </tr>
              ) : null}
            </tbody>
          </table>
        </div>
        <article className="card">
          <h4>Log Summary</h4>
          <table>
            <thead>
              <tr>
                <th>Stage</th>
                <th>Events</th>
                <th>%</th>
              </tr>
            </thead>
            <tbody>
              {stageSummary.map((row) => (
                <tr key={row.name}>
                  <td>{row.name}</td>
                  <td>{row.count}</td>
                  <td>{row.pct.toFixed(1)}%</td>
                </tr>
              ))}
              {stageSummary.length === 0 ? (
                <tr>
                  <td colSpan={3} className="muted">No summary data.</td>
                </tr>
              ) : null}
            </tbody>
          </table>
        </article>
      </div>
    </div>
  );
}
