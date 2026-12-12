import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useMemo, useState } from "react";
import { deleteFeatureSet, listFeatureSets, type AuthedFetch } from "../api/feature-sets-api";

type Params = {
  authedFetch: AuthedFetch;
  isLoaded: boolean;
  isSignedIn: boolean;
};

export function useFeatureSetsListController({ authedFetch, isLoaded, isSignedIn }: Params) {
  const queryClient = useQueryClient();
  const [search, setSearch] = useState("");
  const [message, setMessage] = useState("");
  const enabled = isLoaded && isSignedIn;

  const listQuery = useQuery({
    queryKey: ["saved-feature-sets"],
    queryFn: () => listFeatureSets(authedFetch),
    enabled
  });
  const deleteMutation = useMutation({
    mutationFn: (featureSetId: string) => deleteFeatureSet(authedFetch, featureSetId),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["saved-feature-sets"] });
      setMessage("Feature set deleted.");
    },
    onError: (error) => setMessage(String(error))
  });

  const featureSets = listQuery.data || [];
  const readyCount = featureSets.filter((item) => item.status === "ready").length;
  const featureCount = featureSets.reduce((sum, item) => sum + item.feature_columns.length, 0);
  const reqLookback = featureSets.reduce((max, item) => Math.max(max, Number(item.max_lookback_bars || 0)), 0);
  const dataInputs = new Set(
    featureSets.flatMap((item) => item.required_source_groups || []).map((group) => String(group))
  ).size;
  const filtered = useMemo(() => featureSets.filter((item) => {
    const haystack = `${item.name} ${item.description || ""} ${item.feature_columns.join(" ")} ${item.required_source_groups.join(" ")}`.toLowerCase();
    const normalizedSearch = search.trim().toLowerCase();
    return !normalizedSearch || haystack.includes(normalizedSearch);
  }), [featureSets, search]);

  return {
    isLoaded,
    isSignedIn,
    search,
    setSearch,
    featureSets,
    filtered,
    readyCount,
    featureCount,
    reqLookback,
    dataInputs,
    deleteFeatureSet: deleteMutation.mutate,
    deletePending: deleteMutation.isPending,
    loading: listQuery.isLoading,
    errorText: listQuery.error ? String(listQuery.error) : "",
    message
  };
}
