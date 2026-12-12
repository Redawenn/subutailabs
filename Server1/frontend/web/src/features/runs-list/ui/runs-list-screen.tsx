"use client";

import { useQuery } from "@tanstack/react-query";
import { CheckCircle2, Clock3, ListFilter, Plus, Search, XCircle } from "lucide-react";
import Link from "next/link";
import { RunProgressBar } from "@/entities/run/run-progress-bar";
import { RunStatusBadge } from "@/entities/run/run-status-badge";
import { formatRelativeTime } from "@/entities/run/status-utils";
import { runAnalyticsSchema } from "@/shared/lib/schemas";
import { useAuthedApi } from "@/shared/lib/use-authed-api";
import { KpiCard } from "@/shared/ui/kpi-card";
import { PageHeader } from "@/shared/ui/page-header";
import { RowActionsMenu } from "@/shared/ui/row-actions-menu";
import { TableCard } from "@/shared/ui/table-card";
import { useRunsListData } from "../hooks/use-runs-list-data";

function canCancel(status: string): boolean {
  return ["created", "queued"].includes(String(status || "").toLowerCase());
}

function ResultCell(props: { runId: string; status: string; authedFetch: ReturnType<typeof useAuthedApi>["authedFetch"] }) {
  const isTerminal = ["completed", "failed", "canceled"].includes(String(props.status || "").toLowerCase());
  const query = useQuery({
    queryKey: ["run-analytics-result", props.runId],
    queryFn: () => props.authedFetch(`/api/v1/runs/${props.runId}/analytics`, { schema: runAnalyticsSchema }),
    enabled: isTerminal
  });

  if (!isTerminal) {
    return <span className="muted">-</span>;
  }
  if (query.isLoading) {
    return <span className="muted">...</span>;
  }
  // Account (wallet) level return; not cumulative_net_bps (a size-less sum of trade bps).
  const wallet = query.data?.backtest_summary?.wallet as Record<string, unknown> | undefined;
  const pct = Number(wallet?.total_return_pct);
  if (!Number.isFinite(pct)) {
    return <span className="muted">-</span>;
  }
  const cls = pct > 0 ? "run-result run-result--positive" : pct < 0 ? "run-result run-result--negative" : "run-result";
  return <span className={cls}>{pct.toFixed(2)}%</span>;
}

export function RunsListScreen() {
  const { authedFetch, isLoaded, isSignedIn } = useAuthedApi();
  const data = useRunsListData({ authedFetch, isLoaded, isSignedIn });

  return (
    <section className="app-page">
      <PageHeader
        title="Runs"
        description="Track immutable compute jobs from queue through artifacts."
      />

      <div className="kpi-grid">
        <KpiCard icon={<Clock3 />} label="Active" value={data.activeCount} />
        <KpiCard icon={<ListFilter />} label="Filtered" value={data.filteredRuns.length} tone="purple" />
        <KpiCard icon={<CheckCircle2 />} label="Completed" value={data.completedCount} tone="green" />
        <KpiCard icon={<XCircle />} label="Failed" value={data.failedCount} tone="red" />
      </div>

      {!data.isLoaded ? <p className="muted">Auth loading...</p> : null}
      {data.isLoaded && !data.isSignedIn ? <p className="muted">Sign in required.</p> : null}
      {data.runsQuery.isLoading ? <p className="muted">Loading runs...</p> : null}
      {data.errorText ? <div className="card muted">{data.errorText}</div> : null}
      {data.message ? <div className="card muted">{data.message}</div> : null}

      <div className="card toolbar toolbar--with-action">
        <label className="top-search" style={{ width: "100%" }}><Search size={18} /><input type="search" placeholder="Search run id, symbol, status, message..." value={data.search} onChange={(event) => data.setSearch(event.target.value)} /></label>
        <select value={data.statusFilter} onChange={(event) => data.setStatusFilter(event.target.value)}><option value="all">All statuses</option>{data.statuses.map((status) => <option key={status} value={status}>{status}</option>)}</select>
        <select value={data.symbolFilter} onChange={(event) => data.setSymbolFilter(event.target.value)}><option value="all">All symbols</option>{data.symbols.map((symbol) => <option key={symbol} value={symbol}>{symbol}</option>)}</select>
        <Link className="button primary toolbar__action" href="/new-run"><Plus size={18} /> New Run</Link>
      </div>

      <TableCard footer={<><span className="muted">Page {data.page} of {data.pageCount}</span><div className="pagination">{Array.from({ length: data.pageCount }, (_, index) => index + 1).map((page) => <button key={page} className={page === data.page ? "is-active" : ""} type="button" onClick={() => data.setPage(page)}>{page}</button>)}</div></>}>
        <table><thead><tr><th>Run</th><th>Symbol</th><th>Status</th><th>Progress</th><th>Result</th><th>Requested</th><th>Action</th></tr></thead>
          <tbody>{data.pagedRuns.map((run) => <tr key={run.run_id}><td><div><Link href={`/runs/${run.run_id}`}><strong>{run.run_name}</strong></Link></div><div className="muted">{run.run_type === "rule_based" ? "rule_based" : "model"}</div></td><td><strong>{run.symbol}</strong></td><td><RunStatusBadge status={run.status} /></td><td><RunProgressBar progressPct={run.progress_pct} status={run.status} /></td><td><ResultCell runId={run.run_id} status={run.status} authedFetch={authedFetch} /></td><td>{formatRelativeTime(run.requested_at)} ago</td><td><RowActionsMenu actions={[{ label: "Open", href: `/runs/${run.run_id}` }, { label: "Cancel", onSelect: () => data.cancelRun(run.run_id), disabled: !canCancel(run.status) || data.cancelPending, danger: true }]} /></td></tr>)}
          {data.pagedRuns.length === 0 && !data.runsQuery.isLoading ? <tr><td colSpan={7} className="muted">No runs found.</td></tr> : null}</tbody></table>
      </TableCard>
    </section>
  );
}
