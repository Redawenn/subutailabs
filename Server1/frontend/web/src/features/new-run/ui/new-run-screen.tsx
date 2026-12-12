"use client";

import { Bell, Boxes, BrainCircuit, Database, Rocket, Settings2, ShieldCheck, Tag, Wrench, Target } from "lucide-react";
import Link from "next/link";
import { useAuthedApi } from "@/shared/lib/use-authed-api";
import { PageHeader } from "@/shared/ui/page-header";
import { useNewRunPackageController } from "../hooks/use-new-run-package-controller";
import { formatComplexityTier, formatPreviewCell, formatRelativeTime, formatRows } from "../lib/run-form-utils";
import { RunLaunchConfirmModal } from "./run-launch-confirm-modal";

export function NewRunScreen() {
  const { authedFetch, isLoaded, isSignedIn } = useAuthedApi();
  const controller = useNewRunPackageController({ authedFetch, isLoaded, isSignedIn });

  return (
    <section className="app-page">
      <PageHeader
        backLink={{ href: "/runs", label: "Back to runs" }}
        title="New Run"
        description="Package one ready dataset, compatible feature set, compatible label set, and ready LightGBM model into a queued compute run."
      />

      {!isLoaded ? <div className="card muted">Auth loading...</div> : null}
      {isLoaded && !isSignedIn ? <div className="card muted">Sign in required.</div> : null}
      {controller.errorText ? <div className="card muted">{controller.errorText}</div> : null}
      {controller.statusText ? <div className="card muted">{controller.statusText}</div> : null}

      <form onSubmit={controller.onSubmitRun} className="form-layout">
        <div className="form-stack">
          <article className="card">
            <h3>Run Identity</h3>
            <div className="form-grid">
              <label>Run Name<input value={controller.runName} onChange={(event) => controller.setRunName(event.target.value)} placeholder="Auto-generated if empty" /></label>
              <label>Notify on Completion<span className="row"><input style={{ width: 18 }} type="checkbox" checked={controller.notifyOnCompletion} onChange={(event) => controller.setNotifyOnCompletion(event.target.checked)} /><span className="muted">Create an in-app notification when the run ends.</span></span></label>
            </div>
            <label style={{ marginTop: 18 }}>Notes <span className="muted">(optional)</span><textarea value={controller.notes} onChange={(event) => controller.setNotes(event.target.value)} placeholder="Context for this run" /></label>
          </article>

          <article className="card">
            <h3><Database size={18} /> Dataset</h3>
            <label>Ready Dataset<select value={controller.datasetId} onChange={(event) => controller.setDatasetId(event.target.value)} disabled={controller.loading || controller.readyDatasets.length === 0}>
              {controller.readyDatasets.length === 0 ? <option value="">No ready dataset</option> : null}
              {controller.readyDatasets.map((item) => <option key={item.id} value={item.id}>{item.name} ({item.symbol} {item.timeframe})</option>)}
            </select></label>
            {controller.selectedDataset ? <div className="summary-list" style={{ marginTop: 16 }}><div className="summary-row"><span>Symbol</span><strong>{controller.selectedDataset.symbol}</strong></div><div className="summary-row"><span>Timeframe</span><strong>{controller.selectedDataset.timeframe}</strong></div><div className="summary-row"><span>Train Window</span><strong>{controller.selectedDataset.train_start_date} - {controller.selectedDataset.train_end_date}</strong></div><div className="summary-row"><span>Rows</span><strong>{formatRows(controller.selectedDataset.estimated_train_rows)} train / {formatRows(controller.selectedDataset.estimated_backtest_rows)} backtest</strong></div></div> : <p className="muted">Create a ready dataset first.</p>}
          </article>

          <article className="card">
            <h3><Boxes size={18} /> Feature Set</h3>
            <label>Compatible Feature Set<select value={controller.featureSetId} onChange={(event) => controller.setFeatureSetId(event.target.value)} disabled={controller.loading || controller.compatibleFeatureSets.length === 0}>
              {controller.compatibleFeatureSets.length === 0 ? <option value="">No compatible feature set</option> : null}
              {controller.compatibleFeatureSets.map((item) => <option key={item.id} value={item.id}>{item.name} ({item.feature_columns.length} features)</option>)}
            </select></label>
            {controller.selectedFeatureSet ? (
              <div className="summary-list" style={{ marginTop: 16 }}>
                <div className="summary-row"><span>Feature Count</span><strong>{controller.selectedFeatureSet.feature_columns.length}</strong></div>
                <div className="summary-row"><span>Max Lookback</span><strong>{controller.selectedFeatureSet.max_lookback_bars}</strong></div>
                <div className="summary-row"><span>Updated</span><strong>{formatRelativeTime(controller.selectedFeatureSet.updated_at)}</strong></div>
              </div>
            ) : null}
            {controller.selectedFeatureSet ? (
              <div style={{ marginTop: 16 }}>
                <div className="row row--between" style={{ marginBottom: 8 }}>
                  <strong>Preview (first 2 rows)</strong>
                  <Link href={`/features/${controller.selectedFeatureSet.id}`}>View all features</Link>
                </div>
                {controller.featurePreviewLoading ? <p className="muted">Preview loading...</p> : null}
                {controller.featurePreviewError ? <p className="muted">{controller.featurePreviewError}</p> : null}
                {!controller.featurePreviewLoading && !controller.featurePreviewError && controller.featurePreview ? (
                  <div style={{ overflowX: "auto", border: "1px solid var(--line)", borderRadius: 8, background: "var(--surface-muted)" }}>
                    <table>
                      <thead>
                        <tr>
                          {(controller.selectedFeatureSet?.feature_columns ?? []).slice(0, 5).map((column) => <th key={column}>{column}</th>)}
                        </tr>
                      </thead>
                      <tbody>
                        {controller.featurePreview.preview.rows.slice(0, 2).map((row, index) => (
                          <tr key={index}>
                            {(controller.selectedFeatureSet?.feature_columns ?? []).slice(0, 5).map((column) => (
                              <td key={column}>{formatPreviewCell((row as Record<string, unknown>)[column])}</td>
                            ))}
                          </tr>
                        ))}
                        {controller.featurePreview.preview.rows.length === 0 ? (
                          <tr>
                            <td colSpan={Math.max(1, (controller.selectedFeatureSet?.feature_columns ?? []).slice(0, 5).length)} className="muted">No preview rows.</td>
                          </tr>
                        ) : null}
                      </tbody>
                    </table>
                  </div>
                ) : null}
              </div>
            ) : null}
            {controller.featureIncompatibleReason || controller.noCompatibleFeatureSet ? <p className="muted">{controller.featureIncompatibleReason || "Selected dataset has no compatible feature set."} Open <Link href="/features/new">Features</Link> or adjust the dataset source coverage.</p> : null}
          </article>

          <article className="card">
            <h3><Tag size={18} /> Label Set</h3>
            <label>Compatible Label Set<select value={controller.labelSetId} onChange={(event) => controller.setLabelSetId(event.target.value)} disabled={controller.loading || controller.compatibleLabelSets.length === 0}>
              {controller.compatibleLabelSets.length === 0 ? <option value="">No compatible label set</option> : null}
              {controller.compatibleLabelSets.map((item) => <option key={item.id} value={item.id}>{item.name} ({item.objective})</option>)}
            </select></label>
            {controller.labelIncompatibleReason || controller.noCompatibleLabelSet ? <p className="muted">{controller.labelIncompatibleReason || "Selected dataset has no compatible label set."} Open <Link href="/labels/new">Labels</Link> or adjust source coverage.</p> : null}
          </article>

          <article className="card">
            <h3><BrainCircuit size={18} /> Model</h3>
            <label>Compatible LightGBM Model<select value={controller.modelId} onChange={(event) => controller.setModelId(event.target.value)} disabled={controller.loading || controller.compatibleModels.length === 0}>
              {controller.compatibleModels.length === 0 ? <option value="">No compatible model</option> : null}
              {controller.compatibleModels.map((item) => <option key={item.id} value={item.id}>{item.name} ({item.objective})</option>)}
            </select></label>
            {controller.selectedModel ? (
              <div className="form-grid three" style={{ marginTop: 16 }}>
                <div className="summary-row" style={{ background: "var(--surface-muted)" }}>
                  <span style={{ display: "inline-flex", alignItems: "center", gap: 8 }}><Wrench size={16} /> Model Type</span>
                  <strong>{controller.selectedModel.model_type}</strong>
                </div>
                <div className="summary-row" style={{ background: "var(--surface-muted)" }}>
                  <span style={{ display: "inline-flex", alignItems: "center", gap: 8 }}><Target size={16} /> Objective</span>
                  <strong>{controller.selectedModel.objective}</strong>
                </div>
                <div className="summary-row" style={{ background: "var(--surface-muted)" }}>
                  <span style={{ display: "inline-flex", alignItems: "center", gap: 8 }}><ShieldCheck size={16} /> Validation</span>
                  <strong>{controller.selectedModel.validation_strategy}</strong>
                </div>
              </div>
            ) : null}
            {controller.noCompatibleModel ? <p className="muted">Selected label set has no compatible ready model. Open <Link href="/models/new">New Model</Link> and create one with matching objective.</p> : null}
            {controller.modelIncompatibleReason ? <p className="muted">{controller.modelIncompatibleReason}. Open <Link href="/models/new">New Model</Link> and match objective.</p> : null}
          </article>

          <article className="card">
            <h3><Settings2 size={18} /> Execution Settings</h3>
            <div className="form-grid">
              {controller.isClassificationLabel ? (
                <label>Minimum Confidence (0-1)
                  <input
                    value={controller.minConfidence}
                    onChange={(event) => controller.setMinConfidence(event.target.value)}
                    placeholder="0.5"
                  />
                </label>
              ) : (
                <>
                  <label>Minimum Expected Net Return (%)
                    <input
                      value={controller.minExpectedNetReturnPct}
                      onChange={(event) => controller.setMinExpectedNetReturnPct(event.target.value)}
                      placeholder="0.01"
                    />
                  </label>
                  <label>Minimum Signal Strength
                    <input
                      value={controller.minSignalStrength}
                      onChange={(event) => controller.setMinSignalStrength(event.target.value)}
                      placeholder="0.5"
                    />
                  </label>
                  <label>Uncertainty Floor (%)
                    <input
                      value={controller.uncertaintyFloorPct}
                      onChange={(event) => controller.setUncertaintyFloorPct(event.target.value)}
                      placeholder="0.01"
                    />
                  </label>
                </>
              )}
              <label>Commission (%)
                <input
                  value={controller.commissionPct}
                  onChange={(event) => controller.setCommissionPct(event.target.value)}
                  placeholder="0.10"
                />
              </label>
              <label>Spread (%)
                <input
                  value={controller.spreadPct}
                  onChange={(event) => controller.setSpreadPct(event.target.value)}
                  placeholder="0.01"
                />
              </label>
              <label>Slippage (%)
                <input
                  value={controller.slippagePct}
                  onChange={(event) => controller.setSlippagePct(event.target.value)}
                  placeholder="0.02"
                />
              </label>
              <label>Initial Balance
                <input
                  value={controller.initialBalance}
                  onChange={(event) => controller.setInitialBalance(event.target.value)}
                  placeholder="10000"
                />
              </label>
              <label>Equity Fraction (0-1)
                <input
                  value={controller.equityFraction}
                  onChange={(event) => controller.setEquityFraction(event.target.value)}
                  placeholder="0.10"
                />
              </label>
              <label>Leverage (x)
                <input
                  value={controller.leverage}
                  onChange={(event) => controller.setLeverage(event.target.value)}
                  placeholder="1"
                />
              </label>
              <label>Auto-Train (Optuna NSGA-II)
                <span className="row">
                  <input
                    style={{ width: 18 }}
                    type="checkbox"
                    checked={controller.optimizerEnabled}
                    onChange={(event) => controller.setOptimizerEnabled(event.target.checked)}
                    disabled={controller.optimizerToggleDisabled}
                  />
                  <span className="muted">
                    {controller.optimizerPlanLoading
                      ? "Loading plan permissions..."
                      : !controller.allowOptimizer
                        ? "Available on Starter and higher plans."
                        : "Run campaign optimizer with multiple trials."}
                  </span>
                </span>
              </label>
              <label>SHAP Artifacts
                <span className="row">
                  <input
                    style={{ width: 18 }}
                    type="checkbox"
                    checked={controller.shapEnabled}
                    onChange={(event) => controller.setShapEnabled(event.target.checked)}
                    disabled={controller.shapToggleDisabled}
                  />
                  <span className="muted">
                    {controller.shapPlanLoading
                      ? "Loading plan permissions..."
                      : !controller.allowShap
                        ? "Available on Pro plan."
                        : controller.optimizerEnabled
                          ? "SHAP is automatically disabled while optimizer is enabled."
                          : "Generate OOF SHAP artifacts."}
                  </span>
                </span>
              </label>
              {controller.optimizerEnabled ? (
                <>
                  <label>Optimizer Max Runs
                    <input
                      value={controller.optimizerMaxRuns}
                      onChange={(event) => controller.setOptimizerMaxRuns(event.target.value)}
                      placeholder="10"
                    />
                  </label>
                  <label>Optimizer Seed (optional)
                    <input
                      value={controller.optimizerSeed}
                      onChange={(event) => controller.setOptimizerSeed(event.target.value)}
                      placeholder="42"
                    />
                  </label>
                </>
              ) : null}
            </div>
            <p className="muted">Commission, spread and slippage are entered as one-way percentages; the backend computes the round-trip cost.</p>
          </article>
        </div>

        <aside className="form-stack">
          <article className="card">
            <h3><Rocket size={18} /> Launch Summary</h3>
            <div className="summary-list">
              <div className="summary-row"><span>Provider</span><strong>{controller.selectedDataset?.provider || "-"}</strong></div>
              <div className="summary-row"><span>Symbol</span><strong>{controller.selectedDataset?.symbol || "-"}</strong></div>
              <div className="summary-row"><span>Timeframe</span><strong>{controller.selectedDataset?.timeframe || "-"}</strong></div>
              <div className="summary-row"><span>Dataset</span><strong>{controller.selectedDataset?.name || "-"}</strong></div>
              <div className="summary-row"><span>Feature Set</span><strong>{controller.selectedFeatureSet?.name || "-"}</strong></div>
              <div className="summary-row"><span>Label Set</span><strong>{controller.selectedLabelSet?.name || "-"}</strong></div>
              <div className="summary-row"><span>Model</span><strong>{controller.selectedModel?.name || "-"}</strong></div>
              <div className="summary-row"><span>Auto-Train</span><strong>{controller.optimizerEnabled ? "on" : "off"}</strong></div>
              <div className="summary-row"><span>SHAP</span><strong>{controller.shapEnabled && controller.allowShap && !controller.optimizerEnabled ? "on" : "off"}</strong></div>
              <div className="summary-row"><span>Notification</span><strong>{controller.notifyOnCompletion ? "on" : "off"}</strong></div>
            </div>
            <div className="summary-list" style={{ marginTop: 14 }}>
              <div className="summary-row"><span>Estimated Run Profile</span><strong>-</strong></div>
              {controller.estimatedRunProfileLoading ? <p className="muted" style={{ margin: 0 }}>Estimating...</p> : null}
              {!controller.estimatedRunProfileLoading && controller.estimatedRunProfileError ? <p className="muted" style={{ margin: 0 }}>Estimate unavailable</p> : null}
              {!controller.estimatedRunProfileLoading && !controller.estimatedRunProfileError && controller.estimatedRunProfile ? (
                <>
                  <div className="summary-row">
                    <span>Complexity</span>
                    <strong>{formatComplexityTier(controller.estimatedRunProfile.complexity_tier)}</strong>
                  </div>
                  <div className="summary-row">
                    <span>Estimated Runtime</span>
                    <strong>{controller.estimatedRunProfile.estimated_runtime_min_minutes}-{controller.estimatedRunProfile.estimated_runtime_max_minutes} min</strong>
                  </div>
                </>
              ) : null}
            </div>
            <div className="form-actions"><button className="primary" type="submit" disabled={!controller.canStartRun}><Bell size={16} /> Start Run</button></div>
          </article>
          <article className="card"><p className="muted">Runs are immutable after launch. To change package inputs, create or delete the saved dataset/model and launch a new run.</p></article>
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
