import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { type FormEvent, useEffect, useMemo, useState } from "react";
import { entitlementMeSchema } from "@/shared/lib/schemas";
import {
  createStrategy,
  getStrategy,
  listStrategyDatasets,
  listStrategyFeatureSets,
  patchStrategy,
  previewStrategy,
  type AuthedFetch
} from "../api/strategies-api";
import {
  deriveDirectionFromEntryRules,
  defaultEntryRule,
  defaultExitRule,
  mapEntryRulesFromSaved,
  mapExitRulesFromSaved,
  toEntryRulePayload,
  toExitRulePayload,
  type EntryRuleDraft,
  type ExitRuleDraft
} from "../lib/strategy-draft";
import {
  readStrategyWorkflowLimitsFromEntitlements,
  type StrategyWorkflowLimits
} from "../lib/strategy-workflow-limits";

type Params = {
  authedFetch: AuthedFetch;
  isLoaded: boolean;
  isSignedIn: boolean;
  strategyId?: string | null;
};

export function useStrategyBuilderController({ authedFetch, isLoaded, isSignedIn, strategyId }: Params) {
  const queryClient = useQueryClient();
  const isEdit = Boolean(strategyId);
  const enabled = isLoaded && isSignedIn;

  const [initialized, setInitialized] = useState(false);
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [datasetId, setDatasetId] = useState("");
  const [featureSetId, setFeatureSetId] = useState("");
  const [entryRules, setEntryRules] = useState<EntryRuleDraft[]>([defaultEntryRule("LONG")]);
  const [exitRules, setExitRules] = useState<ExitRuleDraft[]>([defaultExitRule()]);
  const [statusText, setStatusText] = useState("");
  const [previewHash, setPreviewHash] = useState("");
  const [previewSignature, setPreviewSignature] = useState("");

  const datasetsQuery = useQuery({
    queryKey: ["saved-datasets", "strategy-builder"],
    queryFn: () => listStrategyDatasets(authedFetch),
    enabled
  });
  const featureSetsQuery = useQuery({
    queryKey: ["saved-feature-sets", "strategy-builder"],
    queryFn: () => listStrategyFeatureSets(authedFetch),
    enabled
  });
  const strategyQuery = useQuery({
    queryKey: ["saved-strategy", strategyId || ""],
    queryFn: () => getStrategy(authedFetch, String(strategyId)),
    enabled: enabled && isEdit
  });
  const entitlementQuery = useQuery({
    queryKey: ["entitlements", "me", "strategy-builder"],
    queryFn: () => authedFetch("/api/v1/entitlements/me", { schema: entitlementMeSchema }),
    enabled
  });

  const readyDatasets = useMemo(
    () => (datasetsQuery.data || []).filter((item) => item.status === "ready"),
    [datasetsQuery.data]
  );
  const readyFeatureSets = useMemo(
    () => (featureSetsQuery.data || []).filter((item) => item.status === "ready"),
    [featureSetsQuery.data]
  );

  const selectedDataset = useMemo(
    () => readyDatasets.find((item) => item.id === datasetId) || null,
    [readyDatasets, datasetId]
  );
  const compatibleFeatureSets = useMemo(() => {
    if (!selectedDataset) return [];
    const datasetGroups = new Set(selectedDataset.source_groups);
    return readyFeatureSets.filter((item) => (
      item.required_source_groups.every((group) => datasetGroups.has(group))
    ));
  }, [readyFeatureSets, selectedDataset]);
  const selectedFeatureSet = useMemo(
    () => readyFeatureSets.find((item) => item.id === featureSetId) || null,
    [featureSetId, readyFeatureSets]
  );
  const strategyLimits = useMemo<StrategyWorkflowLimits>(() => {
    return readStrategyWorkflowLimitsFromEntitlements(
      (entitlementQuery.data?.limits || {}) as Record<string, unknown>
    );
  }, [entitlementQuery.data?.limits]);

  const createMutation = useMutation({
    mutationFn: (payload: unknown) => createStrategy(authedFetch, payload),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["saved-strategies"] });
      await queryClient.invalidateQueries({ queryKey: ["usage", "entities"] });
    }
  });
  const patchMutation = useMutation({
    mutationFn: (payload: unknown) => patchStrategy(authedFetch, String(strategyId), payload),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["saved-strategies"] });
      await queryClient.invalidateQueries({ queryKey: ["saved-strategy", strategyId || ""] });
      await queryClient.invalidateQueries({ queryKey: ["usage", "entities"] });
    }
  });
  const previewMutation = useMutation({
    mutationFn: (payload: unknown) => previewStrategy(authedFetch, payload)
  });

  useEffect(() => {
    if (!enabled || initialized) {
      return;
    }
    if (isEdit) {
      const item = strategyQuery.data;
      if (!item) {
        return;
      }
      const loadedEntryRules = mapEntryRulesFromSaved(item.entry_rules);
      const loadedExitRules = mapExitRulesFromSaved(item.exit_rules);
      setName(item.name);
      setDescription(item.description || "");
      setDatasetId(item.dataset_id);
      setFeatureSetId(item.feature_set_id);
      setEntryRules(loadedEntryRules.length > 0 ? loadedEntryRules : [defaultEntryRule("LONG")]);
      setExitRules(loadedExitRules.length > 0 ? loadedExitRules : [defaultExitRule()]);
      setInitialized(true);
      return;
    }

    if (readyDatasets.length > 0) {
      setDatasetId(readyDatasets[0].id);
      setInitialized(true);
    }
  }, [enabled, initialized, isEdit, readyDatasets, strategyQuery.data]);

  useEffect(() => {
    if (!isEdit && readyDatasets.length > 0 && !readyDatasets.some((item) => item.id === datasetId)) {
      setDatasetId(readyDatasets[0].id);
    }
    if (!isEdit && readyDatasets.length === 0 && datasetId) {
      setDatasetId("");
    }
  }, [datasetId, isEdit, readyDatasets]);

  useEffect(() => {
    if (isEdit) {
      return;
    }
    if (!selectedDataset) {
      if (featureSetId) {
        setFeatureSetId("");
      }
      return;
    }
    if (compatibleFeatureSets.length === 0) {
      if (featureSetId) {
        setFeatureSetId("");
      }
      return;
    }
    if (!compatibleFeatureSets.some((item) => item.id === featureSetId)) {
      setFeatureSetId(compatibleFeatureSets[0].id);
    }
  }, [compatibleFeatureSets, featureSetId, isEdit, selectedDataset]);

  const derivedDirection = useMemo(
    () => deriveDirectionFromEntryRules(entryRules),
    [entryRules]
  );
  const directionLabel = derivedDirection;

  const buildPayload = () => ({
    name: name.trim(),
    description: description.trim() || undefined,
    dataset_id: datasetId,
    feature_set_id: featureSetId,
    direction: derivedDirection,
    entry_rules: entryRules.map(toEntryRulePayload),
    exit_rules: exitRules.map(toExitRulePayload)
  });

  const currentSignature = useMemo(() => {
    try {
      return JSON.stringify(buildPayload());
    } catch {
      return "";
    }
  }, [name, description, datasetId, featureSetId, derivedDirection, entryRules, exitRules]);

  const canPreview = Boolean(enabled && datasetId && featureSetId && name.trim() && entryRules.length > 0 && selectedFeatureSet);
  const canSave = Boolean(
    canPreview &&
    previewHash &&
    previewSignature === currentSignature &&
    !createMutation.isPending &&
    !patchMutation.isPending
  );

  const runPreview = async () => {
    setStatusText("");
    if (!canPreview) {
      throw new Error("Strategy fields are missing.");
    }
    const payload = buildPayload();
    const response = await previewMutation.mutateAsync(payload);
    setPreviewHash(response.canonical_strategy_hash);
    setPreviewSignature(JSON.stringify(payload));
    setStatusText(`Preview OK: ${response.canonical_strategy_hash.slice(0, 12)}...`);
  };

  const submit = async () => {
    setStatusText("");
    if (!canSave) {
      throw new Error("To save, get a preview first and do not make changes.");
    }
    const payload = buildPayload();
    if (isEdit) {
      const response = await patchMutation.mutateAsync(payload);
      setStatusText(`Strategy updated: ${response.id}`);
      return;
    }
    const response = await createMutation.mutateAsync(payload);
    setStatusText(`Strategy created: ${response.id}`);
  };

  const onSubmit = async (event: FormEvent) => {
    event.preventDefault();
    try {
      await submit();
    } catch (error) {
      setStatusText(String(error));
    }
  };

  const errorText =
    String(datasetsQuery.error || "") ||
    String(featureSetsQuery.error || "") ||
    String(entitlementQuery.error || "") ||
    String(strategyQuery.error || "") ||
    String(previewMutation.error || "") ||
    String(createMutation.error || "") ||
    String(patchMutation.error || "");

  const loading = (
    datasetsQuery.isLoading ||
    featureSetsQuery.isLoading ||
    entitlementQuery.isLoading ||
    strategyQuery.isLoading ||
    createMutation.isPending ||
    patchMutation.isPending ||
    previewMutation.isPending
  );

  return {
    isEdit,
    loading,
    errorText,
    statusText,
    name,
    setName,
    description,
    setDescription,
    datasetId,
    setDatasetId,
    featureSetId,
    setFeatureSetId,
    directionLabel,
    entryRules,
    setEntryRules,
    exitRules,
    setExitRules,
    featureOptions: selectedFeatureSet?.feature_columns || [],
    readyDatasets,
    compatibleFeatureSets,
    selectedFeatureSet,
    strategyLimits,
    canPreview,
    canSave,
    previewHash,
    runPreview,
    onSubmit
  };
}
