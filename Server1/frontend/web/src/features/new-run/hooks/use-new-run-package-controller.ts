import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { type FormEvent, useEffect, useMemo, useRef, useState } from "react";
import { entitlementMeSchema, type RunLaunchPreview } from "@/shared/lib/schemas";
import { generateIdempotencyKey } from "@/shared/lib/idempotency";
import {
  createRunFromPackage,
  estimateRunProfile,
  getSavedDatasets,
  getSavedFeatureSets,
  getSavedLabelSets,
  getSavedModels,
  previewRunFromPackage,
  previewFeatureSetForRun,
  type AuthedFetch
} from "../api/package-run-api";
import { expectedModelObjective, isLabelHorizonCompatible, parseRequiredNumber, readCapabilityBool } from "../lib/run-form-utils";

type UseNewRunPackageControllerParams = {
  authedFetch: AuthedFetch;
  isLoaded: boolean;
  isSignedIn: boolean;
};

export function useNewRunPackageController({ authedFetch, isLoaded, isSignedIn }: UseNewRunPackageControllerParams) {
  const queryClient = useQueryClient();
  const router = useRouter();
  const [runName, setRunName] = useState("");
  const [notes, setNotes] = useState("");
  const [datasetId, setDatasetId] = useState("");
  const [featureSetId, setFeatureSetId] = useState("");
  const [labelSetId, setLabelSetId] = useState("");
  const [modelId, setModelId] = useState("");
  const [notifyOnCompletion, setNotifyOnCompletion] = useState(true);
  const [minExpectedNetReturnPct, setMinExpectedNetReturnPct] = useState("0.01");
  const [minSignalStrength, setMinSignalStrength] = useState("0.5");
  const [minConfidence, setMinConfidence] = useState("0.5");
  const [uncertaintyFloorPct, setUncertaintyFloorPct] = useState("0.01");
  const [commissionPct, setCommissionPct] = useState("0.10");
  const [spreadPct, setSpreadPct] = useState("0.01");
  const [slippagePct, setSlippagePct] = useState("0.02");
  const [initialBalance, setInitialBalance] = useState("10000");
  const [equityFraction, setEquityFraction] = useState("0.10");
  const [leverage, setLeverage] = useState("1");
  const [optimizerEnabled, setOptimizerEnabled] = useState(false);
  const [optimizerMaxRuns, setOptimizerMaxRuns] = useState("10");
  const [optimizerSeed, setOptimizerSeed] = useState("");
  const [shapEnabled, setShapEnabled] = useState(false);
  const [statusText, setStatusText] = useState("");
  const [confirmationPreview, setConfirmationPreview] = useState<RunLaunchPreview | null>(null);
  const [confirmationPayload, setConfirmationPayload] = useState<unknown | null>(null);
  const [confirmationErrorText, setConfirmationErrorText] = useState("");
  const activeIdempotencyKeyRef = useRef<string | null>(null);
  const queriesEnabled = isLoaded && isSignedIn;

  const datasetsQuery = useQuery({ queryKey: ["saved-datasets"], queryFn: () => getSavedDatasets(authedFetch), enabled: queriesEnabled });
  const featureSetsQuery = useQuery({ queryKey: ["saved-feature-sets"], queryFn: () => getSavedFeatureSets(authedFetch), enabled: queriesEnabled });
  const labelSetsQuery = useQuery({ queryKey: ["saved-label-sets"], queryFn: () => getSavedLabelSets(authedFetch), enabled: queriesEnabled });
  const modelsQuery = useQuery({ queryKey: ["saved-models"], queryFn: () => getSavedModels(authedFetch), enabled: queriesEnabled });
  const entitlementQuery = useQuery({
    queryKey: ["entitlements", "me", "new-run-advanced"],
    queryFn: () => authedFetch("/api/v1/entitlements/me", { schema: entitlementMeSchema }),
    enabled: queriesEnabled
  });
  const createRunMutation = useMutation({
    mutationFn: ({ payload, idempotencyKey }: { payload: unknown; idempotencyKey: string }) =>
      createRunFromPackage(authedFetch, payload, idempotencyKey),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["runs"] });
      await queryClient.invalidateQueries({ queryKey: ["overview"] });
    }
  });
  const previewRunMutation = useMutation({
    mutationFn: (payload: unknown) => previewRunFromPackage(authedFetch, payload)
  });

  const readyDatasets = useMemo(() => (datasetsQuery.data || []).filter((item) => item.status === "ready"), [datasetsQuery.data]);
  const readyFeatureSets = useMemo(() => (featureSetsQuery.data || []).filter((item) => item.status === "ready"), [featureSetsQuery.data]);
  const readyLabelSets = useMemo(() => (labelSetsQuery.data || []).filter((item) => item.status === "ready"), [labelSetsQuery.data]);
  const readyModels = useMemo(() => (modelsQuery.data || []).filter((item) => item.status === "ready"), [modelsQuery.data]);
  const allowShap = useMemo(
    () => readCapabilityBool((entitlementQuery.data?.capabilities || {}) as Record<string, unknown>, "allow_shap"),
    [entitlementQuery.data?.capabilities]
  );
  const allowOptimizer = useMemo(
    () => readCapabilityBool((entitlementQuery.data?.capabilities || {}) as Record<string, unknown>, "allow_optimizer"),
    [entitlementQuery.data?.capabilities]
  );
  const shapPlanLoading = Boolean(queriesEnabled && entitlementQuery.isLoading);
  const optimizerPlanLoading = Boolean(queriesEnabled && entitlementQuery.isLoading);
  const optimizerToggleDisabled = Boolean(optimizerPlanLoading || !allowOptimizer);
  const shapToggleDisabled = Boolean(shapPlanLoading || !allowShap || optimizerEnabled);

  useEffect(() => {
    if (optimizerEnabled && shapEnabled) {
      setShapEnabled(false);
    }
  }, [optimizerEnabled, shapEnabled]);

  useEffect(() => {
    if (!allowOptimizer && optimizerEnabled) {
      setOptimizerEnabled(false);
    }
  }, [allowOptimizer, optimizerEnabled]);

  useEffect(() => {
    if (!allowShap && shapEnabled) {
      setShapEnabled(false);
    }
  }, [allowShap, shapEnabled]);

  useEffect(() => {
    if (readyDatasets.length === 0) {
      setDatasetId("");
    } else if (!readyDatasets.some((item) => item.id === datasetId)) {
      setDatasetId(readyDatasets[0].id);
    }
  }, [datasetId, readyDatasets]);

  const selectedDataset = useMemo(() => readyDatasets.find((item) => item.id === datasetId) || null, [readyDatasets, datasetId]);

  const compatibleFeatureSets = useMemo(() => {
    if (!selectedDataset) {
      return [];
    }
    const datasetGroups = new Set(selectedDataset.source_groups);
    return readyFeatureSets.filter((featureSet) => featureSet.required_source_groups.every((group) => datasetGroups.has(group)));
  }, [readyFeatureSets, selectedDataset]);

  useEffect(() => {
    if (compatibleFeatureSets.length === 0) {
      setFeatureSetId("");
    } else if (!compatibleFeatureSets.some((item) => item.id === featureSetId)) {
      setFeatureSetId(compatibleFeatureSets[0].id);
    }
  }, [compatibleFeatureSets, featureSetId]);

  const compatibleLabelSets = useMemo(() => {
    if (!selectedDataset) {
      return [];
    }
    const datasetGroups = new Set(selectedDataset.source_groups);
    return readyLabelSets.filter((labelSet) => {
      if (!isLabelHorizonCompatible(labelSet.label_spec, selectedDataset.timeframe)) {
        return false;
      }
      return labelSet.required_source_groups.every((group) => datasetGroups.has(group));
    });
  }, [readyLabelSets, selectedDataset]);

  useEffect(() => {
    if (compatibleLabelSets.length === 0) {
      setLabelSetId("");
    } else if (!compatibleLabelSets.some((item) => item.id === labelSetId)) {
      setLabelSetId(compatibleLabelSets[0].id);
    }
  }, [compatibleLabelSets, labelSetId]);

  const selectedFeatureSet = useMemo(() => readyFeatureSets.find((item) => item.id === featureSetId) || null, [readyFeatureSets, featureSetId]);
  const featurePreviewQuery = useQuery({
    queryKey: ["new-run-feature-preview", selectedDataset?.id || "", selectedFeatureSet?.id || ""],
    enabled: Boolean(queriesEnabled && selectedDataset && selectedFeatureSet),
    queryFn: () => previewFeatureSetForRun(authedFetch, {
      dataset_id: selectedDataset!.id,
      feature_mode: selectedFeatureSet!.feature_mode,
      feature_plan_ui_spec: selectedFeatureSet!.feature_plan_ui_spec,
      limit: 5
    })
  });
  const selectedLabelSet = useMemo(() => readyLabelSets.find((item) => item.id === labelSetId) || null, [readyLabelSets, labelSetId]);
  const expectedModelObjectiveForSelectedLabel = useMemo(
    () => (selectedLabelSet ? expectedModelObjective(selectedLabelSet.output_format) : ""),
    [selectedLabelSet]
  );
  const compatibleModels = useMemo(() => {
    if (!expectedModelObjectiveForSelectedLabel) {
      return readyModels;
    }
    return readyModels.filter((model) => String(model.objective || "").trim().toLowerCase() === expectedModelObjectiveForSelectedLabel);
  }, [readyModels, expectedModelObjectiveForSelectedLabel]);

  useEffect(() => {
    if (compatibleModels.length === 0) {
      setModelId("");
    } else if (!compatibleModels.some((item) => item.id === modelId)) {
      setModelId(compatibleModels[0].id);
    }
  }, [compatibleModels, modelId]);

  const selectedModel = useMemo(() => compatibleModels.find((item) => item.id === modelId) || null, [compatibleModels, modelId]);
  const estimateProfileQuery = useQuery({
    queryKey: [
      "new-run-estimate-profile",
      selectedDataset?.id || "",
      selectedFeatureSet?.id || "",
      selectedLabelSet?.id || "",
      selectedModel?.id || "",
      optimizerEnabled,
      optimizerMaxRuns,
      shapEnabled
    ],
    enabled: Boolean(
      queriesEnabled &&
      selectedDataset &&
      selectedFeatureSet &&
      selectedLabelSet &&
      selectedModel
    ),
    queryFn: () => estimateRunProfile(authedFetch, {
      dataset_id: selectedDataset!.id,
      feature_set_id: selectedFeatureSet!.id,
      label_set_id: selectedLabelSet!.id,
      model_id: selectedModel!.id,
      optimizer: optimizerEnabled ? { enabled: true, max_runs: parseRequiredNumber(optimizerMaxRuns, "Optimizer Max Runs", { int: true, min: 1 }) } : { enabled: false },
      shap: { enabled: Boolean(shapEnabled) }
    })
  });

  const featureIncompatibleReason = useMemo(() => {
    if (!selectedDataset || !selectedFeatureSet) {
      return "";
    }
    const datasetGroups = new Set(selectedDataset.source_groups);
    const missing = selectedFeatureSet.required_source_groups.filter((group) => !datasetGroups.has(group));
    return missing.length === 0 ? "" : `Missing feature source group: ${missing.join(", ")}`;
  }, [selectedDataset, selectedFeatureSet]);

  const labelIncompatibleReason = useMemo(() => {
    if (!selectedDataset || !selectedLabelSet) {
      return "";
    }
    if (!isLabelHorizonCompatible(selectedLabelSet.label_spec, selectedDataset.timeframe)) {
      return `Label horizon is not compatible with dataset timeframe ${selectedDataset.timeframe}`;
    }
    const datasetGroups = new Set(selectedDataset.source_groups);
    const missing = selectedLabelSet.required_source_groups.filter((group) => !datasetGroups.has(group));
    return missing.length === 0 ? "" : `Missing label source group: ${missing.join(", ")}`;
  }, [selectedDataset, selectedLabelSet]);

  const modelIncompatibleReason = useMemo(() => {
    if (!selectedModel || !selectedLabelSet) {
      return "";
    }
    const expected = expectedModelObjective(selectedLabelSet.output_format);
    const actual = String(selectedModel.objective || "").trim().toLowerCase();
    return actual === expected ? "" : `Model objective mismatch. Expected ${expected}, got ${actual}`;
  }, [selectedModel, selectedLabelSet]);

  const noCompatibleFeatureSet = Boolean(selectedDataset && compatibleFeatureSets.length === 0);
  const noCompatibleLabelSet = Boolean(selectedDataset && compatibleLabelSets.length === 0);
  const noCompatibleModel = Boolean(selectedLabelSet && compatibleModels.length === 0);
  const canStartRun = Boolean(
    selectedDataset &&
    selectedFeatureSet &&
    selectedLabelSet &&
    selectedModel &&
    !featureIncompatibleReason &&
    !labelIncompatibleReason &&
    !modelIncompatibleReason &&
    !noCompatibleFeatureSet &&
    !noCompatibleLabelSet &&
    !noCompatibleModel &&
    !createRunMutation.isPending &&
    !previewRunMutation.isPending
  );
  const loading = datasetsQuery.isLoading || featureSetsQuery.isLoading || labelSetsQuery.isLoading || modelsQuery.isLoading || createRunMutation.isPending || previewRunMutation.isPending;
  const errorText = String(datasetsQuery.error || "") ||
    String(featureSetsQuery.error || "") ||
    String(labelSetsQuery.error || "") ||
    String(modelsQuery.error || "") ||
    String(entitlementQuery.error || "") ||
    String(previewRunMutation.error || "") ||
    String(createRunMutation.error || "");

  const buildRunPayload = () => {
    setStatusText("");
    if (!isLoaded || !isSignedIn) throw new Error("Sign in required.");
    if (!selectedDataset || !selectedFeatureSet || !selectedLabelSet || !selectedModel) {
      throw new Error("Dataset, feature set, label set and model are required.");
    }
    if (featureIncompatibleReason) throw new Error(featureIncompatibleReason);
    if (labelIncompatibleReason) throw new Error(labelIncompatibleReason);
    if (modelIncompatibleReason) throw new Error(modelIncompatibleReason);
    const payloadMinExpectedNetReturnPct = parseRequiredNumber(minExpectedNetReturnPct, "Minimum Expected Net Return (%)", { min: 0 });
    const payloadMinSignalStrength = parseRequiredNumber(minSignalStrength, "Minimum Signal Strength", { min: 0 });
    const payloadMinConfidence = parseRequiredNumber(minConfidence, "Minimum Confidence", { min: 0 });
    const payloadUncertaintyFloorPct = parseRequiredNumber(uncertaintyFloorPct, "Uncertainty Floor (%)", { gt: 0 });
    const payloadCommissionPct = parseRequiredNumber(commissionPct, "Commission (%)", { min: 0 });
    const payloadSpreadPct = parseRequiredNumber(spreadPct, "Spread (%)", { min: 0 });
    const payloadSlippagePct = parseRequiredNumber(slippagePct, "Slippage (%)", { min: 0 });
    const payloadInitialBalance = parseRequiredNumber(initialBalance, "Initial Balance", { gt: 0 });
    const payloadEquityFraction = parseRequiredNumber(equityFraction, "Equity Fraction", { gt: 0 });
    const payloadLeverage = parseRequiredNumber(leverage, "Leverage", { min: 1 });
    const effectiveOptimizerEnabled = Boolean(optimizerEnabled && allowOptimizer);
    const payloadOptimizerMaxRuns = effectiveOptimizerEnabled
      ? parseRequiredNumber(optimizerMaxRuns, "Optimizer Max Runs", { int: true, min: 1 })
      : null;
    const payloadOptimizerSeed = optimizerSeed.trim()
      ? parseRequiredNumber(optimizerSeed, "Optimizer Seed", { int: true })
      : null;
    const effectiveShapEnabled = Boolean(shapEnabled && allowShap && !effectiveOptimizerEnabled);
    return {
      run_name: runName.trim() || undefined,
      notes: notes.trim() || undefined,
      dataset_id: selectedDataset.id,
      feature_set_id: selectedFeatureSet.id,
      label_set_id: selectedLabelSet.id,
      model_id: selectedModel.id,
      decision: {
        min_expected_net_return_pct: payloadMinExpectedNetReturnPct,
        min_signal_strength: payloadMinSignalStrength,
        min_confidence: payloadMinConfidence,
        uncertainty_floor_pct: payloadUncertaintyFloorPct,
        commission_pct: payloadCommissionPct,
        spread_pct: payloadSpreadPct,
        slippage_pct: payloadSlippagePct
      },
      paperbroker: {
        initial_balance: payloadInitialBalance,
        equity_fraction: payloadEquityFraction,
        leverage: payloadLeverage
      },
      optimizer: effectiveOptimizerEnabled
        ? {
            enabled: true,
            max_runs: payloadOptimizerMaxRuns ?? 1,
            ...(payloadOptimizerSeed !== null ? { seed: payloadOptimizerSeed } : {})
          }
        : undefined,
      shap: {
        enabled: effectiveShapEnabled
      },
      notify_on_completion: notifyOnCompletion
    };
  };

  const openConfirmation = async () => {
    try {
      setStatusText("");
      setConfirmationErrorText("");
      const payload = buildRunPayload();
      const preview = await previewRunMutation.mutateAsync(payload);
      setConfirmationPayload(payload);
      setConfirmationPreview(preview);
    } catch (error) {
      setStatusText(String(error));
    }
  };

  const closeConfirmation = () => {
    if (createRunMutation.isPending) return;
    setConfirmationPreview(null);
    setConfirmationPayload(null);
    setConfirmationErrorText("");
  };

  const confirmLaunch = async () => {
    if (!confirmationPayload) return;
    const idempotencyKey = activeIdempotencyKeyRef.current || generateIdempotencyKey("runs.advanced");
    activeIdempotencyKeyRef.current = idempotencyKey;
    try {
      const response = await createRunMutation.mutateAsync({ idempotencyKey, payload: confirmationPayload });
      setStatusText(`Run created: ${response.run_id} (${response.status})`);
      setConfirmationPreview(null);
      setConfirmationPayload(null);
      router.push(`/runs/${response.run_id}`);
    } catch (error) {
      const text = String(error);
      setConfirmationErrorText(text);
      setStatusText(text);
    } finally {
      activeIdempotencyKeyRef.current = null;
    }
  };

  const onSubmitRun = async (event: FormEvent) => {
    event.preventDefault();
    await openConfirmation();
  };

  return {
    runName, setRunName, notes, setNotes, datasetId, setDatasetId, featureSetId, setFeatureSetId, labelSetId, setLabelSetId, modelId, setModelId,
    minExpectedNetReturnPct, setMinExpectedNetReturnPct, minSignalStrength, setMinSignalStrength, uncertaintyFloorPct, setUncertaintyFloorPct,
    minConfidence, setMinConfidence,
    isClassificationLabel: Boolean(selectedLabelSet && String(selectedLabelSet.output_format || "") !== "regression"),
    commissionPct, setCommissionPct, spreadPct, setSpreadPct, slippagePct, setSlippagePct,
    initialBalance, setInitialBalance, equityFraction, setEquityFraction, leverage, setLeverage,
    optimizerEnabled, setOptimizerEnabled, optimizerMaxRuns, setOptimizerMaxRuns, optimizerSeed, setOptimizerSeed,
    allowOptimizer, optimizerPlanLoading, optimizerToggleDisabled,
    shapEnabled, setShapEnabled, allowShap, shapPlanLoading, shapToggleDisabled,
    notifyOnCompletion, setNotifyOnCompletion, statusText, loading, errorText, readyDatasets, readyFeatureSets, readyLabelSets, readyModels,
    selectedDataset, selectedFeatureSet, selectedLabelSet, selectedModel, compatibleFeatureSets, compatibleLabelSets,
    compatibleModels, noCompatibleFeatureSet, noCompatibleLabelSet, noCompatibleModel,
    featurePreview: featurePreviewQuery.data || null, featurePreviewLoading: featurePreviewQuery.isLoading, featurePreviewError: String(featurePreviewQuery.error || ""),
    estimatedRunProfile: estimateProfileQuery.data || null,
    estimatedRunProfileLoading: estimateProfileQuery.isLoading,
    estimatedRunProfileError: String(estimateProfileQuery.error || ""),
    featureIncompatibleReason, labelIncompatibleReason, modelIncompatibleReason,
    canStartRun,
    confirmationPreview,
    confirmationErrorText,
    confirmationOpen: Boolean(confirmationPreview),
    confirmingLaunch: createRunMutation.isPending,
    onSubmitRun,
    openConfirmation,
    closeConfirmation,
    confirmLaunch
  };
}
