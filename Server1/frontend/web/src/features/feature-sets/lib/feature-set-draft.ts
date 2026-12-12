import { type FeatureCard } from "../model/types";

export type FeatureSetDraft = {
  schemaVersion: 1;
  featureSetId: string;
  name: string;
  description: string;
  cards: FeatureCard[];
  datasetId: string;
  savedAt: string;
  serverUpdatedAt: string | null;
};

export type FeatureSetDraftPrompt = {
  draft: FeatureSetDraft;
  canRestore: boolean;
  isStale: boolean;
  message: string;
};

const DRAFT_SCHEMA_VERSION = 1;

function isRecord(value: unknown): value is Record<string, unknown> {
  return Boolean(value) && typeof value === "object" && !Array.isArray(value);
}

export function featureSetDraftStorageKey(featureSetId?: string) {
  return `subutai.featureSetDraft.v1:${featureSetId || "new"}`;
}

export function buildFeatureSetDraft(input: {
  featureSetId?: string;
  name: string;
  description: string;
  cards: FeatureCard[];
  datasetId: string;
  serverUpdatedAt?: string | null;
}): FeatureSetDraft {
  return {
    schemaVersion: DRAFT_SCHEMA_VERSION,
    featureSetId: input.featureSetId || "new",
    name: input.name,
    description: input.description,
    cards: input.cards,
    datasetId: input.datasetId,
    savedAt: new Date().toISOString(),
    serverUpdatedAt: input.serverUpdatedAt || null
  };
}

export function parseFeatureSetDraft(raw: string | null): FeatureSetDraft | null {
  if (!raw) return null;
  try {
    const parsed: unknown = JSON.parse(raw);
    if (!isRecord(parsed) || parsed.schemaVersion !== DRAFT_SCHEMA_VERSION) return null;
    if (!Array.isArray(parsed.cards)) return null;
    return {
      schemaVersion: DRAFT_SCHEMA_VERSION,
      featureSetId: String(parsed.featureSetId || "new"),
      name: String(parsed.name || ""),
      description: String(parsed.description || ""),
      cards: parsed.cards as FeatureCard[],
      datasetId: String(parsed.datasetId || ""),
      savedAt: String(parsed.savedAt || ""),
      serverUpdatedAt: parsed.serverUpdatedAt ? String(parsed.serverUpdatedAt) : null
    };
  } catch {
    return null;
  }
}
