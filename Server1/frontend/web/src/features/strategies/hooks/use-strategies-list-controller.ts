import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useMemo, useState } from "react";
import { deleteStrategy, listStrategies, type AuthedFetch } from "../api/strategies-api";

type Params = {
  authedFetch: AuthedFetch;
  isLoaded: boolean;
  isSignedIn: boolean;
};

export function useStrategiesListController({ authedFetch, isLoaded, isSignedIn }: Params) {
  const queryClient = useQueryClient();
  const [search, setSearch] = useState("");
  const [directionFilter, setDirectionFilter] = useState("all");
  const [message, setMessage] = useState("");

  const strategiesQuery = useQuery({
    queryKey: ["saved-strategies"],
    queryFn: () => listStrategies(authedFetch),
    enabled: isLoaded && isSignedIn
  });
  const deleteMutation = useMutation({
    mutationFn: (strategyId: string) => deleteStrategy(authedFetch, strategyId),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["saved-strategies"] });
      await queryClient.invalidateQueries({ queryKey: ["usage", "entities"] });
      setMessage("Strategy deleted.");
    }
  });

  const strategies = strategiesQuery.data || [];
  const readyCount = strategies.filter((item) => item.status === "ready").length;
  const directionCount = new Set(strategies.map((item) => item.direction)).size;
  const directions = Array.from(new Set(strategies.map((item) => item.direction))).sort();
  const filtered = useMemo(() => {
    const searchValue = search.trim().toLowerCase();
    return strategies.filter((item) => {
      if (directionFilter !== "all" && item.direction !== directionFilter) {
        return false;
      }
      if (!searchValue) {
        return true;
      }
      return [
        item.name,
        item.description || "",
        item.direction,
        item.dataset_name || "",
        item.feature_set_name || "",
        ...(item.required_features || [])
      ].some((value) => String(value || "").toLowerCase().includes(searchValue));
    });
  }, [directionFilter, search, strategies]);

  const errorText = String(strategiesQuery.error || "") || String(deleteMutation.error || "");

  const deleteStrategyById = async (strategyId: string) => {
    setMessage("");
    await deleteMutation.mutateAsync(strategyId);
  };

  return {
    isLoaded,
    isSignedIn,
    loading: strategiesQuery.isLoading || deleteMutation.isPending,
    errorText,
    message,
    search,
    setSearch,
    directionFilter,
    setDirectionFilter,
    directions,
    filtered,
    readyCount,
    directionCount,
    deletePending: deleteMutation.isPending,
    deleteStrategyById
  };
}
