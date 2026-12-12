"use client";

import { useQuery } from "@tanstack/react-query";
import { Boxes, CalendarRange, Gauge, ShieldCheck } from "lucide-react";
import { useAuthedApi } from "@/shared/lib/use-authed-api";
import { PageHeader } from "@/shared/ui/page-header";
import { getEntityUsage, getMyEntitlement, getPublicPlans } from "../api/usage-api";

function asInt(value: unknown, fallback = 0): number {
  const parsed = Number(value);
  if (!Number.isFinite(parsed)) {
    return fallback;
  }
  return Math.trunc(parsed);
}

function formatTierLabel(raw: unknown): string {
  const normalized = String(raw || "").trim().toLowerCase();
  if (!normalized) {
    return "-";
  }
  return normalized.replace(/_/g, " ");
}

export function UsageScreen() {
  const { authedFetch, isLoaded, isSignedIn } = useAuthedApi();
  const enabled = isLoaded && isSignedIn;

  const entitlementQuery = useQuery({
    queryKey: ["entitlements", "me"],
    queryFn: () => getMyEntitlement(authedFetch),
    enabled
  });
  const plansQuery = useQuery({
    queryKey: ["plans", "public"],
    queryFn: () => getPublicPlans(authedFetch),
    enabled
  });
  const entityUsageQuery = useQuery({
    queryKey: ["usage", "entities"],
    queryFn: () => getEntityUsage(authedFetch),
    enabled
  });

  const entitlement = entitlementQuery.data || null;
  const limits = (entitlement?.limits || {}) as Record<string, unknown>;
  const monthlyUsage = (entitlement?.monthly_usage || {}) as Record<string, unknown>;
  const remaining = (entitlement?.remaining || {}) as Record<string, unknown>;
  const entityUsage = entityUsageQuery.data || null;
  const currentPlan = (plansQuery.data || []).find((item) => item.plan_key === entitlement?.plan_key);

  const isLoading = entitlementQuery.isLoading || plansQuery.isLoading || entityUsageQuery.isLoading;
  const errorText =
    String(entitlementQuery.error || "") ||
    String(plansQuery.error || "") ||
    String(entityUsageQuery.error || "");

  return (
    <section className="app-page">
      <PageHeader
        title="Usage"
        description="Track your current plan, monthly allowances, and entitlement limits."
      />

      {!isLoaded ? <p className="muted">Auth loading...</p> : null}
      {isLoaded && !isSignedIn ? <p className="muted">Sign in required.</p> : null}
      {isLoading ? <p className="muted">Loading usage...</p> : null}
      {errorText ? <div className="card muted">{errorText}</div> : null}

      {entitlement && currentPlan && entityUsage ? (
        <div className="dashboard-stack">
          <article className="card">
            <div className="section-title-row">
              <h3><ShieldCheck size={18} /> Current Plan</h3>
              <span className="soft-pill">{entitlement.plan_key.toUpperCase()}</span>
            </div>
            <p className="muted" style={{ marginTop: 6 }}>{entitlement.plan_name}</p>
            {currentPlan ? (
              <div className="summary-list" style={{ marginTop: 10 }}>
                {currentPlan.highlights.map((item) => (
                  <div key={item} className="summary-row">
                    <span>{item}</span>
                    <strong>active</strong>
                  </div>
                ))}
              </div>
            ) : null}
          </article>

          <div className="run-detail-grid">
            <article className="card">
              <h3><Gauge size={18} /> Monthly Usage ({entitlement.current_period_utc})</h3>
              <div className="summary-list" style={{ marginTop: 10 }}>
                <div className="summary-row"><span>Runs Remaining</span><strong>{asInt(remaining.monthly_runs)}</strong></div>
                <div className="summary-row"><span>Optimizer Trials Remaining</span><strong>{asInt(remaining.monthly_optimizer_trials)}</strong></div>
                <div className="summary-row"><span>Runs Reserved</span><strong>{asInt(monthlyUsage.runs_reserved)}</strong></div>
                <div className="summary-row"><span>Runs Consumed</span><strong>{asInt(monthlyUsage.runs_consumed)}</strong></div>
                <div className="summary-row"><span>Runs Released</span><strong>{asInt(monthlyUsage.runs_released)}</strong></div>
                <div className="summary-row"><span>Optimizer Reserved</span><strong>{asInt(monthlyUsage.optimizer_trials_reserved)}</strong></div>
                <div className="summary-row"><span>Optimizer Consumed</span><strong>{asInt(monthlyUsage.optimizer_trials_consumed)}</strong></div>
                <div className="summary-row"><span>Optimizer Released</span><strong>{asInt(monthlyUsage.optimizer_trials_released)}</strong></div>
              </div>
            </article>

            <article className="card">
              <h3><Boxes size={18} /> Entity Usage</h3>
              <div className="summary-list" style={{ marginTop: 10 }}>
                <div className="summary-row"><span>Datasets</span><strong>{asInt(entityUsage?.datasets)} / {asInt(limits.max_datasets)}</strong></div>
                <div className="summary-row"><span>Feature Sets</span><strong>{asInt(entityUsage?.feature_sets)} / {asInt(limits.max_feature_sets)}</strong></div>
                <div className="summary-row"><span>Label Sets</span><strong>{asInt(entityUsage?.label_sets)} / {asInt(limits.max_label_sets)}</strong></div>
                <div className="summary-row"><span>Models</span><strong>{asInt(entityUsage?.models)} / {asInt(limits.max_models)}</strong></div>
                <div className="summary-row"><span>Strategies</span><strong>{asInt((entityUsage as { strategies?: number } | null)?.strategies)} / {asInt(limits.max_strategies)}</strong></div>
                <div className="summary-row"><span>Parallel Runs</span><strong>{asInt(limits.max_parallel_runs)}</strong></div>
              </div>
            </article>
          </div>

          <article className="card">
            <h3><CalendarRange size={18} /> Plan Limits</h3>
            <div className="summary-list" style={{ marginTop: 10 }}>
              <div className="summary-row"><span>Max Train Days</span><strong>{asInt(limits.max_train_days)}</strong></div>
              <div className="summary-row"><span>Max Backtest Days</span><strong>{asInt(limits.max_backtest_days)}</strong></div>
              <div className="summary-row"><span>Monthly Run Limit</span><strong>{asInt(limits.monthly_run_limit)}</strong></div>
              <div className="summary-row"><span>Monthly Optimizer Trials</span><strong>{asInt(limits.monthly_optimizer_trials)}</strong></div>
              <div className="summary-row"><span>Optimizer Max Runs / Campaign</span><strong>{asInt(limits.optimizer_max_runs_per_campaign)}</strong></div>
              <div className="summary-row"><span>Export Tier</span><strong>{formatTierLabel(limits.export_tier)}</strong></div>
              <div className="summary-row"><span>Hyperparameter Tier</span><strong>{formatTierLabel(limits.hyperparam_tier)}</strong></div>
              <div className="summary-row"><span>Artifact Retention (days)</span><strong>{asInt(limits.artifact_retention_days)}</strong></div>
            </div>
          </article>
        </div>
      ) : null}
    </section>
  );
}
