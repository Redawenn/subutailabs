import { useQuery } from "@tanstack/react-query";
import { getOverview, type AuthedFetch } from "../api/overview-api";

type UseOverviewDataParams = { authedFetch: AuthedFetch; isLoaded: boolean; isSignedIn: boolean };

export function useOverviewData({ authedFetch, isLoaded, isSignedIn }: UseOverviewDataParams) {
  const queriesEnabled = isLoaded && isSignedIn;
  const overviewQuery = useQuery({
    queryKey: ["overview"],
    queryFn: () => getOverview(authedFetch),
    enabled: queriesEnabled,
    refetchInterval: 10000
  });

  return {
    overviewQuery,
    overview: overviewQuery.data || null,
    isLoaded,
    isSignedIn
  };
}
