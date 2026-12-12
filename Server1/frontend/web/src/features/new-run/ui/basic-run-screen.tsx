"use client";

import { Bell, BrainCircuit, Database, Rocket, Settings2, Tag } from "lucide-react";
import { PageHeader } from "@/shared/ui/page-header";
import { useAuthedApi } from "@/shared/lib/use-authed-api";
import { type Timeframe } from "@/shared/lib/timeframe";
import { useBasicRunController } from "../hooks/use-basic-run-controller";
import { RunLaunchConfirmModal } from "./run-launch-confirm-modal";

type BasicRunScreenProps = {
  welcome?: boolean;
};

const STEP_LABELS = ["Market", "Strategy", "Costs", "Review"];

function labelForKey(items: Array<{ key: string; label: string }> | undefined, key: string): string {
  const found = (items || []).find((item) => item.key === key);
  return found?.label || key || "-";
}

export function BasicRunScreen({ welcome = false }: BasicRunScreenProps) {
  const { authedFetch, isLoaded, isSignedIn } = useAuthedApi();
  const controller = useBasicRunController({ authedFetch, isLoaded, isSignedIn });
  const options = controller.options;

  return (
    <section className="app-page">
      <PageHeader
        backLink={{ href: "/runs", label: "Back to runs" }}
        title="New Run"
        description="Basic mode can launch either a model run or a template-based rule run from a small set of choices."
      />

      {welcome ? <div className="card muted">Welcome. Let&apos;s launch your first run in a few quick steps.</div> : null}
      {!isLoaded ? <div className="card muted">Auth loading...</div> : null}
      {isLoaded && !isSignedIn ? <div className="card muted">Sign in required.</div> : null}
      {controller.errorText ? <div className="card muted">{controller.errorText}</div> : null}
      {controller.statusText ? <div className="card muted">{controller.statusText}</div> : null}

      <form onSubmit={(event) => event.preventDefault()} className="form-layout">
        <div className="form-stack">
          <article className="card">
            <h3><Settings2 size={18} /> Basic Wizard</h3>
            <div className="summary-list" style={{ marginTop: 12 }}>
              {STEP_LABELS.map((label, index) => {
                const stepIndex = index + 1;
                const isCurrent = controller.step === stepIndex;
                return (
                  <div key={label} className="summary-row">
                    <span>{stepIndex}. {label}</span>
                    <strong>{isCurrent ? "Current" : (controller.step > stepIndex ? "Done" : "Pending")}</strong>
                  </div>
                );
              })}
            </div>
          </article>

          {controller.step === 1 ? (
            <article className="card">
              <h3><Database size={18} /> Market</h3>
              <div className="form-grid">
                <label>Symbol<select value={controller.symbol} onChange={(event) => controller.setSymbol(event.target.value)} disabled={controller.loading || !options}>
                  {(options?.symbols || []).map((item) => <option key={item} value={item}>{item}</option>)}
                </select></label>
                <label>Timeframe<select value={controller.timeframe} onChange={(event) => controller.setTimeframe(event.target.value as Timeframe)} disabled={controller.loading || !options}>
                  {((options?.timeframes && options.timeframes.length > 0) ? options.timeframes : [controller.timeframe]).map((item) => <option key={item} value={item}>{item}</option>)}
                </select></label>
                <label>Train Start<input value={controller.trainStartDate} onChange={(event) => controller.setTrainStartDate(event.target.value)} placeholder="DD.MM.YYYY" /></label>
                <label>Train End<input value={controller.trainEndDate} onChange={(event) => controller.setTrainEndDate(event.target.value)} placeholder="DD.MM.YYYY" /></label>
                <label>Backtest Start<input value={controller.backtestStartDate} onChange={(event) => controller.setBacktestStartDate(event.target.value)} placeholder="DD.MM.YYYY" /></label>
                <label>Backtest End<input value={controller.backtestEndDate} onChange={(event) => controller.setBacktestEndDate(event.target.value)} placeholder="DD.MM.YYYY" /></label>
              </div>
            </article>
          ) : null}

          {controller.step === 2 ? (
            <article className="card">
              <h3><Tag size={18} /> Run Type & Template</h3>
              <div className="form-grid">
                <label>Run Type<select value={controller.runType} onChange={(event) => controller.setRunType(event.target.value as "model" | "rule_based")} disabled={controller.loading || !options}>
                  <option value="model">Model</option>
                  <option value="rule_based">No model (Rule-Based)</option>
                </select></label>
                {controller.runType === "rule_based" ? (
                  <label>Rule Template<select value={controller.ruleTemplate} onChange={(event) => controller.setRuleTemplate(event.target.value)} disabled={controller.loading || !options}>
                    {(options?.rule_based_templates || []).map((item) => <option key={item.key} value={item.key}>{item.label}</option>)}
                  </select></label>
                ) : (
                  <>
                    <label>Strategy Template<select value={controller.strategyTemplate} onChange={(event) => controller.setStrategyTemplate(event.target.value)} disabled={controller.loading || !options}>
                      {(options?.strategy_templates || []).map((item) => <option key={item.key} value={item.key}>{item.label}</option>)}
                    </select></label>
                    <label>Prediction Target<select value={controller.predictionTarget} onChange={(event) => controller.setPredictionTarget(event.target.value)} disabled={controller.loading || !options}>
                      {(options?.prediction_targets || []).map((item) => <option key={item.key} value={item.key}>{item.label}</option>)}
                    </select></label>
                    <label>Model Preset<select value={controller.modelPreset} onChange={(event) => controller.setModelPreset(event.target.value)} disabled={controller.loading || !options}>
                      {(options?.model_presets || []).map((item) => <option key={item.key} value={item.key}>{item.label}</option>)}
                    </select></label>
                  </>
                )}
              </div>
            </article>
          ) : null}

          {controller.step === 3 ? (
            <>
              <article className="card">
                <h3><BrainCircuit size={18} /> Identity</h3>
                <div className="form-grid">
                  <label>Run Name<input value={controller.runName} onChange={(event) => controller.setRunName(event.target.value)} placeholder="Auto-generated if empty" /></label>
                  <label>Notify on Completion<span className="row"><input style={{ width: 18 }} type="checkbox" checked={controller.notifyOnCompletion} onChange={(event) => controller.setNotifyOnCompletion(event.target.checked)} /><span className="muted">Create an in-app notification when the run ends.</span></span></label>
                </div>
                <label style={{ marginTop: 18 }}>Notes<textarea value={controller.notes} onChange={(event) => controller.setNotes(event.target.value)} placeholder="Optional context" /></label>
              </article>
              <article className="card">
                <h3><Settings2 size={18} /> Cost Settings</h3>
                <div className="form-grid">
                  <label>Minimum Confidence (0-1)<input value={controller.minConfidence} onChange={(event) => controller.setMinConfidence(event.target.value)} /></label>
                  <label>Commission (%)<input value={controller.commissionPct} onChange={(event) => controller.setCommissionPct(event.target.value)} /></label>
                  <label>Spread (%)<input value={controller.spreadPct} onChange={(event) => controller.setSpreadPct(event.target.value)} /></label>
                  <label>Slippage (%)<input value={controller.slippagePct} onChange={(event) => controller.setSlippagePct(event.target.value)} /></label>
                  <label>Initial Balance<input value={controller.initialBalance} onChange={(event) => controller.setInitialBalance(event.target.value)} /></label>
                  <label>Equity Fraction (0-1)<input value={controller.equityFraction} onChange={(event) => controller.setEquityFraction(event.target.value)} /></label>
                  <label>Leverage (x)<input value={controller.leverage} onChange={(event) => controller.setLeverage(event.target.value)} /></label>
                </div>
              </article>
            </>
          ) : null}

          {controller.step === 4 ? (
            <article className="card">
              <h3><Rocket size={18} /> Review</h3>
              <div className="summary-list">
                <div className="summary-row"><span>Symbol / Timeframe</span><strong>{controller.symbol || "-"} / {controller.timeframe}</strong></div>
                <div className="summary-row"><span>Train</span><strong>{controller.trainStartDate} - {controller.trainEndDate}</strong></div>
                <div className="summary-row"><span>Backtest</span><strong>{controller.backtestStartDate} - {controller.backtestEndDate}</strong></div>
                <div className="summary-row"><span>Run Type</span><strong>{controller.runType === "rule_based" ? "rule_based" : "model"}</strong></div>
                {controller.runType === "rule_based" ? (
                  <div className="summary-row"><span>Rule Template</span><strong>{labelForKey(options?.rule_based_templates, controller.ruleTemplate)}</strong></div>
                ) : (
                  <>
                    <div className="summary-row"><span>Strategy</span><strong>{labelForKey(options?.strategy_templates, controller.strategyTemplate)}</strong></div>
                    <div className="summary-row"><span>Prediction Target</span><strong>{labelForKey(options?.prediction_targets, controller.predictionTarget)}</strong></div>
                    <div className="summary-row"><span>Model Preset</span><strong>{labelForKey(options?.model_presets, controller.modelPreset)}</strong></div>
                  </>
                )}
                <div className="summary-row"><span>Notify on Completion</span><strong>{controller.notifyOnCompletion ? "on" : "off"}</strong></div>
              </div>
            </article>
          ) : null}

          <article className="card">
            <div className="form-actions">
              <button type="button" onClick={controller.onPrevStep} disabled={controller.step === 1 || controller.loading}>Back</button>
              {controller.step < 4 ? (
                <button className="primary" type="button" onClick={controller.onNextStep} disabled={!controller.canMoveNext || controller.loading}>Next</button>
              ) : (
                <button className="primary" type="button" onClick={controller.onStartBasicRun} disabled={controller.loading}><Bell size={16} /> {controller.runType === "rule_based" ? "Start Basic Rule-Based Run" : "Start Basic Run"}</button>
              )}
            </div>
          </article>
        </div>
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
