import { useMemo, useState } from "react";
import { type ArtifactPreview } from "@/shared/lib/schemas";
import { SignalsTimelineChart } from "./signals-timeline-chart";

type SignalsPanelProps = {
  signalsPreview: ArtifactPreview | null;
  signalsPreviewError: string;
  signalsPreviewLoading: boolean;
  selectedSignalsArtifactKey: string;
};

type SignalRowViewModel = {
  timestamp: string;
  timestampMs: number | null;
  prediction: number | null;
  target: number | null;
  estCost: number | null;
  expectedNet: number | null;
  action: number | null;
  actionLabel: "Long" | "Short" | "Flat" | "Unknown";
  price: number | null;
};

function asNumber(value: unknown): number | null {
  const num = Number(value);
  return Number.isFinite(num) ? num : null;
}

function parseTimestamp(value: unknown): { label: string; ms: number | null } {
  if (typeof value === "number" && Number.isFinite(value)) {
    const ms = value > 1_000_000_000_000 ? value : value * 1000;
    const d = new Date(ms);
    return Number.isNaN(d.valueOf()) ? { label: String(value), ms: null } : { label: d.toISOString(), ms };
  }
  if (typeof value === "string" && value.trim()) {
    const asNum = Number(value);
    if (Number.isFinite(asNum)) return parseTimestamp(asNum);
    const d = new Date(value);
    return Number.isNaN(d.valueOf()) ? { label: value, ms: null } : { label: d.toISOString(), ms: d.getTime() };
  }
  return { label: "-", ms: null };
}

function pickNumber(row: Record<string, unknown>, keys: string[]): number | null {
  for (const key of keys) {
    if (key in row) {
      const parsed = asNumber(row[key]);
      if (parsed !== null) return parsed;
    }
  }
  return null;
}

function pickTimestamp(row: Record<string, unknown>): { label: string; ms: number | null } {
  const keys = ["timestamp", "ts", "event_ts", "datetime", "time", "date"];
  for (const key of keys) {
    if (key in row) return parseTimestamp(row[key]);
  }
  return { label: "-", ms: null };
}

function toActionLabel(action: number | null): "Long" | "Short" | "Flat" | "Unknown" {
  if (action === null) return "Unknown";
  if (action > 0) return "Long";
  if (action < 0) return "Short";
  return "Flat";
}

function formatNum(value: number | null, digits = 3): string {
  if (value === null) return "-";
  return value.toFixed(digits);
}

function formatMean(values: Array<number | null>, digits = 3): string {
  const nums = values.filter((v): v is number => v !== null);
  if (!nums.length) return "-";
  const mean = nums.reduce((acc, item) => acc + item, 0) / nums.length;
  return mean.toFixed(digits);
}

function quantiles(values: Array<number | null>) {
  const nums = values.filter((v): v is number => v !== null).sort((a, b) => a - b);
  if (!nums.length) return null;
  const at = (p: number) => {
    const idx = Math.min(nums.length - 1, Math.max(0, Math.round((nums.length - 1) * p)));
    return nums[idx];
  };
  return { p10: at(0.1), p50: at(0.5), p90: at(0.9) };
}

function formatUtc(value: string) {
  const d = new Date(value);
  if (Number.isNaN(d.valueOf())) return value;
  return d.toLocaleString("en-US", {
    year: "numeric",
    month: "short",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hour12: false,
    timeZone: "UTC"
  });
}

export function SignalsPanel(props: SignalsPanelProps) {
  const [query, setQuery] = useState("");
  const [actionFilter, setActionFilter] = useState<"all" | "long" | "short" | "flat">("all");
  const [pageIndex, setPageIndex] = useState(0);
  const pageSize = 8;

  const rows = useMemo<SignalRowViewModel[]>(() => {
    if (!props.signalsPreview) return [];
    return props.signalsPreview.rows.map((raw) => {
      const row = raw as Record<string, unknown>;
      const timestamp = pickTimestamp(row);
      const prediction = pickNumber(row, [
        "pred_ret_bps_oof",
        "expected_return_bps_oof",
        "predicted_return_bps",
        "prediction",
        "predicted_class"
      ]);
      const target = pickNumber(row, ["y_true_bps", "y_true_class", "target"]);
      const estCost = pickNumber(row, ["est_cost_bps", "fee_bps", "cost_bps"]);
      const expectedNet = pickNumber(row, ["expected_net_bps_oof", "realized_net_bps_baseline_oof", "net_bps"]);
      const action = pickNumber(row, ["action_baseline_oof", "action", "signal"]);
      const price = pickNumber(row, ["close", "price", "mark_price", "mid_price", "last_price"]);
      return {
        timestamp: timestamp.label,
        timestampMs: timestamp.ms,
        prediction,
        target,
        estCost,
        expectedNet,
        action,
        actionLabel: toActionLabel(action),
        price
      };
    });
  }, [props.signalsPreview]);

  const sortedRows = useMemo(
    () => [...rows].sort((a, b) => (a.timestampMs ?? 0) - (b.timestampMs ?? 0)),
    [rows]
  );

  const chartRows = useMemo(() => sortedRows.slice(-80), [sortedRows]);
  const timelineData = useMemo(
    () => ({
      prediction: chartRows.map((r) => r.prediction),
      target: chartRows.map((r) => r.target),
      price: chartRows.map((r) => r.price),
      expectedNet: chartRows.map((r) => r.expectedNet)
    }),
    [chartRows]
  );

  const filteredRows = useMemo(() => {
    const normalizedQuery = query.trim().toLowerCase();
    return sortedRows.filter((row) => {
      if (actionFilter !== "all" && row.actionLabel.toLowerCase() !== actionFilter) return false;
      if (!normalizedQuery) return true;
      return (
        row.timestamp.toLowerCase().includes(normalizedQuery) ||
        String(row.prediction ?? "").toLowerCase().includes(normalizedQuery) ||
        String(row.expectedNet ?? "").toLowerCase().includes(normalizedQuery)
      );
    });
  }, [sortedRows, query, actionFilter]);

  const pageCount = Math.max(1, Math.ceil(filteredRows.length / pageSize));
  const safePageIndex = Math.min(pageIndex, pageCount - 1);
  const pageRows = filteredRows.slice(safePageIndex * pageSize, safePageIndex * pageSize + pageSize);

  const distPrediction = quantiles(sortedRows.map((row) => row.prediction));
  const distExpectedNet = quantiles(sortedRows.map((row) => row.expectedNet));

  const actionRate = useMemo(() => {
    const actionable = sortedRows.filter((row) => row.action !== null);
    if (!actionable.length) return "-";
    const trading = actionable.filter((row) => (row.action ?? 0) !== 0).length;
    return `${((trading / actionable.length) * 100).toFixed(2)}%`;
  }, [sortedRows]);

  return (
    <div className="dashboard-stack">
      <div className="kpi-grid">
        <article className="kpi-card"><div><span className="muted">Rows</span><strong className="kpi-value">{sortedRows.length}</strong></div></article>
        <article className="kpi-card"><div><span className="muted">Mean Prediction</span><strong className="kpi-value">{formatMean(sortedRows.map((row) => row.prediction))}</strong></div></article>
        <article className="kpi-card"><div><span className="muted">Mean Target</span><strong className="kpi-value">{formatMean(sortedRows.map((row) => row.target))}</strong></div></article>
        <article className="kpi-card"><div><span className="muted">Mean Est. Cost</span><strong className="kpi-value">{formatMean(sortedRows.map((row) => row.estCost))}</strong></div></article>
        <article className="kpi-card"><div><span className="muted">Mean Expected Net</span><strong className="kpi-value">{formatMean(sortedRows.map((row) => row.expectedNet))}</strong></div></article>
        <article className="kpi-card"><div><span className="muted">Action Rate</span><strong className="kpi-value">{actionRate}</strong></div></article>
      </div>

      <div style={{ display: "grid", gridTemplateColumns: "1.6fr 1fr", gap: 12 }}>
        <article className="card chart-card">
          <h3>Signal Timeline</h3>
          {!props.selectedSignalsArtifactKey ? <p className="muted">Model signals appear after oof_predictions is available for this run.</p> : null}
          {props.signalsPreviewLoading ? <p className="muted">Signals loading...</p> : null}
          {props.signalsPreviewError ? <p className="muted">{props.signalsPreviewError}</p> : null}
          {props.signalsPreview ? (
            <div style={{ marginTop: 10 }}>
              <SignalsTimelineChart {...timelineData} />
              <div style={{ display: "flex", gap: 12, flexWrap: "wrap", marginTop: 8 }}>
                <span className="muted">Blue: Prediction</span>
                <span className="muted">Purple: Target</span>
                <span className="muted">Bars: Expected Net</span>
              </div>
            </div>
          ) : null}
        </article>

        <article className="card">
          <h3>Signal Distribution</h3>
          <div className="summary-list" style={{ marginTop: 8 }}>
            <div className="summary-row"><span>Prediction P10</span><strong>{formatNum(distPrediction?.p10 ?? null)}</strong></div>
            <div className="summary-row"><span>Prediction P50</span><strong>{formatNum(distPrediction?.p50 ?? null)}</strong></div>
            <div className="summary-row"><span>Prediction P90</span><strong>{formatNum(distPrediction?.p90 ?? null)}</strong></div>
            <div className="summary-row"><span>Expected Net P10</span><strong>{formatNum(distExpectedNet?.p10 ?? null)}</strong></div>
            <div className="summary-row"><span>Expected Net P50</span><strong>{formatNum(distExpectedNet?.p50 ?? null)}</strong></div>
            <div className="summary-row"><span>Expected Net P90</span><strong>{formatNum(distExpectedNet?.p90 ?? null)}</strong></div>
          </div>
        </article>
      </div>

      <article className="card">
        <div className="section-title-row">
          <h3>Recent Signals</h3>
          <span className="muted">OOF predictions</span>
        </div>
        <div style={{ display: "grid", gridTemplateColumns: "1.6fr 0.8fr", gap: 10, marginTop: 12 }}>
          <input
            type="text"
            value={query}
            placeholder="Search timestamp or values"
            onChange={(event) => {
              setQuery(event.target.value);
              setPageIndex(0);
            }}
          />
          <select
            value={actionFilter}
            onChange={(event) => {
              setActionFilter(event.target.value as "all" | "long" | "short" | "flat");
              setPageIndex(0);
            }}
          >
            <option value="all">All actions</option>
            <option value="long">Long</option>
            <option value="short">Short</option>
            <option value="flat">Flat</option>
          </select>
        </div>
        <div className="table-wrap" style={{ marginTop: 12 }}>
          <table>
            <thead>
              <tr>
                <th>Time (UTC)</th>
                <th>Prediction</th>
                <th>Target</th>
                <th>Est Cost</th>
                <th>Expected Net</th>
                <th>Action</th>
              </tr>
            </thead>
            <tbody>
              {pageRows.map((row, index) => (
                <tr key={`${row.timestamp}-${index}`}>
                  <td>{formatUtc(row.timestamp)}</td>
                  <td style={{ color: (row.prediction ?? 0) > 0 ? "#15803d" : (row.prediction ?? 0) < 0 ? "#b91c1c" : "inherit" }}>{formatNum(row.prediction)}</td>
                  <td>{formatNum(row.target)}</td>
                  <td>{formatNum(row.estCost)}</td>
                  <td style={{ color: (row.expectedNet ?? 0) > 0 ? "#15803d" : (row.expectedNet ?? 0) < 0 ? "#b91c1c" : "inherit" }}>{formatNum(row.expectedNet)}</td>
                  <td>{row.actionLabel}</td>
                </tr>
              ))}
              {pageRows.length === 0 ? <tr><td colSpan={6} className="muted">No signals found.</td></tr> : null}
            </tbody>
          </table>
        </div>
        <div className="section-title-row" style={{ marginTop: 12 }}>
          <span className="muted">Showing {filteredRows.length === 0 ? 0 : safePageIndex * pageSize + 1} to {Math.min(filteredRows.length, (safePageIndex + 1) * pageSize)} of {filteredRows.length} signals</span>
          <div style={{ display: "inline-flex", gap: 8 }}>
            <button type="button" className="button secondary" disabled={safePageIndex <= 0} onClick={() => setPageIndex((prev) => Math.max(0, prev - 1))}>Prev</button>
            <button type="button" className="button secondary" disabled={safePageIndex >= pageCount - 1} onClick={() => setPageIndex((prev) => prev + 1)}>Next</button>
          </div>
        </div>
      </article>
    </div>
  );
}
