import Link from "next/link";
import { ArrowLeft, Copy } from "lucide-react";
import { useState } from "react";
import { formatRelativeTime } from "@/entities/run/status-utils";
import { RunProgressBar } from "@/entities/run/run-progress-bar";
import { RunStatusBadge } from "@/entities/run/run-status-badge";
import { type RunDetail } from "@/shared/lib/schemas";

type RunOverviewCardProps = {
  detail: RunDetail;
  progressValue: number;
};

export function RunOverviewCard({ detail, progressValue }: RunOverviewCardProps) {
  const [copied, setCopied] = useState(false);
  const marketType = String(detail.run.market_type || "Crypto Futures");
  const provider = String(detail.run.provider || "Binance");
  const symbol = String(detail.run.symbol || "-").toUpperCase();
  const statusText = String(detail.run.current_step || detail.run.status || "-");
  const runId = String(detail.run.run_id || "");

  const copyRunId = async () => {
    if (!runId || typeof navigator === "undefined" || !navigator.clipboard) return;
    await navigator.clipboard.writeText(runId);
    setCopied(true);
    setTimeout(() => setCopied(false), 1200);
  };

  return (
    <>
      <div className="card">
        <div className="row row--between">
          <div className="run-title">
            <Link className="page-back-link" href="/runs"><ArrowLeft size={15} />Back to runs</Link>
            <h1>{detail.run.run_name}</h1>
            <p>{marketType} • {provider} • {symbol} • {statusText}</p>
            <p>{detail.run.timeframe} | requested {formatRelativeTime(detail.run.requested_at)} ago</p>
          </div>
          <div className="stack-right">
            <span className="muted row" style={{ gap: 8 }}>
              <span>{`Run ID: ${runId}`}</span>
              <button type="button" className="icon-button" aria-label="Copy run id" onClick={() => void copyRunId()}>
                <Copy size={14} />
              </button>
            </span>
            {copied ? <span className="muted">Copied</span> : null}
            <RunStatusBadge status={detail.run.status} />
          </div>
        </div>
        <div style={{ marginTop: 18 }}><RunProgressBar progressPct={progressValue} /></div>
      </div>

    </>
  );
}
