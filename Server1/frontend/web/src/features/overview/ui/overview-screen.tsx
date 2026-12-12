"use client";

import { useUser } from "@clerk/nextjs";
import { ArrowRight, Bell, BrainCircuit, CheckCircle2, Database, PlayCircle, Plus } from "lucide-react";
import Link from "next/link";
import { RunProgressBar } from "@/entities/run/run-progress-bar";
import { RunStatusBadge } from "@/entities/run/run-status-badge";
import { formatRelativeTime } from "@/entities/run/status-utils";
import { useAuthedApi } from "@/shared/lib/use-authed-api";
import { ActionTile } from "@/shared/ui/action-tile";
import { EmptyState } from "@/shared/ui/empty-state";
import { EquityCurve } from "@/shared/ui/equity-curve";
import { KpiCard } from "@/shared/ui/kpi-card";
import { PageHeader } from "@/shared/ui/page-header";
import { TableCard } from "@/shared/ui/table-card";
import { useOverviewData } from "../hooks/use-overview-data";

function getGreeting(): string {
  const hour = new Date().getHours();
  if (hour < 12) {
    return "Good morning";
  }
  if (hour < 18) {
    return "Good afternoon";
  }
  return "Good evening";
}

function formatSuccessRate(value: number | undefined): string {
  if (value === undefined || Number.isNaN(value)) {
    return "0%";
  }
  return `${Number(value).toFixed(value % 1 === 0 ? 0 : 1)}%`;
}

export function OverviewScreen() {
  const { authedFetch, isLoaded, isSignedIn } = useAuthedApi();
  const { user } = useUser();
  const data = useOverviewData({ authedFetch, isLoaded, isSignedIn });
  const overview = data.overview;
  const stats = overview?.stats;
  const displayName = user?.firstName || user?.username || "operator";
  const recentRuns = overview?.recent_runs || [];
  const notifications = overview?.notifications || [];
  const showOnboarding = Number(stats?.total_runs || 0) === 0;

  return (
    <section className="app-page overview-page">
      <PageHeader
        title={<><span className="overview-greeting">{`${getGreeting()},`}</span>{" "}<span>{displayName}</span></>}
        description="Start runs, monitor progress, and review artifact-backed results from one workspace."
      />

      {!data.isLoaded ? <p className="muted">Auth loading...</p> : null}
      {data.isLoaded && !data.isSignedIn ? <p className="muted">Sign in required.</p> : null}
      {data.overviewQuery.isLoading ? <p className="muted">Loading overview...</p> : null}
      {data.overviewQuery.error ? <div className="card muted">{String(data.overviewQuery.error)}</div> : null}
      {!data.overviewQuery.isLoading && !data.overviewQuery.error && showOnboarding ? (
        <article className="card">
          <div className="section-title-row">
            <h3>First Run Onboarding</h3>
          </div>
          <p className="muted">Choose your starting path. You can switch modes later inside New Run.</p>
          <div className="form-actions" style={{ marginTop: 12 }}>
            <Link className="button primary" href="/new-run?mode=basic&welcome=1">I&apos;m new <ArrowRight size={16} /></Link>
            <Link className="button" href="/new-run?mode=advanced">I know what I&apos;m doing <ArrowRight size={16} /></Link>
          </div>
        </article>
      ) : null}

      <div className="kpi-grid">
        <KpiCard icon={<PlayCircle />} label="Active Runs" value={stats?.active_runs ?? 0} detail={`${stats?.queued_runs ?? 0} queued`} />
        <KpiCard icon={<CheckCircle2 />} label="Success Rate" value={formatSuccessRate(stats?.success_rate_pct)} detail={`${stats?.completed_runs ?? 0} completed`} tone="green" />
        <KpiCard icon={<Database />} label="Ready Datasets" value={stats?.datasets_ready ?? 0} detail="Reusable windows" tone="purple" />
        <KpiCard icon={<BrainCircuit />} label="Ready Models" value={stats?.models_ready ?? 0} detail="LightGBM configs" tone="orange" />
      </div>

      <div className="overview-grid">
        <div className="overview-grid__row overview-grid__row--top">
          <article className="card current-run-card">
            <div className="section-title-row">
              <h3>Current Run</h3>
              {overview?.current_run ? <RunStatusBadge status={overview.current_run.status} /> : null}
            </div>
            {overview?.current_run ? (
              <>
                <div>
                  <strong className="panel-title">{overview.current_run.run_name}</strong>
                  <p className="muted">{overview.current_run.symbol} / {overview.current_run.timeframe}</p>
                </div>
                <div>
                  <span className="muted">Current stage</span>
                  <p className="current-stage">{overview.current_run.current_step || overview.current_run.status}</p>
                  <p className="muted">{overview.current_run.display_message || "Waiting for the next run event."}</p>
                </div>
                <RunProgressBar progressPct={overview.current_run.progress_pct} />
                <Link className="button primary align-end" href={`/runs/${overview.current_run.run_id}`}>Open run <ArrowRight size={16} /></Link>
              </>
            ) : (
              <EmptyState
                icon={<PlayCircle size={24} />}
                title="No current run"
                description="Launch a run to see lifecycle progress, current step, and artifact status here."
              />
            )}
          </article>
          <article className="card chart-card">
            <div className="section-title-row">
              <h3>Research Momentum</h3>
            </div>
            <EquityCurve points={overview?.equity_curve || []} />
          </article>
        </div>

        <div className="overview-grid__row overview-grid__row--bottom">
          <TableCard title="Recent Runs" action={<Link href="/runs">View all runs</Link>}>
            <table><thead><tr><th>Run</th><th>Status</th><th>Symbol</th><th>Progress</th><th>Requested</th><th>Action</th></tr></thead><tbody>{recentRuns.map((run) => <tr key={run.run_id}><td><strong>{run.run_name}</strong><div className="muted">{run.run_id.slice(0, 8)}...</div></td><td><RunStatusBadge status={run.status} /></td><td>{run.symbol}</td><td><RunProgressBar progressPct={run.progress_pct} /></td><td>{formatRelativeTime(run.requested_at)} ago</td><td><Link href={`/runs/${run.run_id}`}>Open</Link></td></tr>)}{recentRuns.length === 0 ? <tr><td colSpan={6} className="muted">No recent runs.</td></tr> : null}</tbody></table>
          </TableCard>
          <aside className="overview-side-stack">
            <article className="card activity-card">
              <h3><Bell size={18} /> Activity</h3>
              {notifications.map((item) => <div className="summary-row" key={item.id}><span>{item.title}</span><strong>{formatRelativeTime(item.created_at)} ago</strong></div>)}
              {notifications.length === 0 ? <p className="muted">No notifications yet.</p> : null}
            </article>
            <article className="card">
              <h3>Quick Actions</h3>
              <div className="action-grid overview-actions">
                <ActionTile href="/new-run" icon={<PlayCircle size={20} />} label="New Run" />
                <ActionTile href="/datasets/new" icon={<Plus size={20} />} label="Dataset" />
                <ActionTile href="/models/new" icon={<BrainCircuit size={20} />} label="Model" />
              </div>
            </article>
          </aside>
        </div>
      </div>
    </section>
  );
}
