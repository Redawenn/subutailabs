"use client";

import { Bell, SlidersHorizontal } from "lucide-react";
import Link from "next/link";
import { useAuthedApi } from "@/shared/lib/use-authed-api";
import { PageHeader } from "@/shared/ui/page-header";
import { useRuleBasedRunController } from "../hooks/use-rule-based-run-controller";
import { RunLaunchConfirmModal } from "./run-launch-confirm-modal";

export function RuleBasedRunScreen() {
  const { authedFetch, isLoaded, isSignedIn } = useAuthedApi();
  const controller = useRuleBasedRunController({ authedFetch, isLoaded, isSignedIn });

  return (
    <section className="app-page">
      <PageHeader
        backLink={{ href: "/runs", label: "Back to runs" }}
        title="New Run"
        description="Rule-based mode uses a saved Strategy snapshot and current broker/cost settings."
      />

      {!isLoaded ? <div className="card muted">Auth loading...</div> : null}
      {isLoaded && !isSignedIn ? <div className="card muted">Sign in required.</div> : null}
      {controller.errorText ? <div className="card muted">{controller.errorText}</div> : null}
      {controller.statusText ? <div className="card muted">{controller.statusText}</div> : null}

      <form onSubmit={controller.onSubmitRun} className="form-layout">
        <div className="form-stack">
          <article className="card">
            <h3>Run Identity</h3>
            <div className="form-grid" style={{ marginTop: 12 }}>
              <label>
                Run Name
                <input
                  value={controller.runName}
                  onChange={(event) => controller.setRunName(event.target.value)}
                  placeholder="Auto-generated if empty"
                />
              </label>
              <label>
                Notify on Completion
                <span className="row">
                  <input
                    style={{ width: 18 }}
                    type="checkbox"
                    checked={controller.notifyOnCompletion}
                    onChange={(event) => controller.setNotifyOnCompletion(event.target.checked)}
                  />
                  <span className="muted">Create an in-app notification when the run ends.</span>
                </span>
              </label>
            </div>
            <label style={{ marginTop: 12 }}>
              Notes
              <textarea
                value={controller.notes}
                onChange={(event) => controller.setNotes(event.target.value)}
                placeholder="Optional context"
              />
            </label>
          </article>

          <article className="card">
            <h3><SlidersHorizontal size={18} /> Strategy</h3>
            <label>
              Ready Strategy
              <select
                value={controller.strategyId}
                onChange={(event) => controller.setStrategyId(event.target.value)}
                disabled={controller.loading || controller.readyStrategies.length === 0}
              >
                {controller.readyStrategies.length === 0 ? <option value="">No ready strategy</option> : null}
                {controller.readyStrategies.map((item) => (
                  <option key={item.id} value={item.id}>
                    {item.name} ({item.direction})
                  </option>
                ))}
              </select>
            </label>

            {controller.selectedStrategy ? (
              <div className="summary-list" style={{ marginTop: 12 }}>
                <div className="summary-row"><span>Direction</span><strong>{controller.selectedStrategy.direction}</strong></div>
                <div className="summary-row"><span>Dataset</span><strong>{controller.selectedStrategy.dataset_name || controller.selectedStrategy.dataset_id}</strong></div>
                <div className="summary-row"><span>Feature Set</span><strong>{controller.selectedStrategy.feature_set_name || controller.selectedStrategy.feature_set_id}</strong></div>
                <div className="summary-row"><span>Required Features</span><strong>{controller.selectedStrategy.required_features.length}</strong></div>
              </div>
            ) : (
              <p className="muted" style={{ marginTop: 10 }}>
                No ready strategy. Open <Link href="/strategies/new">Strategies</Link> and save one first.
              </p>
            )}
          </article>

          <article className="card">
            <h3>Broker / Cost</h3>
            <div className="form-grid" style={{ marginTop: 12 }}>
              <label>Commission (%)<input value={controller.commissionPct} onChange={(event) => controller.setCommissionPct(event.target.value)} /></label>
              <label>Spread (%)<input value={controller.spreadPct} onChange={(event) => controller.setSpreadPct(event.target.value)} /></label>
              <label>Slippage (%)<input value={controller.slippagePct} onChange={(event) => controller.setSlippagePct(event.target.value)} /></label>
              <label>Initial Balance<input value={controller.initialBalance} onChange={(event) => controller.setInitialBalance(event.target.value)} /></label>
              <label>Equity Fraction (0-1)<input value={controller.equityFraction} onChange={(event) => controller.setEquityFraction(event.target.value)} /></label>
              <label>Leverage (x)<input value={controller.leverage} onChange={(event) => controller.setLeverage(event.target.value)} /></label>
            </div>
            <p className="muted" style={{ marginTop: 10 }}>
              Commission, spread and slippage are entered as one-way percentages; the backend computes the round-trip cost.
            </p>
          </article>
        </div>

        <aside className="form-stack">
          <article className="card">
            <h3>Launch Summary</h3>
            <div className="summary-list" style={{ marginTop: 10 }}>
              <div className="summary-row"><span>Strategy</span><strong>{controller.selectedStrategy?.name || "-"}</strong></div>
              <div className="summary-row"><span>Mode</span><strong>rule_based</strong></div>
              <div className="summary-row"><span>Notification</span><strong>{controller.notifyOnCompletion ? "on" : "off"}</strong></div>
            </div>
            <div className="form-actions" style={{ marginTop: 10 }}>
              <button className="primary" type="submit" disabled={!controller.canStartRun || controller.loading}><Bell size={16} /> Start Rule-Based Run</button>
            </div>
          </article>
        </aside>
      </form>
      <RunLaunchConfirmModal
        open={controller.confirmationOpen}
        preview={controller.confirmationPreview}
        confirming={controller.confirmingLaunch}
        errorText={controller.confirmationErrorText}
        onCancel={controller.closeConfirmation}
        onConfirm={controller.confirmLaunch}
      />
    </section>
  );
}
