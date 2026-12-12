import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { useEffect, useMemo, useRef, useState } from "react";
import { type RunLaunchPreview } from "@/shared/lib/schemas";
import { createBasicRuleBasedRun, createBasicRun, getBasicRunOptions, previewBasicRuleBasedRun, previewBasicRun, type AuthedFetch } from "../api/basic-run-api";
import { generateIdempotencyKey } from "@/shared/lib/idempotency";
import { type Timeframe } from "@/shared/lib/timeframe";
import { defaultBasicDateRanges, parseRequiredNumber } from "../lib/run-form-utils";

type UseBasicRunControllerParams = {
  authedFetch: AuthedFetch;
  isLoaded: boolean;
  isSignedIn: boolean;
};

export function useBasicRunController({ authedFetch, isLoaded, isSignedIn }: UseBasicRunControllerParams) {
  const queryClient = useQueryClient();
  const router = useRouter();
  const ranges = useMemo(() => defaultBasicDateRanges(), []);
  const [runType, setRunType] = useState<"model" | "rule_based">("model");
  const [step, setStep] = useState(1);
  const [runName, setRunName] = useState("");
  const [notes, setNotes] = useState("");
  const [symbol, setSymbol] = useState("");
  const [timeframe, setTimeframe] = useState<Timeframe>("5m");
  const [trainStartDate, setTrainStartDate] = useState(ranges.trainStartDate);
  const [trainEndDate, setTrainEndDate] = useState(ranges.trainEndDate);
  const [backtestStartDate, setBacktestStartDate] = useState(ranges.backtestStartDate);
  const [backtestEndDate, setBacktestEndDate] = useState(ranges.backtestEndDate);
  const [strategyTemplate, setStrategyTemplate] = useState("");
  const [ruleTemplate, setRuleTemplate] = useState("");
  const [predictionTarget, setPredictionTarget] = useState("");
  const [modelPreset, setModelPreset] = useState("");
  const [notifyOnCompletion, setNotifyOnCompletion] = useState(true);
  const [minExpectedNetReturnPct, setMinExpectedNetReturnPct] = useState("");
  const [minSignalStrength, setMinSignalStrength] = useState("");
  const [minConfidence, setMinConfidence] = useState("0.5");
  const [uncertaintyFloorPct, setUncertaintyFloorPct] = useState("");
  const [commissionPct, setCommissionPct] = useState("");
  const [spreadPct, setSpreadPct] = useState("");
  const [slippagePct, setSlippagePct] = useState("");
  const [initialBalance, setInitialBalance] = useState("");
  const [equityFraction, setEquityFraction] = useState("");
  const [leverage, setLeverage] = useState("");
  const [statusText, setStatusText] = useState("");
  const [confirmationPreview, setConfirmationPreview] = useState<RunLaunchPreview | null>(null);
  const [confirmationPayload, setConfirmationPayload] = useState<unknown | null>(null);
  const [confirmationMode, setConfirmationMode] = useState<"model" | "rule_based">("model");
  const [confirmationErrorText, setConfirmationErrorText] = useState("");
  const activeIdempotencyKeyRef = useRef<string | null>(null);

  const enabled = isLoaded && isSignedIn;
  const optionsQuery = useQuery({
    queryKey: ["basic-run-options"],
    queryFn: () => getBasicRunOptions(authedFetch),
    enabled
  });
  const createRunMutation = useMutation({
    mutationFn: ({ mode, payload, idempotencyKey }: { mode: "model" | "rule_based"; payload: unknown; idempotencyKey: string }) => {
      if (mode === "rule_based") {
        return createBasicRuleBasedRun(authedFetch, payload, idempotencyKey);
      }
      return createBasicRun(authedFetch, payload, idempotencyKey);
    },
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["runs"] });
      await queryClient.invalidateQueries({ queryKey: ["overview"] });
    }
  });
  const previewRunMutation = useMutation({
    mutationFn: ({ mode, payload }: { mode: "model" | "rule_based"; payload: unknown }) => {
      if (mode === "rule_based") {
        return previewBasicRuleBasedRun(authedFetch, payload);
      }
      return previewBasicRun(authedFetch, payload);
    }
  });

  useEffect(() => {
    const options = optionsQuery.data;
    if (!options) {
      return;
    }
    if (!symbol && options.symbols.length > 0) {
      setSymbol(options.symbols[0]);
    }
    if (options.timeframe) {
      setTimeframe((prev) => prev || options.timeframe);
    }
    if (!strategyTemplate && options.strategy_templates.length > 0) {
      setStrategyTemplate(options.strategy_templates[0].key);
    }
    if (!ruleTemplate && options.rule_based_templates.length > 0) {
      setRuleTemplate(options.rule_based_templates[0].key);
    }
    if (!predictionTarget && options.prediction_targets.length > 0) {
      setPredictionTarget(options.prediction_targets[0].key);
    }
    if (!modelPreset && options.model_presets.length > 0) {
      setModelPreset(options.model_presets[0].key);
    }
    if (!minExpectedNetReturnPct) {
      setMinExpectedNetReturnPct(String(options.default_costs.min_expected_net_return_pct));
    }
    if (!minSignalStrength) {
      setMinSignalStrength(String(options.default_costs.min_signal_strength));
    }
    if (!uncertaintyFloorPct) {
      setUncertaintyFloorPct(String(options.default_costs.uncertainty_floor_pct));
    }
    if (!commissionPct) {
      setCommissionPct(String(options.default_costs.commission_pct));
    }
    if (!spreadPct) {
      setSpreadPct(String(options.default_costs.spread_pct));
    }
    if (!slippagePct) {
      setSlippagePct(String(options.default_costs.slippage_pct));
    }
    if (!initialBalance) {
      setInitialBalance(String(options.default_costs.initial_balance));
    }
    if (!equityFraction) {
      setEquityFraction(String(options.default_costs.equity_fraction));
    }
    if (!leverage) {
      setLeverage(String(options.default_costs.leverage));
    }
    setNotifyOnCompletion(Boolean(options.default_notify_on_completion));
  }, [
    commissionPct,
    equityFraction,
    initialBalance,
    leverage,
    minExpectedNetReturnPct,
    minSignalStrength,
    modelPreset,
    optionsQuery.data,
    predictionTarget,
    ruleTemplate,
    slippagePct,
    spreadPct,
    strategyTemplate,
    symbol,
    uncertaintyFloorPct
  ]);

  const canMoveNext = useMemo(() => {
    if (step === 1) {
      return Boolean(symbol && trainStartDate && trainEndDate && backtestStartDate && backtestEndDate);
    }
    if (step === 2) {
      if (runType === "rule_based") {
        return Boolean(ruleTemplate);
      }
      return Boolean(strategyTemplate && predictionTarget && modelPreset);
    }
    return true;
  }, [backtestEndDate, backtestStartDate, modelPreset, predictionTarget, ruleTemplate, runType, step, strategyTemplate, symbol, trainEndDate, trainStartDate]);

  const buildBasicPayload = () => {
    setStatusText("");
    if (!enabled) {
      throw new Error("Sign in required.");
    }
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
    const commonPayload = {
      run_name: runName.trim() || undefined,
      notes: notes.trim() || undefined,
      symbol,
      timeframe,
      train_start_date: trainStartDate,
      train_end_date: trainEndDate,
      backtest_start_date: backtestStartDate,
      backtest_end_date: backtestEndDate,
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
      notify_on_completion: notifyOnCompletion
    };
    if (runType === "rule_based") {
      return {
        mode: "rule_based" as const,
        payload: {
          ...commonPayload,
          rule_template: ruleTemplate
        }
      };
    }
    return {
      mode: "model" as const,
      payload: {
        ...commonPayload,
        strategy_template: strategyTemplate,
        prediction_target: predictionTarget,
        model_preset: modelPreset
      }
    };
  };

  const openConfirmation = async () => {
    const built = buildBasicPayload();
    setConfirmationErrorText("");
    const preview = await previewRunMutation.mutateAsync(built);
    setConfirmationPayload(built.payload);
    setConfirmationMode(built.mode);
    setConfirmationPreview(preview);
  };

  const closeConfirmation = () => {
    if (createRunMutation.isPending) return;
    setConfirmationPreview(null);
    setConfirmationPayload(null);
    setConfirmationErrorText("");
  };

  const confirmLaunch = async () => {
    if (!confirmationPayload) return;
    const idempotencyPrefix = confirmationMode === "rule_based" ? "runs.basic.rule-based" : "runs.basic";
    const idempotencyKey = activeIdempotencyKeyRef.current || generateIdempotencyKey(idempotencyPrefix);
    activeIdempotencyKeyRef.current = idempotencyKey;
    try {
      const response = await createRunMutation.mutateAsync({ mode: confirmationMode, idempotencyKey, payload: confirmationPayload });
      setStatusText(`${confirmationMode === "rule_based" ? "Basic rule-based" : "Basic"} run created: ${response.run_id} (${response.status})`);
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

  const onStartBasicRun = async () => {
    if (step !== 4) {
      return;
    }
    try {
      await openConfirmation();
    } catch (error) {
      setStatusText(String(error));
    }
  };

  const onNextStep = () => {
    if (!canMoveNext) {
      return;
    }
    setStep((current) => Math.min(4, current + 1));
  };
  const onPrevStep = () => setStep((current) => Math.max(1, current - 1));

  const loading = optionsQuery.isLoading || createRunMutation.isPending || previewRunMutation.isPending;
  const errorText = String(optionsQuery.error || "") || String(previewRunMutation.error || "") || String(createRunMutation.error || "");

  return {
    runType, setRunType,
    step, setStep, runName, setRunName, notes, setNotes, symbol, setSymbol, timeframe, setTimeframe, trainStartDate, setTrainStartDate,
    trainEndDate, setTrainEndDate, backtestStartDate, setBacktestStartDate, backtestEndDate, setBacktestEndDate,
    ruleTemplate, setRuleTemplate,
    strategyTemplate, setStrategyTemplate, predictionTarget, setPredictionTarget, modelPreset, setModelPreset,
    notifyOnCompletion, setNotifyOnCompletion, minExpectedNetReturnPct, setMinExpectedNetReturnPct, minSignalStrength,
    setMinSignalStrength, minConfidence, setMinConfidence, uncertaintyFloorPct, setUncertaintyFloorPct, commissionPct, setCommissionPct, spreadPct,
    setSpreadPct, slippagePct, setSlippagePct,
    initialBalance, setInitialBalance, equityFraction, setEquityFraction, leverage, setLeverage,
    statusText, loading, errorText,
    options: optionsQuery.data || null, canMoveNext, onNextStep, onPrevStep, onStartBasicRun,
    confirmationPreview,
    confirmationErrorText,
    confirmationOpen: Boolean(confirmationPreview),
    confirmingLaunch: createRunMutation.isPending,
    closeConfirmation,
    confirmLaunch
  };
}
