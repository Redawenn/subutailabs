"use client";

import { Save, Sparkles, Workflow } from "lucide-react";
import Link from "next/link";
import { useState } from "react";
import { useAuthedApi } from "@/shared/lib/use-authed-api";
import { PageHeader } from "@/shared/ui/page-header";
import { useStrategyBuilderController } from "../hooks/use-strategy-builder-controller";
import { StrategyWorkflowBuilder } from "./strategy-workflow-builder";

type StrategyBuilderScreenProps = {
  strategyId?: string;
};

export function StrategyBuilderScreen({ strategyId }: StrategyBuilderScreenProps) {
  const { authedFetch, isLoaded, isSignedIn } = useAuthedApi();
  const [workflowOpen, setWorkflowOpen] = useState(false);
  const controller = useStrategyBuilderController({
    authedFetch,
    isLoaded,
    isSignedIn,
    strategyId: strategyId || null
  });

  const noCompatibleFeatureSet = Boolean(controller.datasetId && controller.compatibleFeatureSets.length === 0);

  return (
    <section className="app-page">
      <PageHeader
        backLink={{ href: "/strategies", label: "Back to strategies" }}
        title={controller.isEdit ? "Edit Strategy" : "New Strategy"}
        description="Feature workflow pattern: choose Dataset + Feature Set, build rules, preview/validate, then save."
      />

      {!isLoaded ? <div className="card muted">Auth loading...</div> : null}
      {isLoaded && !isSignedIn ? <div className="card muted">Sign in required.</div> : null}
      {controller.errorText ? <div className="card muted">{controller.errorText}</div> : null}
      {controller.statusText ? <div className="card muted">{controller.statusText}</div> : null}

      <form onSubmit={controller.onSubmit} className="form-layout">
        <div className="form-stack">
          <article className="card">
            <h3>1. Identity</h3>
            <div className="form-grid" style={{ marginTop: 12 }}>
              <label>
                Strategy Name
                <input
                  value={controller.name}
                  onChange={(event) => controller.setName(event.target.value)}
                  placeholder="e.g. Trend Pullback v1"
                />
              </label>
              <label>
                Direction (Auto)
                <input value={controller.directionLabel} readOnly />
              </label>
            </div>
            <label style={{ marginTop: 14 }}>
              Description (optional)
              <textarea
                value={controller.description}
                onChange={(event) => controller.setDescription(event.target.value)}
                placeholder="Explain the entry and exit intent"
              />
            </label>
          </article>

          <article className="card">
            <h3>2. Dataset + Feature Set</h3>
            <div className="form-grid" style={{ marginTop: 12 }}>
              <label>
                Dataset
                <select
                  value={controller.datasetId}
                  onChange={(event) => controller.setDatasetId(event.target.value)}
                  disabled={controller.loading || controller.readyDatasets.length === 0}
                >
                  {controller.readyDatasets.length === 0 ? <option value="">No ready dataset</option> : null}
                  {controller.readyDatasets.map((item) => (
                    <option key={item.id} value={item.id}>
                      {item.name} ({item.symbol} {item.timeframe})
                    </option>
                  ))}
                </select>
              </label>

              <label>
                Compatible Feature Set
                <select
                  value={controller.featureSetId}
                  onChange={(event) => controller.setFeatureSetId(event.target.value)}
                  disabled={controller.loading || controller.compatibleFeatureSets.length === 0}
                >
                  {controller.compatibleFeatureSets.length === 0 ? <option value="">No compatible feature set</option> : null}
                  {controller.compatibleFeatureSets.map((item) => (
                    <option key={item.id} value={item.id}>
                      {item.name} ({item.feature_columns.length} features)
                    </option>
                  ))}
                </select>
              </label>
            </div>

            {noCompatibleFeatureSet ? (
              <p className="muted" style={{ marginTop: 10 }}>
                Selected dataset has no compatible feature set. Open <Link href="/features/new">Features</Link> or adjust dataset source coverage.
              </p>
            ) : null}
          </article>

          <article className="card">
            <h3>3. Rule Builder (DSL v1)</h3>
            <p className="muted" style={{ marginTop: 6 }}>
              The rule workflow opens as a full-screen canvas. Node connections: root-&gt;rule, rule-&gt;operator, operand-&gt;operator.
            </p>
            <div className="summary-list" style={{ marginTop: 10 }}>
              <div className="summary-row"><span>Entry Rules</span><strong>{controller.entryRules.length} / {controller.strategyLimits.maxEntryRules}</strong></div>
              <div className="summary-row"><span>Exit Rules</span><strong>{controller.exitRules.length} / {controller.strategyLimits.maxExitRules}</strong></div>
              <div className="summary-row"><span>Conditions / Rule</span><strong>{controller.strategyLimits.maxConditionsPerRule}</strong></div>
              <div className="summary-row"><span>Total Conditions</span><strong>{controller.strategyLimits.maxTotalConditions}</strong></div>
              <div className="summary-row"><span>Direction</span><strong>{controller.directionLabel}</strong></div>
            </div>
            <div className="form-actions" style={{ marginTop: 12 }}>
              <button type="button" className="secondary" onClick={() => setWorkflowOpen(true)}>
                <Workflow size={14} /> Edit Workflow
              </button>
            </div>
          </article>
        </div>

        <aside className="form-stack">
          <article className="card">
            <h3>4. Preview and Save</h3>
            <div className="summary-list" style={{ marginTop: 10 }}>
              <div className="summary-row"><span>Entry Rules</span><strong>{controller.entryRules.length} / {controller.strategyLimits.maxEntryRules}</strong></div>
              <div className="summary-row"><span>Exit Rules</span><strong>{controller.exitRules.length} / {controller.strategyLimits.maxExitRules}</strong></div>
              <div className="summary-row"><span>Direction</span><strong>{controller.directionLabel}</strong></div>
              <div className="summary-row"><span>Preview Hash</span><strong>{controller.previewHash ? `${controller.previewHash.slice(0, 12)}...` : "-"}</strong></div>
              <div className="summary-row"><span>Save Gate</span><strong>{controller.canSave ? "ready" : "blocked"}</strong></div>
            </div>
            <p className="muted" style={{ marginTop: 10 }}>
              Save is blocked until preview passes and the form stays unchanged after preview.
            </p>
            <div className="form-actions" style={{ marginTop: 10 }}>
              <button type="button" onClick={() => controller.runPreview()} disabled={!controller.canPreview || controller.loading}><Sparkles size={14} /> Compile & Preview</button>
              <button className="primary" type="submit" disabled={!controller.canSave || controller.loading}><Save size={14} /> {controller.isEdit ? "Update Strategy" : "Save Strategy"}</button>
            </div>
          </article>

          <article className="card">
            <p className="muted">Strategies are reusable in New Run rule-based mode. For a different dataset range, save a new strategy snapshot.</p>
          </article>
        </aside>
      </form>
      {workflowOpen ? (
        <StrategyWorkflowBuilder
          entryRules={controller.entryRules}
          exitRules={controller.exitRules}
          featureOptions={controller.featureOptions}
          limits={controller.strategyLimits}
          onApply={(nextEntryRules, nextExitRules) => {
            controller.setEntryRules(nextEntryRules);
            controller.setExitRules(nextExitRules);
          }}
          onClose={() => setWorkflowOpen(false)}
        />
      ) : null}
    </section>
  );
}
