import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { type FormEvent, useEffect, useMemo, useState } from "react";
import { createLabelSet, listLabelSets, patchLabelSet, type AuthedFetch } from "../api/labels-api";
import {
  DEFAULT_LABEL_FORM,
  LABEL_WIZARD_STEPS,
  applyObjectiveDefaults,
  buildDerivedHorizonRows,
  buildLabelSpecFromForm,
  estimateRequiredSourceGroups,
  getClassMappingRows,
  getStepErrors,
  isClassMappingStepAutoSkipped,
  resolveHorizonBars,
  toLabelFormValues,
  validateLabelForm,
  type LabelWizardFormValues
} from "../lib/label-spec-builder";
import {
  getAllowedOutputFormats,
  getDefaultOutputFormat,
  getOutputLabel,
  getObjectiveLabel,
  isClassificationOutput,
  type DirectionMode,
  type LabelObjective,
  type LabelOutputFormat
} from "../lib/label-compat";

type WizardMode = "create" | "edit";

type UseLabelWizardControllerParams = {
  mode: WizardMode;
  authedFetch: AuthedFetch;
  isLoaded: boolean;
  isSignedIn: boolean;
  labelSetId?: string;
  duplicateFromId?: string | null;
};

function buildDuplicateName(value: string): string {
  const trimmed = value.trim();
  if (!trimmed) {
    return "Copy";
  }
  return trimmed.toLowerCase().endsWith("copy") ? trimmed : `${trimmed} copy`;
}

export function useLabelWizardController({
  mode,
  authedFetch,
  isLoaded,
  isSignedIn,
  labelSetId,
  duplicateFromId
}: UseLabelWizardControllerParams) {
  const router = useRouter();
  const queryClient = useQueryClient();
  const [stepIndex, setStepIndex] = useState(0);
  const [form, setForm] = useState<LabelWizardFormValues>(DEFAULT_LABEL_FORM);
  const [inlineMessage, setInlineMessage] = useState("");
  const [initialized, setInitialized] = useState(false);
  const [stepError, setStepError] = useState("");

  const labelsQuery = useQuery({
    queryKey: ["saved-label-sets"],
    queryFn: () => listLabelSets(authedFetch),
    enabled: isLoaded && isSignedIn
  });

  useEffect(() => {
    if (initialized || !labelsQuery.data) {
      return;
    }
    if (mode === "create" && !duplicateFromId) {
      setInitialized(true);
      return;
    }
    const targetId = mode === "edit" ? labelSetId : duplicateFromId;
    const target = labelsQuery.data.find((item) => item.id === targetId);
    if (!target) {
      setInlineMessage(mode === "edit" ? "Label set not found." : "Duplicate source label set not found.");
      setInitialized(true);
      return;
    }
    const next = toLabelFormValues(target);
    if (mode === "create") {
      next.name = buildDuplicateName(next.name);
    }
    setForm(next);
    setInitialized(true);
  }, [initialized, labelsQuery.data, mode, labelSetId, duplicateFromId]);

  const saveMutation = useMutation({
    mutationFn: async () => {
      const validation = validateLabelForm(form);
      if (validation.errors.length > 0) {
        throw new Error(validation.errors[0]);
      }
      const payload = {
        name: form.name.trim(),
        description: form.description.trim() || null,
        label_spec: buildLabelSpecFromForm(form)
      };
      if (mode === "edit") {
        if (!labelSetId) {
          throw new Error("Label set id is missing.");
        }
        return patchLabelSet(authedFetch, labelSetId, payload);
      }
      return createLabelSet(authedFetch, payload);
    },
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["saved-label-sets"] });
      await queryClient.invalidateQueries({ queryKey: ["overview"] });
      setInlineMessage(mode === "edit" ? "Label set updated." : "Label set created.");
      router.push("/labels");
    },
    onError: (error) => setInlineMessage(String(error))
  });

  const outputOptions = useMemo(
    () => getAllowedOutputFormats(form.objective, form.directionMode),
    [form.objective, form.directionMode]
  );
  const derivedHorizon = useMemo(() => resolveHorizonBars(form.horizonMinutes), [form.horizonMinutes]);
  const derivedHorizonMatrix = useMemo(() => buildDerivedHorizonRows(form.horizonMinutes), [form.horizonMinutes]);
  const validation = useMemo(() => validateLabelForm(form), [form]);
  const requiredSourceGroups = useMemo(() => estimateRequiredSourceGroups(form), [form]);
  const classMappingRows = useMemo(() => getClassMappingRows(form), [form]);
  const canSave = isLoaded && isSignedIn && !saveMutation.isPending;
  const isAutoSkippedClassMapping = isClassMappingStepAutoSkipped(form);
  const isClassificationStepVisible = isClassificationOutput(form.outputFormat);

  const normalizedSpec = useMemo(() => {
    try {
      return buildLabelSpecFromForm(form);
    } catch {
      return null;
    }
  }, [form]);

  useEffect(() => {
    if (outputOptions.includes(form.outputFormat)) {
      return;
    }
    setForm((prev) => ({ ...prev, outputFormat: getDefaultOutputFormat(prev.objective, prev.directionMode) }));
  }, [form.outputFormat, outputOptions]);

  const setField = <K extends keyof LabelWizardFormValues>(key: K, value: LabelWizardFormValues[K]) => {
    setForm((prev) => ({ ...prev, [key]: value }));
  };

  const setObjective = (objective: LabelObjective) => {
    setStepError("");
    setForm((prev) => applyObjectiveDefaults(prev, objective));
  };

  const setDirectionMode = (directionMode: DirectionMode) => {
    setStepError("");
    setForm((prev) => {
      const nextOutput = getDefaultOutputFormat(prev.objective, directionMode);
      const nextNeutral = directionMode === "three_class" ? "keep" : directionMode === "binary_long_short" ? "drop" : prev.neutralPolicy;
      return { ...prev, directionMode, outputFormat: nextOutput, neutralPolicy: nextNeutral };
    });
  };

  const setOutputFormat = (outputFormat: LabelOutputFormat) => {
    if (!outputOptions.includes(outputFormat)) {
      return;
    }
    setStepError("");
    setForm((prev) => ({ ...prev, outputFormat }));
  };

  const onBack = () => {
    setStepError("");
    setStepIndex((prev) => Math.max(0, prev - 1));
  };

  const onNext = () => {
    const stepIssues = getStepErrors(form, stepIndex);
    if (stepIssues.length > 0) {
      setStepError(stepIssues[0]);
      return;
    }
    setStepError("");
    setStepIndex((prev) => Math.min(LABEL_WIZARD_STEPS.length - 1, prev + 1));
  };

  const onGoStep = (nextIndex: number) => {
    if (nextIndex < 0 || nextIndex >= LABEL_WIZARD_STEPS.length) {
      return;
    }
    setStepIndex(nextIndex);
  };

  const onSave = async () => {
    setStepError("");
    await saveMutation.mutateAsync();
  };

  const onSubmit = async (event: FormEvent) => {
    event.preventDefault();
    if (stepIndex === LABEL_WIZARD_STEPS.length - 1) {
      await onSave();
      return;
    }
    onNext();
  };

  return {
    mode,
    isLoaded,
    isSignedIn,
    steps: LABEL_WIZARD_STEPS,
    stepIndex,
    setStepIndex: onGoStep,
    form,
    setField,
    setObjective,
    setDirectionMode,
    setOutputFormat,
    outputOptions,
    derivedHorizon,
    derivedHorizonMatrix,
    validation,
    requiredSourceGroups,
    classMappingRows,
    normalizedSpec,
    isClassificationStepVisible,
    isAutoSkippedClassMapping,
    inlineMessage,
    setInlineMessage,
    loading: labelsQuery.isLoading || saveMutation.isPending,
    queryError: labelsQuery.error ? String(labelsQuery.error) : "",
    stepError,
    canSave,
    onBack,
    onNext,
    onSave,
    onSubmit,
    objectiveLabel: getObjectiveLabel(form.objective),
    outputLabel: getOutputLabel(form.outputFormat)
  };
}

export type LabelWizardController = ReturnType<typeof useLabelWizardController>;
