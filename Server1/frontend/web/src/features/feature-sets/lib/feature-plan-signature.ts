import { buildFeaturePlanUiSpec } from "./build-feature-plan-ui-spec";
import { deriveFeatureMode } from "./card-factory";
import { type FeatureCard, type FeatureMode } from "../model/types";

function stripUi(value: unknown): unknown {
  if (Array.isArray(value)) {
    return value.map((item) => stripUi(item));
  }
  if (!value || typeof value !== "object") {
    return value;
  }
  const out: Record<string, unknown> = {};
  Object.entries(value as Record<string, unknown>)
    .filter(([key]) => key !== "ui")
    .sort(([a], [b]) => a.localeCompare(b))
    .forEach(([key, item]) => {
      out[key] = stripUi(item);
    });
  return out;
}

function stableJson(value: unknown): string {
  if (Array.isArray(value)) {
    return `[${value.map((item) => stableJson(item)).join(",")}]`;
  }
  if (!value || typeof value !== "object") {
    return JSON.stringify(value);
  }
  const entries = Object.entries(value as Record<string, unknown>).sort(([a], [b]) => a.localeCompare(b));
  return `{${entries.map(([key, item]) => `${JSON.stringify(key)}:${stableJson(item)}`).join(",")}}`;
}

export function createFeaturePlanSignature(input: {
  datasetId: string;
  featureMode: FeatureMode;
  featurePlanUiSpec: unknown;
}) {
  if (!input.datasetId) return "";
  return stableJson({
    dataset_id: input.datasetId,
    feature_mode: input.featureMode,
    feature_plan_ui_spec: stripUi(input.featurePlanUiSpec)
  });
}

export function buildCurrentFeaturePlanSignature(cards: FeatureCard[], datasetId: string) {
  if (!datasetId) return "";
  const featurePlanUiSpec = buildFeaturePlanUiSpec(cards);
  return createFeaturePlanSignature({
    datasetId,
    featureMode: deriveFeatureMode(cards),
    featurePlanUiSpec
  });
}
