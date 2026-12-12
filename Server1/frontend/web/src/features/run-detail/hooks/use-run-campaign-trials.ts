import { useQuery } from "@tanstack/react-query";
import { useEffect, useMemo, useState } from "react";
import { getRunCampaignTrials, type AuthedFetch } from "../api/run-detail-api";

export type CampaignStatusFilter = "all" | "success" | "failed";
export type CampaignGateFilter = "all" | "passed" | "failed";
export type CampaignSortKey =
  | "run_index_desc"
  | "run_index_asc"
  | "rank_score_desc"
  | "rank_score_asc"
  | "mean_net_desc"
  | "mean_net_asc"
  | "trade_count_desc"
  | "trade_count_asc";

const PAGE_SIZE = 25;

type UseRunCampaignTrialsParams = {
  authedFetch: AuthedFetch;
  runId: string;
  enabled: boolean;
};

export function useRunCampaignTrials({ authedFetch, runId, enabled }: UseRunCampaignTrialsParams) {
  const [pageIndex, setPageIndex] = useState(0);
  const [searchQuery, setSearchQuery] = useState("");
  const [statusFilter, setStatusFilter] = useState<CampaignStatusFilter>("all");
  const [gateFilter, setGateFilter] = useState<CampaignGateFilter>("all");
  const [sort, setSort] = useState<CampaignSortKey>("run_index_desc");

  useEffect(() => {
    setPageIndex(0);
  }, [searchQuery, statusFilter, gateFilter, sort, runId]);

  const offset = pageIndex * PAGE_SIZE;
  const query = useQuery({
    queryKey: ["run-campaign-trials", runId, PAGE_SIZE, offset, searchQuery, statusFilter, gateFilter, sort],
    queryFn: () =>
      getRunCampaignTrials(authedFetch, runId, {
        limit: PAGE_SIZE,
        offset,
        q: searchQuery.trim(),
        status_filter: statusFilter,
        gate_filter: gateFilter,
        sort
      }),
    enabled: enabled && Boolean(runId)
  });

  const total = Number(query.data?.total || 0);
  const totalPages = Math.max(1, Math.ceil(total / PAGE_SIZE));
  const canGoPrev = pageIndex > 0;
  const canGoNext = pageIndex + 1 < totalPages;

  const rows = useMemo(() => query.data?.rows || [], [query.data?.rows]);

  return {
    query,
    rows,
    pageIndex,
    total,
    totalPages,
    pageSize: PAGE_SIZE,
    canGoPrev,
    canGoNext,
    searchQuery,
    statusFilter,
    gateFilter,
    sort,
    setPageIndex,
    setSearchQuery,
    setStatusFilter,
    setGateFilter,
    setSort
  };
}
