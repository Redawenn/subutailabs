"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { BrainCircuit, Save, SlidersHorizontal } from "lucide-react";
import { useRouter } from "next/navigation";
import { useState, type FormEvent } from "react";
import { entitlementMeSchema } from "@/shared/lib/schemas";
import { useAuthedApi } from "@/shared/lib/use-authed-api";
import { PageHeader } from "@/shared/ui/page-header";
import { createModel } from "../api/models-api";

type ModelForm = {
  name: string;
  model_type: string;
  description: string;
  objective: string;
  validation_strategy: string;
  preset_key: "fast" | "balanced" | "deeper";
  learning_rate: string;
  n_estimators: string;
  num_leaves: string;
  max_depth: string;
  min_child_samples: string;
  subsample: string;
  colsample_bytree: string;
  reg_lambda: string;
};

const DEFAULT_FORM: ModelForm = {
  name: "LightGBM directional baseline",
  model_type: "LightGBM",
  description: "Reusable LightGBM training profile",
  objective: "binary_classification",
  validation_strategy: "walk_forward",
  preset_key: "balanced",
  learning_rate: "0.05",
  n_estimators: "500",
  num_leaves: "31",
  max_depth: "-1",
  min_child_samples: "20",
  subsample: "0.9",
  colsample_bytree: "0.9",
  reg_lambda: "1"
};

const PRESET_OPTIONS: Array<{ key: "fast" | "balanced" | "deeper"; label: string; description: string }> = [
  { key: "fast", label: "Fast", description: "Lower compute, quicker feedback." },
  { key: "balanced", label: "Balanced", description: "Balanced quality and speed." },
  { key: "deeper", label: "Deeper", description: "Heavier configuration for richer fitting." }
];

function numberPayload(form: ModelForm) {
  return {
    learning_rate: Number(form.learning_rate),
    n_estimators: Number(form.n_estimators),
    num_leaves: Number(form.num_leaves),
    max_depth: Number(form.max_depth),
    min_child_samples: Number(form.min_child_samples),
    subsample: Number(form.subsample),
    colsample_bytree: Number(form.colsample_bytree),
    reg_lambda: Number(form.reg_lambda)
  };
}

export function NewModelScreen() {
  const { authedFetch, isLoaded, isSignedIn } = useAuthedApi();
  const queryClient = useQueryClient();
  const router = useRouter();
  const [form, setForm] = useState<ModelForm>(DEFAULT_FORM);
  const [message, setMessage] = useState("");
  const setField = <K extends keyof ModelForm>(key: K, value: ModelForm[K]) => {
    setForm((prev) => ({ ...prev, [key]: value }));
  };

  const entitlementQuery = useQuery({
    queryKey: ["entitlements", "me", "new-model"],
    queryFn: () => authedFetch("/api/v1/entitlements/me", { schema: entitlementMeSchema }),
    enabled: isLoaded && isSignedIn
  });
  const entitlementLoading = isLoaded && isSignedIn && entitlementQuery.isLoading;
  const hyperparamTier = String((entitlementQuery.data?.limits as Record<string, unknown> | undefined)?.hyperparam_tier || "").trim().toLowerCase();
  const isPresetOnly = hyperparamTier === "preset_only";

  const mutation = useMutation({
    mutationFn: () => createModel(authedFetch, {
      name: form.name.trim(),
      description: form.description.trim() || null,
      model_type: form.model_type,
      objective: form.objective,
      validation_strategy: form.validation_strategy,
      preset_key: isPresetOnly ? form.preset_key : undefined,
      modeltrainer: isPresetOnly ? {} : { lightgbm_params: numberPayload(form) }
    }),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["saved-models"] });
      router.push("/models");
    },
    onError: (error) => setMessage(String(error))
  });

  const onSubmit = async (event: FormEvent) => {
    event.preventDefault();
    setMessage("");
    try {
      await mutation.mutateAsync();
    } catch {
      // onError owns the user-visible message.
    }
  };

  const estimatedComplexity = isPresetOnly
    ? form.preset_key === "fast"
      ? "Low"
      : form.preset_key === "balanced"
        ? "Medium"
        : "High"
    : "Medium";
  const estimatedTrainingSpeed = isPresetOnly
    ? form.preset_key === "fast"
      ? "Fast"
      : form.preset_key === "balanced"
        ? "Balanced"
        : "Slow"
    : "Balanced";

  return (
    <section className="app-page">
      <PageHeader
        backLink={{ href: "/models", label: "Back to models" }}
        title="New Model"
        description="Create a ready LightGBM profile. Dataset selection happens later in New Run."
      />

      {!isLoaded ? <div className="card muted">Auth loading...</div> : null}
      {isLoaded && !isSignedIn ? <div className="card muted">Sign in required.</div> : null}
      {entitlementQuery.error ? <div className="card muted">{String(entitlementQuery.error)}</div> : null}
      {message ? <div className="card muted">{message}</div> : null}

      <form className="form-layout" onSubmit={onSubmit}>
        <div className="form-stack">
          <article className="card">
            <h3><BrainCircuit size={18} /> Model Profile</h3>
            <div className="form-grid">
              <label>Model Name<input value={form.name} onChange={(event) => setField("name", event.target.value)} /></label>
              <label>Model Type<select value={form.model_type} onChange={(event) => setField("model_type", event.target.value)}><option value="LightGBM">LightGBM</option></select></label>
              <label>Objective<select value={form.objective} onChange={(event) => setField("objective", event.target.value)}><option value="binary_classification">Binary Classification</option><option value="multiclass_classification">Multi-Class Classification</option><option value="regression">Regression</option></select></label>
              <label>Validation Strategy<select value={form.validation_strategy} onChange={(event) => setField("validation_strategy", event.target.value)}><option value="walk_forward">Walk Forward</option><option value="holdout">Holdout</option></select></label>
            </div>
            <label style={{ marginTop: 18 }}>Description<textarea value={form.description} onChange={(event) => setField("description", event.target.value)} /></label>
          </article>

          <article className="card">
            <h3><SlidersHorizontal size={18} /> Preset Profile</h3>
            <p className="muted">Preset profiles are available on all plans.</p>
            <div className="summary-list" style={{ marginTop: 10 }}>
              {PRESET_OPTIONS.map((item) => (
                <label key={item.key} className="summary-row" style={{ cursor: "pointer" }}>
                  <span>
                    <input
                      type="radio"
                      name="model-preset"
                      value={item.key}
                      checked={form.preset_key === item.key}
                      onChange={(event) => setField("preset_key", event.target.value as ModelForm["preset_key"])}
                      style={{ marginRight: 8 }}
                    />
                    {item.label}
                  </span>
                  <strong>{item.description}</strong>
                </label>
              ))}
            </div>
          </article>

          <article className="card">
            <h3><SlidersHorizontal size={18} /> Hyperparameters</h3>
            {entitlementLoading ? <p className="muted">Loading plan permissions...</p> : null}
            {isPresetOnly ? <p className="muted">Editable hyperparameters are unavailable on your current plan.</p> : null}
            <div className="form-grid three">
              <label>learning_rate<input value={form.learning_rate} onChange={(event) => setField("learning_rate", event.target.value)} disabled={entitlementLoading || isPresetOnly} title={isPresetOnly ? "Available on Starter or higher." : ""} /></label>
              <label>n_estimators<input value={form.n_estimators} onChange={(event) => setField("n_estimators", event.target.value)} disabled={entitlementLoading || isPresetOnly} title={isPresetOnly ? "Available on Starter or higher." : ""} /></label>
              <label>num_leaves<input value={form.num_leaves} onChange={(event) => setField("num_leaves", event.target.value)} disabled={entitlementLoading || isPresetOnly} title={isPresetOnly ? "Available on Starter or higher." : ""} /></label>
              <label>max_depth<input value={form.max_depth} onChange={(event) => setField("max_depth", event.target.value)} disabled={entitlementLoading || isPresetOnly} title={isPresetOnly ? "Available on Starter or higher." : ""} /></label>
              <label>min_child_samples<input value={form.min_child_samples} onChange={(event) => setField("min_child_samples", event.target.value)} disabled={entitlementLoading || isPresetOnly} title={isPresetOnly ? "Available on Starter or higher." : ""} /></label>
              <label>subsample<input value={form.subsample} onChange={(event) => setField("subsample", event.target.value)} disabled={entitlementLoading || isPresetOnly} title={isPresetOnly ? "Available on Starter or higher." : ""} /></label>
              <label>colsample_bytree<input value={form.colsample_bytree} onChange={(event) => setField("colsample_bytree", event.target.value)} disabled={entitlementLoading || isPresetOnly} title={isPresetOnly ? "Available on Starter or higher." : ""} /></label>
              <label>reg_lambda<input value={form.reg_lambda} onChange={(event) => setField("reg_lambda", event.target.value)} disabled={entitlementLoading || isPresetOnly} title={isPresetOnly ? "Available on Starter or higher." : ""} /></label>
            </div>
          </article>
        </div>

        <aside className="form-stack">
          <article className="card">
            <h3>Training Profile</h3>
            <div className="summary-list">
              <div className="summary-row"><span>Type</span><strong>{form.model_type}</strong></div>
              <div className="summary-row"><span>Objective</span><strong>{form.objective}</strong></div>
              <div className="summary-row"><span>Validation</span><strong>{form.validation_strategy}</strong></div>
              <div className="summary-row"><span>Hyperparam Mode</span><strong>{entitlementLoading ? "loading" : isPresetOnly ? "preset_only" : "editable"}</strong></div>
              {isPresetOnly ? <div className="summary-row"><span>Preset</span><strong>{form.preset_key}</strong></div> : null}
              <div className="summary-row"><span>Status</span><strong>ready</strong></div>
            </div>
          </article>
          <article className="card">
            <h3>Estimated Training Profile</h3>
            <div className="summary-list">
              <div className="summary-row"><span>Complexity</span><strong>{estimatedComplexity}</strong></div>
              <div className="summary-row"><span>Training Speed</span><strong>{estimatedTrainingSpeed}</strong></div>
            </div>
          </article>
          <article className="card">
            <p className="muted">Optimizer and SHAP toggles are intentionally not exposed here. Engine receives a compact LightGBM config.</p>
            <div className="form-actions"><button className="primary" disabled={mutation.isPending || entitlementQuery.isLoading || !isSignedIn} type="submit"><Save size={16} /> Save Model</button></div>
          </article>
        </aside>
      </form>
    </section>
  );
}
