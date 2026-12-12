import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { useCallback, useEffect, useMemo, useState } from "react";
import { type FeatureSetPreviewResponse } from "@/shared/lib/schemas";
import { compilePreview, createFeatureSet, getFeatureSet, listPreviewDatasets, patchFeatureSet, previewFeatureSet, type AuthedFetch } from "../api/feature-sets-api";
import { buildFeaturePlanUiSpec } from "../lib/build-feature-plan-ui-spec";
import { buildCreateTemplateNodes, createCard, deriveFeatureMode } from "../lib/card-factory";
import { extractBackendCompileErrors, getErrorMessage, validateCreateCard } from "../lib/card-errors";
import { validateCardsForCompileStep } from "../lib/compile-step";
import { buildCurrentFeaturePlanSignature, createFeaturePlanSignature } from "../lib/feature-plan-signature";
import { parseFeaturePlanUiSpecToCards } from "../lib/parse-feature-plan-ui-spec";
import { type BuiltinFeature, type FeatureCard } from "../model/types";
import { useFeatureSetDraft } from "./use-feature-set-draft";

type Params = {
  authedFetch: AuthedFetch;
  isLoaded: boolean;
  isSignedIn: boolean;
  featureSetId?: string;
};

function randomToken() {
  return Math.random().toString(36).slice(2, 8);
}

function builtinCard(key: BuiltinFeature): FeatureCard {
  return {
    ...createCard(),
    mode: "select",
    builtinKey: key,
    builtinParams: key === "rsi" ? { period: 14 } : {},
    featureName: key,
    nodes: buildCreateTemplateNodes()
  };
}

function customCard(): FeatureCard {
  const token = randomToken();
  return {
    ...createCard(),
    id: `card_${token}`,
    mode: "create",
    featureName: `feature_${token}`,
    nodes: buildCreateTemplateNodes(),
    createCompleted: true,
    createCollapsed: true
  };
}

export function useFeatureSetBuilderController({ authedFetch, isLoaded, isSignedIn, featureSetId }: Params) {
  const router = useRouter();
  const queryClient = useQueryClient();
  const [name, setNameState] = useState("");
  const [description, setDescriptionState] = useState("");
  const [cards, setCards] = useState<FeatureCard[]>([builtinCard("rsi")]);
  const [datasetId, setDatasetIdState] = useState("");
  const [editingWorkflowId, setEditingWorkflowId] = useState<string | null>(null);
  const [statusText, setStatusText] = useState("");
  const [cardErrors, setCardErrors] = useState<Record<string, string>>({});
  const [preview, setPreview] = useState<FeatureSetPreviewResponse | null>(null);
  const [lastPreviewSignature, setLastPreviewSignature] = useState("");
  const [hydratedId, setHydratedId] = useState<string | null>(null);
  const enabled = isLoaded && isSignedIn;

  const datasetsQuery = useQuery({
    queryKey: ["feature-preview-datasets"],
    queryFn: () => listPreviewDatasets(authedFetch),
    enabled
  });
  const editQuery = useQuery({
    queryKey: ["saved-feature-set", featureSetId],
    queryFn: () => getFeatureSet(authedFetch, String(featureSetId)),
    enabled: enabled && Boolean(featureSetId)
  });
  const readyDatasets = useMemo(() => (datasetsQuery.data || []).filter((item) => item.status === "ready"), [datasetsQuery.data]);
  const serverUpdatedAt = editQuery.data?.updated_at || null;

  const invalidatePreview = useCallback(() => {
    setPreview(null);
    setLastPreviewSignature("");
  }, []);
  const { draftPrompt, markDraftDirty, restoreDraft, discardDraft, clearDraft } = useFeatureSetDraft({
    enabled,
    featureSetId,
    hydrated: !featureSetId || hydratedId === featureSetId,
    name,
    description,
    cards,
    datasetId,
    serverUpdatedAt,
    setName: setNameState,
    setDescription: setDescriptionState,
    setCards,
    setDatasetId: setDatasetIdState,
    setStatusText,
    invalidatePreview
  });

  useEffect(() => {
    if (!datasetId && readyDatasets.length > 0) setDatasetIdState(readyDatasets[0].id);
  }, [datasetId, readyDatasets]);

  useEffect(() => {
    if (!featureSetId || !editQuery.data || hydratedId === featureSetId) return;
    setNameState(editQuery.data.name);
    setDescriptionState(editQuery.data.description || "");
    const parsed = parseFeaturePlanUiSpecToCards(editQuery.data.feature_plan_ui_spec);
    if (parsed.ok) {
      setCards(parsed.cards);
      setStatusText("");
    } else {
      setCards([customCard()]);
      setStatusText(`Saved spec could not be opened: ${parsed.message}`);
    }
    setHydratedId(featureSetId);
  }, [editQuery.data, featureSetId, hydratedId]);

  useEffect(() => {
    if (!editingWorkflowId || typeof window === "undefined") return;
    const beforeUnload = (event: BeforeUnloadEvent) => {
      event.preventDefault();
      event.returnValue = "";
    };
    window.addEventListener("beforeunload", beforeUnload);
    return () => window.removeEventListener("beforeunload", beforeUnload);
  }, [editingWorkflowId]);

  const currentPreviewSignature = useMemo(() => {
    try {
      return buildCurrentFeaturePlanSignature(cards, datasetId);
    } catch {
      return "";
    }
  }, [cards, datasetId]);
  const isPreviewFresh = Boolean(preview && currentPreviewSignature && lastPreviewSignature === currentPreviewSignature && preview.validation.status === "valid");
  const isPreviewStale = Boolean(preview && !isPreviewFresh);

  const previewMutation = useMutation({
    mutationFn: async () => {
      if (!datasetId) throw new Error("Preview dataset is required.");
      const validation = validateCardsForCompileStep(cards);
      if (!validation.resolvedFeaturePlanUiSpec) {
        setCardErrors(validation.cardErrors);
        throw new Error("Feature validation failed.");
      }
      const featureMode = deriveFeatureMode(cards);
      const signature = createFeaturePlanSignature({
        datasetId,
        featureMode,
        featurePlanUiSpec: validation.resolvedFeaturePlanUiSpec
      });
      const result = await previewFeatureSet(authedFetch, {
        dataset_id: datasetId,
        feature_mode: featureMode,
        feature_plan_ui_spec: validation.resolvedFeaturePlanUiSpec,
        limit: 200
      });
      return { result, signature };
    },
    onSuccess: ({ result, signature }) => {
      setPreview(result);
      setLastPreviewSignature(signature);
      setStatusText("Preview computed.");
      setCardErrors({});
    },
    onError: (error) => {
      const extracted = extractBackendCompileErrors(error, cards);
      if (Object.keys(extracted).length > 0) setCardErrors(extracted);
      setStatusText(getErrorMessage(error));
    }
  });

  const saveMutation = useMutation({
    mutationFn: async () => {
      const validation = validateCardsForCompileStep(cards);
      if (!validation.resolvedFeaturePlanUiSpec) {
        setCardErrors(validation.cardErrors);
        throw new Error("Feature validation failed.");
      }
      const signature = createFeaturePlanSignature({
        datasetId,
        featureMode: deriveFeatureMode(cards),
        featurePlanUiSpec: validation.resolvedFeaturePlanUiSpec
      });
      if (!preview || !signature || signature !== lastPreviewSignature || preview.validation.status !== "valid") {
        throw new Error("Compile & Preview must succeed before saving.");
      }
      const payload = {
        name: name.trim(),
        description: description.trim() || null,
        feature_mode: deriveFeatureMode(cards),
        feature_plan_ui_spec: validation.resolvedFeaturePlanUiSpec
      };
      return featureSetId ? patchFeatureSet(authedFetch, featureSetId, payload) : createFeatureSet(authedFetch, payload);
    },
    onSuccess: async (saved) => {
      clearDraft();
      await queryClient.invalidateQueries({ queryKey: ["saved-feature-sets"] });
      setStatusText(featureSetId ? "Feature set updated. Redirecting..." : "Feature set saved. Redirecting...");
      setCardErrors({});
      const savedId = String(saved?.id || "").trim();
      if (savedId) {
        router.push(`/features/${savedId}`);
      } else {
        router.push("/features");
      }
    },
    onError: (error) => {
      const extracted = extractBackendCompileErrors(error, cards);
      if (Object.keys(extracted).length > 0) setCardErrors(extracted);
      setStatusText(getErrorMessage(error));
    }
  });

  const validateAndApplyWorkflow = async (card: FeatureCard) => {
    const validationError = validateCreateCard(card);
    if (validationError) {
      setCardErrors((prev) => ({ ...prev, [card.id]: validationError }));
      throw new Error(validationError);
    }
    try {
      await compilePreview(authedFetch, {
        feature_mode: "create",
        feature_plan_ui_spec: buildFeaturePlanUiSpec([card])
      });
      setCards((current) => current.map((item) => (item.id === card.id ? card : item)));
      setCardErrors((prev) => {
        const next = { ...prev };
        delete next[card.id];
        return next;
      });
      setEditingWorkflowId(null);
      markDraftDirty();
      invalidatePreview();
    } catch (error) {
      const extracted = extractBackendCompileErrors(error, [card]);
      const message = extracted[card.id] || getErrorMessage(error);
      setCardErrors((prev) => ({ ...prev, [card.id]: message }));
      throw new Error(message);
    }
  };

  const setName = (value: string) => {
    setNameState(value);
    markDraftDirty();
  };
  const setDescription = (value: string) => {
    setDescriptionState(value);
    markDraftDirty();
  };
  const setDatasetId = (value: string) => {
    setDatasetIdState(value);
    markDraftDirty();
    invalidatePreview();
  };
  const updateCard = (cardId: string, patch: Partial<FeatureCard>) => {
    setCards((current) => current.map((item) => (item.id === cardId ? { ...item, ...patch } : item)));
    markDraftDirty();
    invalidatePreview();
  };
  const deleteCard = (cardId: string) => {
    setCards((current) => current.filter((item) => item.id !== cardId));
    markDraftDirty();
    invalidatePreview();
  };
  const clearAllCards = () => {
    setCards([]);
    markDraftDirty();
    invalidatePreview();
  };
  const addBuiltin = (key: BuiltinFeature, params?: Record<string, string | number | boolean>, featureName?: string) => {
    setCards((current) => [...current, { ...builtinCard(key), builtinParams: params || builtinCard(key).builtinParams, featureName: featureName || String(key) }]);
    markDraftDirty();
    invalidatePreview();
  };
  const addCustom = () => {
    const card = customCard();
    setCards((current) => [...current, card]);
    setEditingWorkflowId(card.id);
    markDraftDirty();
    invalidatePreview();
  };
  const runPrimaryAction = () => {
    setStatusText("");
    if (isPreviewFresh) saveMutation.mutate();
    else previewMutation.mutate();
  };

  const activePreview = isPreviewFresh ? preview : null;
  const validationStatus = Object.keys(cardErrors).length ? "invalid" : isPreviewStale ? "stale" : activePreview?.validation.status || "";
  const maxLookback = activePreview?.max_lookback_bars || editQuery.data?.max_lookback_bars || 0;
  const groups = activePreview?.required_source_groups || editQuery.data?.required_source_groups || [];
  const featureColumns = activePreview?.feature_columns || cards.map((card) => card.featureName || card.builtinKey);
  const editingCard = cards.find((card) => card.id === editingWorkflowId) || null;
  const loading = datasetsQuery.isLoading || editQuery.isLoading || saveMutation.isPending || previewMutation.isPending;
  const errorText = getErrorMessage(datasetsQuery.error || "") || getErrorMessage(editQuery.error || "");
  const primaryActionLabel = isPreviewFresh ? (featureSetId ? "Update Feature Set" : "Save Feature Set") : "Compile & Preview";
  const primaryActionDisabled = !enabled || loading || (isPreviewFresh ? !name.trim() : !datasetId);

  return {
    name, setName, description, setDescription, cards, datasetId, setDatasetId, readyDatasets, preview,
    statusText, cardErrors, loading, errorText, featureSetId, editingWorkflowId, editingCard, validationStatus,
    maxLookback, groups, featureColumns, addBuiltin, addCustom, updateCard, deleteCard, clearAllCards, validateAndApplyWorkflow,
    setEditingWorkflowId, runPrimaryAction, primaryActionLabel, primaryActionDisabled, isPreviewStale, draftPrompt,
    restoreDraft, discardDraft
  };
}
