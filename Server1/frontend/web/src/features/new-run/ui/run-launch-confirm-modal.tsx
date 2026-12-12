"use client";

import { CheckCircle2, X } from "lucide-react";
import { type ReactNode } from "react";
import { useEffect, useMemo, useState } from "react";
import { type RunLaunchPreview } from "@/shared/lib/schemas";
import { Tabs } from "@/shared/ui/ds/tabs";

type RunLaunchConfirmModalProps = {
  preview: RunLaunchPreview | null;
  open: boolean;
  confirming: boolean;
  errorText?: string;
  onCancel: () => void;
  onConfirm: () => void;
};

type TabKey = "overview" | "dataset" | "features" | "labels" | "strategy" | "model" | "settings" | "config";

function valueText(value: unknown): string {
  if (value === null || value === undefined || value === "") return "-";
  if (typeof value === "boolean") return value ? "on" : "off";
  if (typeof value === "number") return Number.isFinite(value) ? String(value) : "-";
  if (typeof value === "string") return value;
  if (Array.isArray(value)) return value.length === 0 ? "-" : value.join(", ");
  return JSON.stringify(value);
}

function Row({ label, value }: { label: string; value: unknown }) {
  return (
    <div className="launch-confirm__row">
      <span>{label}</span>
      <strong>{valueText(value)}</strong>
    </div>
  );
}

function JsonBlock({ value }: { value: unknown }) {
  return <pre className="launch-confirm__pre">{JSON.stringify(value ?? {}, null, 2)}</pre>;
}

function KeyValueList({ data, omit = [] }: { data: Record<string, unknown>; omit?: string[] }) {
  const omitSet = new Set(omit);
  const entries = Object.entries(data).filter(([key]) => !omitSet.has(key));
  if (entries.length === 0) return <p className="muted">No details.</p>;
  return (
    <div className="launch-confirm__rows">
      {entries.map(([key, value]) => <Row key={key} label={key.replaceAll("_", " ")} value={value} />)}
    </div>
  );
}

function OverviewTab({ preview }: { preview: RunLaunchPreview }) {
  return (
    <div className="launch-confirm__grid">
      <section>
        <h4>Summary</h4>
        <KeyValueList data={preview.summary} />
      </section>
      <section>
        <h4>Validation</h4>
        <div className="launch-confirm__checks">
          {preview.validation.checks.map((check) => (
            <div key={check.key} className="launch-confirm__check">
              <CheckCircle2 size={16} />
              <div>
                <strong>{check.label}</strong>
                <span>{check.message || check.status}</span>
              </div>
            </div>
          ))}
        </div>
      </section>
      {preview.estimate_profile ? (
        <section>
          <h4>Estimate</h4>
          <div className="launch-confirm__rows">
            <Row label="Complexity" value={preview.estimate_profile.complexity_tier} />
            <Row label="Runtime" value={`${preview.estimate_profile.estimated_runtime_min_minutes}-${preview.estimate_profile.estimated_runtime_max_minutes} min`} />
            <Row label="Score" value={preview.estimate_profile.complexity_score} />
          </div>
        </section>
      ) : null}
    </div>
  );
}

function FeaturesTab({ featureSet }: { featureSet: Record<string, unknown> }) {
  const columns = Array.isArray(featureSet.feature_columns) ? featureSet.feature_columns : [];
  return (
    <div className="launch-confirm__stack">
      <KeyValueList data={featureSet} omit={["feature_plan_ui_spec", "canonical_plan_payload", "feature_columns"]} />
      <section>
        <h4>Feature Columns</h4>
        <div className="launch-confirm__chips">
          {columns.length > 0 ? columns.map((item) => <span key={String(item)}>{String(item)}</span>) : <span>-</span>}
        </div>
      </section>
      <section>
        <h4>Feature Plan</h4>
        <JsonBlock value={featureSet.canonical_plan_payload ?? featureSet.feature_plan_ui_spec} />
      </section>
    </div>
  );
}

function StrategyTab({ strategy }: { strategy: Record<string, unknown> }) {
  return (
    <div className="launch-confirm__stack">
      <KeyValueList data={strategy} omit={["canonical_strategy_payload", "entry_rules", "exit_rules"]} />
      <section>
        <h4>Entry Rules</h4>
        <JsonBlock value={strategy.entry_rules ?? strategy.canonical_strategy_payload} />
      </section>
      <section>
        <h4>Exit Rules</h4>
        <JsonBlock value={strategy.exit_rules ?? []} />
      </section>
    </div>
  );
}

function SettingsTab({ execution }: { execution: Record<string, unknown> }) {
  return (
    <div className="launch-confirm__stack">
      <section>
        <h4>Request</h4>
        <JsonBlock value={{ decision: execution.decision_request, paperbroker: execution.paperbroker_request }} />
      </section>
      <section>
        <h4>Execution Policy</h4>
        <JsonBlock value={execution.policy} />
      </section>
      <section>
        <h4>Options</h4>
        <JsonBlock value={{ optimizer: execution.optimizer, shap: execution.shap, notify_on_completion: execution.notify_on_completion }} />
      </section>
    </div>
  );
}

export function RunLaunchConfirmModal({
  preview,
  open,
  confirming,
  errorText = "",
  onCancel,
  onConfirm
}: RunLaunchConfirmModalProps) {
  const tabs = useMemo(() => {
    const items: Array<{ id: TabKey; label: string }> = [
      { id: "overview", label: "Overview" },
      { id: "dataset", label: "Dataset" },
      { id: "features", label: "Features" }
    ];
    if (preview?.strategy) items.push({ id: "strategy", label: "Strategy" });
    if (preview?.label_set) items.push({ id: "labels", label: "Labels" });
    if (preview?.model) items.push({ id: "model", label: "Model" });
    items.push({ id: "settings", label: "Run Settings" }, { id: "config", label: "Run Config" });
    return items;
  }, [preview]);
  const [active, setActive] = useState<TabKey>("overview");
  useEffect(() => {
    if (!tabs.some((tab) => tab.id === active)) {
      setActive("overview");
    }
  }, [active, tabs]);
  if (!open || !preview) return null;

  const content = {
    overview: <OverviewTab preview={preview} />,
    dataset: <KeyValueList data={preview.dataset} />,
    features: <FeaturesTab featureSet={preview.feature_set} />,
    labels: preview.label_set ? <><KeyValueList data={preview.label_set} omit={["label_spec"]} /><JsonBlock value={preview.label_set.label_spec} /></> : null,
    strategy: preview.strategy ? <StrategyTab strategy={preview.strategy} /> : null,
    model: preview.model ? <><KeyValueList data={preview.model} omit={["modeltrainer"]} /><JsonBlock value={preview.model.modeltrainer} /></> : null,
    settings: <SettingsTab execution={preview.execution} />,
    config: <div className="launch-confirm__stack"><Row label="Config Hash" value={preview.config.config_hash || "generated on confirm"} /><JsonBlock value={preview.config} /></div>
  } satisfies Record<TabKey, ReactNode>;

  return (
    <div className="launch-confirm" role="dialog" aria-modal="true" aria-label="Confirm run launch">
      <div className="launch-confirm__panel">
        <header className="launch-confirm__header">
          <div>
            <h3>Confirm Run Launch</h3>
            <p className="muted">Review the exact launch package before the run is queued.</p>
          </div>
          <button className="icon-button" type="button" onClick={onCancel} aria-label="Close"><X size={18} /></button>
        </header>
        <Tabs tabs={tabs} active={active} onChange={(id) => setActive(id as TabKey)} variant="pills" />
        <main className="launch-confirm__body">{content[active]}</main>
        {errorText ? <div className="launch-confirm__error">{errorText}</div> : null}
        <footer className="launch-confirm__footer">
          <button type="button" className="secondary" onClick={onCancel} disabled={confirming}>Cancel</button>
          <button type="button" className="primary" onClick={onConfirm} disabled={confirming}>
            {confirming ? "Launching..." : "Confirm & Start Run"}
          </button>
        </footer>
      </div>
    </div>
  );
}
