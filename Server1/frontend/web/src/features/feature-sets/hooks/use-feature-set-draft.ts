import { useCallback, useEffect, useMemo, useState, type Dispatch, type SetStateAction } from "react";
import {
  buildFeatureSetDraft,
  featureSetDraftStorageKey,
  parseFeatureSetDraft,
  type FeatureSetDraftPrompt
} from "../lib/feature-set-draft";
import { type FeatureCard } from "../model/types";

type Params = {
  enabled: boolean;
  featureSetId?: string;
  hydrated: boolean;
  name: string;
  description: string;
  cards: FeatureCard[];
  datasetId: string;
  serverUpdatedAt: string | null;
  setName: Dispatch<SetStateAction<string>>;
  setDescription: Dispatch<SetStateAction<string>>;
  setCards: Dispatch<SetStateAction<FeatureCard[]>>;
  setDatasetId: Dispatch<SetStateAction<string>>;
  setStatusText: Dispatch<SetStateAction<string>>;
  invalidatePreview: () => void;
};

export function useFeatureSetDraft(params: Params) {
  const [isDraftDirty, setIsDraftDirty] = useState(false);
  const [draftPrompt, setDraftPrompt] = useState<FeatureSetDraftPrompt | null>(null);
  const [draftCheckedKey, setDraftCheckedKey] = useState("");
  const draftKey = useMemo(() => featureSetDraftStorageKey(params.featureSetId), [params.featureSetId]);
  const markDraftDirty = useCallback(() => setIsDraftDirty(true), []);

  useEffect(() => {
    const canCheck = params.enabled && params.hydrated;
    if (!canCheck || draftCheckedKey === draftKey || typeof window === "undefined") return;
    const draft = parseFeatureSetDraft(window.localStorage.getItem(draftKey));
    setDraftCheckedKey(draftKey);
    if (!draft) return;
    const isStale = Boolean(
      params.featureSetId && params.serverUpdatedAt && draft.serverUpdatedAt !== params.serverUpdatedAt
    );
    setDraftPrompt({
      draft,
      isStale,
      canRestore: !isStale,
      message: isStale ? "Local draft is stale; backend version is loaded." : "Unsaved local draft found."
    });
  }, [draftCheckedKey, draftKey, params.enabled, params.featureSetId, params.hydrated, params.serverUpdatedAt]);

  useEffect(() => {
    if (!isDraftDirty || draftPrompt || typeof window === "undefined") return;
    const timer = window.setTimeout(() => {
      const draft = buildFeatureSetDraft({
        featureSetId: params.featureSetId,
        name: params.name,
        description: params.description,
        cards: params.cards,
        datasetId: params.datasetId,
        serverUpdatedAt: params.serverUpdatedAt
      });
      try {
        window.localStorage.setItem(draftKey, JSON.stringify(draft));
      } catch {
        params.setStatusText("Local draft could not be saved.");
      }
    }, 500);
    return () => window.clearTimeout(timer);
  }, [draftKey, draftPrompt, isDraftDirty, params]);

  const restoreDraft = useCallback(() => {
    if (!draftPrompt?.canRestore) return;
    params.setName(draftPrompt.draft.name);
    params.setDescription(draftPrompt.draft.description);
    if (draftPrompt.draft.cards.length > 0) params.setCards(draftPrompt.draft.cards);
    params.setDatasetId(draftPrompt.draft.datasetId);
    setDraftPrompt(null);
    setIsDraftDirty(true);
    params.invalidatePreview();
    params.setStatusText("Local draft restored.");
  }, [draftPrompt, params]);

  const discardDraft = useCallback(() => {
    if (typeof window !== "undefined") window.localStorage.removeItem(draftKey);
    setDraftPrompt(null);
    params.setStatusText("Local draft discarded.");
  }, [draftKey, params]);

  const clearDraft = useCallback(() => {
    if (typeof window !== "undefined") window.localStorage.removeItem(draftKey);
    setIsDraftDirty(false);
    setDraftPrompt(null);
  }, [draftKey]);

  return { draftPrompt, markDraftDirty, restoreDraft, discardDraft, clearDraft };
}
