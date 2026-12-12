"use client";

import { Save } from "lucide-react";
import { PageHeader } from "@/shared/ui/page-header";
import type { LabelWizardController } from "../hooks/use-label-wizard-controller";
import { getOutputLabel, getObjectiveLabel } from "../lib/label-compat";

type LabelWizardProps = {
  title: string;
  description: string;
  controller: LabelWizardController;
};

function outputDescription(value: string): string {
  if (value === "regression") {
    return "Continuous target.";
  }
  if (value === "binary_classification") {
    return "Two classes.";
  }
  if (value === "three_class_classification") {
    return "Three classes.";
  }
  return "Multiple classes.";
}

function formatPreview(value: unknown): string {
  return JSON.stringify(value, null, 2);
}

function ExecutionContractNote() {
  return (
    <div className="card muted" style={{ padding: 14 }}>
      <strong>Execution Contract (system-enforced)</strong>
      <p style={{ margin: "8px 0 0" }}>
        Entry: next bar open (t+1). Exit: open at entry+horizon. TP/SL is scanned over [entry, exit).
        Entry/exit time and price are fixed by the backtest execution model and are not configurable.
      </p>
    </div>
  );
}

function StepObjectiveSettings({ controller }: { controller: LabelWizardController }) {
  if (controller.form.objective === "future_return") {
    return (
      <div className="form-grid">
        <label>Return Type<select value={controller.form.returnType} onChange={(event) => controller.setField("returnType", event.target.value as LabelWizardController["form"]["returnType"])}>
          <option value="log_return">log_return</option>
          <option value="percent_return">percent_return</option>
        </select></label>
      </div>
    );
  }

  if (controller.form.objective === "direction") {
    return (
      <div className="form-grid">
        <label>Direction Mode<select value={controller.form.directionMode} onChange={(event) => controller.setDirectionMode(event.target.value as LabelWizardController["form"]["directionMode"])}>
          <option value="three_class">three_class</option>
          <option value="binary_long">binary_long</option>
          <option value="binary_short">binary_short</option>
          <option value="binary_long_short">binary_long_short</option>
        </select></label>
        <label>Return Type<select value={controller.form.returnType} onChange={(event) => controller.setField("returnType", event.target.value as LabelWizardController["form"]["returnType"])}>
          <option value="log_return">log_return</option>
          <option value="percent_return">percent_return</option>
        </select></label>
        <label>Upper Threshold<input value={controller.form.upperThreshold} onChange={(event) => controller.setField("upperThreshold", event.target.value)} placeholder="0.002" /></label>
        <label>Lower Threshold<input value={controller.form.lowerThreshold} onChange={(event) => controller.setField("lowerThreshold", event.target.value)} placeholder="-0.002" /></label>
        <label>Neutral Policy<select value={controller.form.neutralPolicy} onChange={(event) => controller.setField("neutralPolicy", event.target.value as LabelWizardController["form"]["neutralPolicy"])}>
          <option value="keep">keep</option>
          <option value="drop">drop</option>
          <option value="map_to_negative">map_to_negative</option>
        </select></label>
      </div>
    );
  }

  return (
    <div className="form-grid">
      <label>Take Profit Value<input value={controller.form.takeProfitValue} onChange={(event) => controller.setField("takeProfitValue", event.target.value)} placeholder="0.003" /></label>
      <label>Take Profit Type<select value={controller.form.takeProfitType} onChange={(event) => controller.setField("takeProfitType", event.target.value as LabelWizardController["form"]["takeProfitType"])}>
        <option value="percent">percent</option>
        <option value="bps">bps</option>
      </select></label>
      <label>Stop Loss Value<input value={controller.form.stopLossValue} onChange={(event) => controller.setField("stopLossValue", event.target.value)} placeholder="0.002" /></label>
      <label>Stop Loss Type<select value={controller.form.stopLossType} onChange={(event) => controller.setField("stopLossType", event.target.value as LabelWizardController["form"]["stopLossType"])}>
        <option value="percent">percent</option>
        <option value="bps">bps</option>
      </select></label>
      <label>No Touch Policy<select value={controller.form.noTouchPolicy} onChange={(event) => controller.setField("noTouchPolicy", event.target.value as LabelWizardController["form"]["noTouchPolicy"])}>
        <option value="drop">drop</option>
        <option value="map_to_loss">map_to_loss</option>
        <option value="keep_as_neutral">keep_as_neutral</option>
        <option value="keep_as_timeout">keep_as_timeout</option>
      </select></label>
      <label>Tie Break Policy<select value={controller.form.tieBreakPolicy} onChange={(event) => controller.setField("tieBreakPolicy", event.target.value as LabelWizardController["form"]["tieBreakPolicy"])}>
        <option value="conservative_sl_wins">conservative_sl_wins</option>
        <option value="optimistic_tp_wins">optimistic_tp_wins</option>
        <option value="drop_ambiguous">drop_ambiguous</option>
        <option value="keep_ambiguous">keep_ambiguous</option>
      </select></label>
    </div>
  );
}

function StepPanel({ controller }: { controller: LabelWizardController }) {
  if (controller.stepIndex === 0) {
    return (
      <div className="form-grid">
        <label>Name<input value={controller.form.name} onChange={(event) => controller.setField("name", event.target.value)} placeholder="Directional Label v1" /></label>
        <label>Description (optional)<input value={controller.form.description} onChange={(event) => controller.setField("description", event.target.value)} placeholder="Short contextual note" /></label>
      </div>
    );
  }

  if (controller.stepIndex === 1) {
    return (
      <div className="source-grid">
        {(["future_return", "direction", "long_tp_sl_outcome", "short_tp_sl_outcome"] as const).map((objective) => (
          <button
            key={objective}
            type="button"
            className="source-card"
            style={{ textAlign: "left", borderColor: controller.form.objective === objective ? "var(--blue)" : undefined }}
            onClick={() => controller.setObjective(objective)}
          >
            <strong>{getObjectiveLabel(objective)}</strong>
            <span className="muted">{objective}</span>
          </button>
        ))}
      </div>
    );
  }

  if (controller.stepIndex === 2) {
    return <StepObjectiveSettings controller={controller} />;
  }

  if (controller.stepIndex === 3) {
    return (
      <div className="form-grid">
        <label>Horizon (minutes)<input value={controller.form.horizonMinutes} onChange={(event) => controller.setField("horizonMinutes", event.target.value)} /></label>
        <div className="card muted" style={{ padding: 14, minHeight: 86 }}>
          <strong>Derived Bars</strong>
          {controller.derivedHorizonMatrix.error ? <p style={{ margin: "8px 0 0" }}>{controller.derivedHorizonMatrix.error}</p> : null}
          <div className="summary-list" style={{ marginTop: 8 }}>
            {controller.derivedHorizonMatrix.rows.map((item) => (
              <div key={item.timeframe} className="summary-row">
                <span>{item.timeframe}</span>
                <strong>{item.compatible ? `${item.bars} bars` : "Not compatible"}</strong>
              </div>
            ))}
          </div>
        </div>
        <ExecutionContractNote />
      </div>
    );
  }

  if (controller.stepIndex === 4) {
    return (
      <div className="source-grid">
        {(["regression", "binary_classification", "three_class_classification", "multi_class_classification"] as const).map((output) => {
          const allowed = controller.outputOptions.includes(output);
          return (
            <button
              key={output}
              type="button"
              className="source-card"
              style={{ textAlign: "left", opacity: allowed ? 1 : 0.5, borderColor: controller.form.outputFormat === output ? "var(--blue)" : undefined }}
              onClick={() => controller.setOutputFormat(output)}
              disabled={!allowed}
            >
              <strong>{getOutputLabel(output)}</strong>
              <span className="muted">{outputDescription(output)}</span>
            </button>
          );
        })}
      </div>
    );
  }

  if (controller.stepIndex === 5) {
    if (controller.isAutoSkippedClassMapping) {
      return <p className="muted">Regression output selected. Class mapping is automatically skipped.</p>;
    }
    return (
      <div className="summary-list">
        {controller.classMappingRows.map((item) => <div key={item.key} className="summary-row"><span>{item.key}</span><strong>{item.value}</strong></div>)}
      </div>
    );
  }

  if (controller.stepIndex === 6) {
    return (
      <div className="form-stack">
        <div className="summary-list">
          <div className="summary-row"><span>Objective</span><strong>{controller.objectiveLabel}</strong></div>
          <div className="summary-row"><span>Output</span><strong>{controller.outputLabel}</strong></div>
          <div className="summary-row"><span>Horizon</span><strong>{controller.form.horizonMinutes}m / {controller.derivedHorizon.bars || "-"} bars</strong></div>
          <div className="summary-row"><span>Required Source Groups</span><strong>{controller.requiredSourceGroups.join(", ") || "-"}</strong></div>
        </div>
        <article className="card" style={{ padding: 14 }}>
          <strong>Local Warnings</strong>
          {controller.validation.warnings.length === 0 ? <p className="muted">No warnings.</p> : controller.validation.warnings.map((item) => <p key={item} className="muted">{item}</p>)}
        </article>
        <article className="card" style={{ padding: 14 }}>
          <strong>Normalized Spec Preview</strong>
          <pre>{formatPreview(controller.normalizedSpec || { error: "Spec not valid yet." })}</pre>
        </article>
      </div>
    );
  }

  return (
    <div className="summary-list">
      <div className="summary-row"><span>Name</span><strong>{controller.form.name || "-"}</strong></div>
      <div className="summary-row"><span>Objective</span><strong>{controller.objectiveLabel}</strong></div>
      <div className="summary-row"><span>Output</span><strong>{controller.outputLabel}</strong></div>
      <p className="muted">Save submits the label set via API and redirects to Labels list.</p>
    </div>
  );
}

export function LabelWizard({ title, description, controller }: LabelWizardProps) {
  const isSaveStep = controller.stepIndex === controller.steps.length - 1;

  return (
    <section className="app-page">
      <PageHeader
        backLink={{ href: "/labels", label: "Back to labels" }}
        title={title}
        description={description}
      />

      {!controller.isLoaded ? <div className="card muted">Auth loading...</div> : null}
      {controller.isLoaded && !controller.isSignedIn ? <div className="card muted">Sign in required.</div> : null}
      {controller.queryError ? <div className="card muted">{controller.queryError}</div> : null}
      {controller.inlineMessage ? <div className="card muted">{controller.inlineMessage}</div> : null}
      {controller.stepError ? <div className="card muted">{controller.stepError}</div> : null}

      <form onSubmit={controller.onSubmit} className="form-layout">
        <div className="form-stack">
          <article className="card">
            <div className="tabs" style={{ marginBottom: 18 }}>
              {controller.steps.map((step, index) => (
                <button key={step} type="button" className={controller.stepIndex === index ? "is-active" : ""} onClick={() => controller.setStepIndex(index)}>
                  {index + 1}. {step}
                </button>
              ))}
            </div>
            <StepPanel controller={controller} />
            <div className="form-actions">
              <button type="button" className="secondary" onClick={controller.onBack} disabled={controller.stepIndex === 0 || controller.loading}>Back</button>
              {isSaveStep ? <button type="submit" className="primary" disabled={!controller.canSave}><Save size={16} /> Save Label Set</button> : <button type="submit" className="primary" disabled={controller.loading}>Next</button>}
            </div>
          </article>
        </div>

        <aside className="form-stack">
          <article className="card">
            <h3>Wizard Snapshot</h3>
            <div className="summary-list">
              <div className="summary-row"><span>Step</span><strong>{controller.stepIndex + 1} / {controller.steps.length}</strong></div>
              <div className="summary-row"><span>Name</span><strong>{controller.form.name || "-"}</strong></div>
              <div className="summary-row"><span>Objective</span><strong>{controller.objectiveLabel}</strong></div>
              <div className="summary-row"><span>Output</span><strong>{controller.outputLabel}</strong></div>
              <div className="summary-row"><span>Classification</span><strong>{controller.isClassificationStepVisible ? "yes" : "no"}</strong></div>
            </div>
          </article>
          <article className="card">
            <h3>Fast Validation</h3>
            {controller.validation.errors.length === 0 ? <p className="muted">No blocking issues.</p> : controller.validation.errors.slice(0, 6).map((item) => <p key={item} className="muted">{item}</p>)}
          </article>
        </aside>
      </form>
    </section>
  );
}
