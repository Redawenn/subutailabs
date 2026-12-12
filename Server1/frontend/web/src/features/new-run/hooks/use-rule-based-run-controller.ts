import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { type FormEvent, useEffect, useMemo, useRef, useState } from "react";
import { generateIdempotencyKey } from "@/shared/lib/idempotency";
import { type RunLaunchPreview } from "@/shared/lib/schemas";
import {
  createRuleBasedRun,
  getSavedStrategies,
  previewRuleBasedRun,
  type AuthedFetch
} from "../api/rule-based-run-api";
import { parseRequiredNumber } from "../lib/run-form-utils";

type Params = {
  authedFetch: AuthedFetch;
  isLoaded: boolean;
  isSignedIn: boolean;
};

const RULE_BASED_DEFAULTS = {
  min_expected_net_return_pct: 0.01,
  min_signal_strength: 0.5,
  uncertainty_floor_pct: 0.01
} as const;

export function useRuleBasedRunController({ authedFetch, isLoaded, isSignedIn }: Params) {
  const queryClient = useQueryClient();
  const router = useRouter();
  const [runName, setRunName] = useState("");
  const [notes, setNotes] = useState("");
  const [strategyId, setStrategyId] = useState("");
  const [notifyOnCompletion, setNotifyOnCompletion] = useState(true);
  const [commissionPct, setCommissionPct] = useState("0.10");
  const [spreadPct, setSpreadPct] = useState("0.01");
  const [slippagePct, setSlippagePct] = useState("0.02");
  const [initialBalance, setInitialBalance] = useState("10000");
  const [equityFraction, setEquityFraction] = useState("0.10");
  const [leverage, setLeverage] = useState("1");
  const [statusText, setStatusText] = useState("");
  const [confirmationPreview, setConfirmationPreview] = useState<RunLaunchPreview | null>(null);
  const [confirmationPayload, setConfirmationPayload] = useState<unknown | null>(null);
  const [confirmationErrorText, setConfirmationErrorText] = useState("");
  const activeIdempotencyKeyRef = useRef<string | null>(null);

  const enabled = isLoaded && isSignedIn;
  const strategiesQuery = useQuery({
    queryKey: ["saved-strategies"],
    queryFn: () => getSavedStrategies(authedFetch),
    enabled
  });
  const createRunMutation = useMutation({
    mutationFn: ({ payload, idempotencyKey }: { payload: unknown; idempotencyKey: string }) =>
      createRuleBasedRun(authedFetch, payload, idempotencyKey),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["runs"] });
      await queryClient.invalidateQueries({ queryKey: ["overview"] });
    }
  });
  const previewRunMutation = useMutation({
    mutationFn: (payload: unknown) => previewRuleBasedRun(authedFetch, payload)
  });

  const readyStrategies = useMemo(
    () => (strategiesQuery.data || []).filter((item) => item.status === "ready"),
    [strategiesQuery.data]
  );

  useEffect(() => {
    if (readyStrategies.length === 0) {
      setStrategyId("");
      return;
    }
    if (!readyStrategies.some((item) => item.id === strategyId)) {
      setStrategyId(readyStrategies[0].id);
    }
  }, [readyStrategies, strategyId]);

  const selectedStrategy = useMemo(
    () => readyStrategies.find((item) => item.id === strategyId) || null,
    [readyStrategies, strategyId]
  );

  const canStartRun = Boolean(selectedStrategy && !createRunMutation.isPending && !previewRunMutation.isPending);

  const buildRunPayload = () => {
    setStatusText("");
    if (!enabled) {
      throw new Error("Sign in required.");
    }
    if (!selectedStrategy) {
      throw new Error("Strategy selection is required.");
    }

    const payloadCommissionPct = parseRequiredNumber(commissionPct, "Commission (%)", { min: 0 });
    const payloadSpreadPct = parseRequiredNumber(spreadPct, "Spread (%)", { min: 0 });
    const payloadSlippagePct = parseRequiredNumber(slippagePct, "Slippage (%)", { min: 0 });
    const payloadInitialBalance = parseRequiredNumber(initialBalance, "Initial Balance", { gt: 0 });
    const payloadEquityFraction = parseRequiredNumber(equityFraction, "Equity Fraction", { gt: 0 });
    const payloadLeverage = parseRequiredNumber(leverage, "Leverage", { min: 1 });
    return {
      run_name: runName.trim() || undefined,
      notes: notes.trim() || undefined,
      strategy_id: selectedStrategy.id,
      decision: {
        min_expected_net_return_pct: RULE_BASED_DEFAULTS.min_expected_net_return_pct,
        min_signal_strength: RULE_BASED_DEFAULTS.min_signal_strength,
        uncertainty_floor_pct: RULE_BASED_DEFAULTS.uncertainty_floor_pct,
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
  };

  const openConfirmation = async () => {
    try {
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
    const idempotencyKey = activeIdempotencyKeyRef.current || generateIdempotencyKey("runs.rule-based");
    activeIdempotencyKeyRef.current = idempotencyKey;
    try {
      const response = await createRunMutation.mutateAsync({ idempotencyKey, payload: confirmationPayload });
      setStatusText(`Rule-based run created: ${response.run_id} (${response.status})`);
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
    runName,
    setRunName,
    notes,
    setNotes,
    strategyId,
    setStrategyId,
    notifyOnCompletion,
    setNotifyOnCompletion,
    commissionPct,
    setCommissionPct,
    spreadPct,
    setSpreadPct,
    slippagePct,
    setSlippagePct,
    initialBalance,
    setInitialBalance,
    equityFraction,
    setEquityFraction,
    leverage,
    setLeverage,
    statusText,
    loading: strategiesQuery.isLoading || createRunMutation.isPending || previewRunMutation.isPending,
    errorText: String(strategiesQuery.error || "") || String(previewRunMutation.error || "") || String(createRunMutation.error || ""),
    readyStrategies,
    selectedStrategy,
    canStartRun,
    confirmationPreview,
    confirmationErrorText,
    confirmationOpen: Boolean(confirmationPreview),
    confirmingLaunch: createRunMutation.isPending,
    onSubmitRun,
    closeConfirmation,
    confirmLaunch
  };
}
