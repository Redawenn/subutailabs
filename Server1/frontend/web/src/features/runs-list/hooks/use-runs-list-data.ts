import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useMemo, useState } from "react";
import { sortRunsByRequestedAt } from "@/entities/run/status-utils";
import { cancelRun, getRunsList, type AuthedFetch } from "../api/runs-list-api";

type UseRunsListDataParams = { authedFetch: AuthedFetch; isLoaded: boolean; isSignedIn: boolean };
const PAGE_SIZE = 12;

export function useRunsListData({ authedFetch, isLoaded, isSignedIn }: UseRunsListDataParams) {
  const queryClient = useQueryClient();
  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState("all");
  const [symbolFilter, setSymbolFilter] = useState("all");
  const [page, setPage] = useState(1);
  const [message, setMessage] = useState("");

  const runsQuery = useQuery({ queryKey: ["runs"], queryFn: () => getRunsList(authedFetch), enabled: isLoaded && isSignedIn });
  const cancelMutation = useMutation({
    mutationFn: (runId: string) => cancelRun(authedFetch, runId),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["runs"] });
      await queryClient.invalidateQueries({ queryKey: ["overview"] });
      setMessage("Run cancellation requested");
    },
    onError: (error) => setMessage(String(error))
  });

  const runs = useMemo(() => sortRunsByRequestedAt(runsQuery.data || []), [runsQuery.data]);
  const statuses = useMemo(() => [...new Set(runs.map((run) => String(run.status || "").toLowerCase()))].filter(Boolean), [runs]);
  const symbols = useMemo(() => [...new Set(runs.map((run) => String(run.symbol || "").toUpperCase()))].filter(Boolean), [runs]);

  const filteredRuns = useMemo(() => runs.filter((run) => {
    const normalizedStatus = String(run.status || "").toLowerCase();
    const normalizedSymbol = String(run.symbol || "").toUpperCase();
    const haystack = `${run.run_id} ${run.run_name || ""} ${run.run_type || ""} ${run.strategy_name || ""} ${run.dataset_name || ""} ${run.feature_set_name || ""} ${run.label_set_name || ""} ${run.model_name || ""} ${normalizedSymbol} ${normalizedStatus} ${run.display_message || ""}`.toLowerCase();
    return (statusFilter === "all" || normalizedStatus === statusFilter) &&
      (symbolFilter === "all" || normalizedSymbol === symbolFilter) &&
      (!search.trim() || haystack.includes(search.trim().toLowerCase()));
  }), [runs, search, statusFilter, symbolFilter]);

  useEffect(() => setPage(1), [search, statusFilter, symbolFilter]);
  const pageCount = Math.max(1, Math.ceil(filteredRuns.length / PAGE_SIZE));
  const safePage = Math.min(page, pageCount);
  const pagedRuns = filteredRuns.slice((safePage - 1) * PAGE_SIZE, safePage * PAGE_SIZE);
  const activeCount = runs.filter((run) => ["created", "queued", "running", "uploading_results"].includes(String(run.status).toLowerCase())).length;
  const completedCount = runs.filter((run) => String(run.status || "").toLowerCase() === "completed").length;
  const failedCount = runs.filter((run) => String(run.status || "").toLowerCase() === "failed").length;
  const errorText = runsQuery.error ? String(runsQuery.error) : "";

  return {
    search, setSearch, statusFilter, setStatusFilter, symbolFilter, setSymbolFilter, page: safePage, setPage,
    runsQuery, statuses, symbols, filteredRuns, pagedRuns, pageCount, activeCount, completedCount, failedCount,
    message, cancelRun: cancelMutation.mutate, cancelPending: cancelMutation.isPending, errorText, isLoaded, isSignedIn
  };
}
