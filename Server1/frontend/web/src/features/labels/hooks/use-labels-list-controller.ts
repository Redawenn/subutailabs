import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useMemo, useState } from "react";
import { deleteLabelSet, listLabelSets, type AuthedFetch } from "../api/labels-api";

type UseLabelsListControllerParams = {
  authedFetch: AuthedFetch;
  isLoaded: boolean;
  isSignedIn: boolean;
};

export function useLabelsListController({ authedFetch, isLoaded, isSignedIn }: UseLabelsListControllerParams) {
  const queryClient = useQueryClient();
  const [search, setSearch] = useState("");
  const [objectiveFilter, setObjectiveFilter] = useState("all");
  const [message, setMessage] = useState("");

  const listQuery = useQuery({
    queryKey: ["saved-label-sets"],
    queryFn: () => listLabelSets(authedFetch),
    enabled: isLoaded && isSignedIn
  });

  const deleteMutation = useMutation({
    mutationFn: (labelSetId: string) => deleteLabelSet(authedFetch, labelSetId),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["saved-label-sets"] });
      await queryClient.invalidateQueries({ queryKey: ["overview"] });
      setMessage("Label set deleted.");
    },
    onError: (error) => setMessage(String(error))
  });

  const labelSets = listQuery.data || [];
  const readyCount = labelSets.filter((item) => item.status === "ready").length;
  const objectiveCount = new Set(labelSets.map((item) => item.objective)).size;
  const objectives = useMemo(() => [...new Set(labelSets.map((item) => item.objective))].sort(), [labelSets]);

  const filtered = useMemo(() => labelSets.filter((item) => {
    const normalizedSearch = search.trim().toLowerCase();
    const haystack = `${item.name} ${item.description || ""} ${item.objective} ${item.output_format} ${item.required_source_groups.join(" ")}`.toLowerCase();
    if (normalizedSearch && !haystack.includes(normalizedSearch)) {
      return false;
    }
    if (objectiveFilter !== "all" && item.objective !== objectiveFilter) {
      return false;
    }
    return true;
  }), [labelSets, search, objectiveFilter]);

  return {
    isLoaded,
    isSignedIn,
    labelSets,
    filtered,
    objectives,
    readyCount,
    objectiveCount,
    search,
    setSearch,
    objectiveFilter,
    setObjectiveFilter,
    deleteLabelSet: deleteMutation.mutate,
    deletePending: deleteMutation.isPending,
    loading: listQuery.isLoading,
    errorText: listQuery.error ? String(listQuery.error) : "",
    message
  };
}
