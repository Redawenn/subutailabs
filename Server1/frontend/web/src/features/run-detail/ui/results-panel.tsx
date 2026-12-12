import { useMemo, useState } from "react";
import { type ArtifactPreview } from "@/shared/lib/schemas";
import { formatBpsPercent, formatFixed, formatInt, formatRatioPercent } from "../lib/run-detail-utils";

type DetailedMetricGroup = { title: string; items: Array<{ label: string; value: string }> };
type ResultSubview = "overview" | "detailed" | "trades" | "signals";

type ResultsPanelProps = {
  backtestSummary: Record<string, unknown>;
  decisionBaseline: Record<string, unknown>;
  detailedMetricGroups: DetailedMetricGroup[];
  tradesPreview: ArtifactPreview | null;
  tradesPreviewError: string;
  tradesPreviewLoading: boolean;
  signalsPreview: ArtifactPreview | null;
  signalsPreviewError: string;
  signalsPreviewLoading: boolean;
  selectedTradesArtifactKey: string;
  selectedSignalsArtifactKey: string;
  subview?: ResultSubview;
};

function PreviewTable({ preview }: { preview: ArtifactPreview }) {
  if (!preview.columns.length) return null;
  return (
    <div className="table-wrap">
      <p className="muted">
        {preview.filename} ({preview.artifact_key}) - first {preview.row_count} rows
      </p>
      <table>
        <thead>
          <tr>
            {preview.columns.map((column) => (
              <th key={column}>{column}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {preview.rows.map((row, index) => (
            <tr key={`${preview.artifact_id}-${index}`}>
              {preview.columns.map((column) => (
                <td key={`${preview.artifact_id}-${index}-${column}`}>
                  {row[column] === null || row[column] === undefined ? "-" : String(row[column])}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

export function ResultsPanel(props: ResultsPanelProps) {
  const [internalSubview, setInternalSubview] = useState<ResultSubview>("overview");
  const subview = props.subview || internalSubview;
  const cards = useMemo(() => {
    const wallet = (props.backtestSummary.wallet ?? {}) as Record<string, unknown>;
    return [
      { label: "OOF Hit Rate", value: formatRatioPercent(props.decisionBaseline.hit_rate, 2) },
      { label: "Total Return", value: formatFixed(wallet.total_return_pct, 2) + "%" },
      { label: "Final Equity", value: formatFixed(wallet.final_equity, 2) },
      { label: "Average Net Return", value: formatBpsPercent(props.backtestSummary.avg_net_bps) },
      { label: "Trade Count", value: formatInt(props.backtestSummary.trade_count) },
      { label: "Win Rate", value: formatFixed(props.backtestSummary.win_rate_pct, 2) + "%" },
      { label: "Sharpe", value: formatFixed(props.backtestSummary.sharpe, 3) }
    ];
  }, [props.backtestSummary, props.decisionBaseline.hit_rate]);

  return (
    <div className="card">
      <h3>Results</h3>
      {!props.subview ? (
        <div className="tabs">
          {(["overview", "detailed", "trades", "signals"] as ResultSubview[]).map((item) => (
            <button key={item} className={subview === item ? "is-active" : ""} type="button" onClick={() => setInternalSubview(item)}>
              {item}
            </button>
          ))}
        </div>
      ) : null}

      {subview === "overview" ? (
        <div className="run-detail-result-grid" style={{ marginTop: 16 }}>
          {cards.map((item) => (
            <article className="summary-row" key={item.label}>
              <span>{item.label}</span>
              <strong>{item.value}</strong>
            </article>
          ))}
        </div>
      ) : null}

      {subview === "detailed" ? (
        <div className="dashboard-stack" style={{ marginTop: 16 }}>
          {props.detailedMetricGroups.map((group) => (
            <article className="card" key={group.title}>
              <h4>{group.title}</h4>
              <div className="summary-list">
                {group.items.map((item) => (
                  <div className="summary-row" key={`${group.title}-${item.label}`}>
                    <span>{item.label}</span>
                    <strong>{item.value}</strong>
                  </div>
                ))}
              </div>
            </article>
          ))}
        </div>
      ) : null}

      {subview === "trades" ? (
        <div style={{ marginTop: 16 }}>
          {!props.selectedTradesArtifactKey ? <p className="muted">Trades artifact not found.</p> : null}
          {props.tradesPreviewLoading ? <p className="muted">Trades preview loading...</p> : null}
          {props.tradesPreviewError ? <p className="muted">{props.tradesPreviewError}</p> : null}
          {props.tradesPreview ? <PreviewTable preview={props.tradesPreview} /> : null}
        </div>
      ) : null}

      {subview === "signals" ? (
        <div style={{ marginTop: 16 }}>
          {!props.selectedSignalsArtifactKey ? <p className="muted">Signals artifact not found.</p> : null}
          {props.signalsPreviewLoading ? <p className="muted">Signals preview loading...</p> : null}
          {props.signalsPreviewError ? <p className="muted">{props.signalsPreviewError}</p> : null}
          {props.signalsPreview ? <PreviewTable preview={props.signalsPreview} /> : null}
        </div>
      ) : null}
    </div>
  );
}
