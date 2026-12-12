import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useMemo, useState } from "react";
import {
  createLiveSession,
  getCompletedRunsForLive,
  getLiveSessions,
  pauseLiveSession,
  resumeLiveSession,
  stopLiveSession,
  type AuthedFetch
} from "../api/live-sessions-api";

type Params = { authedFetch: AuthedFetch; isLoaded: boolean; isSignedIn: boolean };

const ACTIVE = ["starting", "live_running", "live_paused"];

export function useLiveSessionsData({ authedFetch, isLoaded, isSignedIn }: Params) {
  const queryClient = useQueryClient();
  const [message, setMessage] = useState("");

  const sessionsQuery = useQuery({
    queryKey: ["live-sessions"],
    queryFn: () => getLiveSessions(authedFetch),
    enabled: isLoaded && isSignedIn,
    refetchInterval: 4000
  });

  const completedRunsQuery = useQuery({
    queryKey: ["live-completed-runs"],
    queryFn: () => getCompletedRunsForLive(authedFetch),
    enabled: isLoaded && isSignedIn
  });

  const invalidate = async () => {
    await queryClient.invalidateQueries({ queryKey: ["live-sessions"] });
  };

  const startMutation = useMutation({
    mutationFn: (sourceRunId: string) => createLiveSession(authedFetch, { source_run_id: sourceRunId }),
    onSuccess: async () => {
      await invalidate();
      setMessage("Live session started");
    },
    onError: (error) => setMessage(String(error))
  });

  const stopMutation = useMutation({
    mutationFn: (sessionId: string) => stopLiveSession(authedFetch, sessionId),
    onSuccess: invalidate,
    onError: (error) => setMessage(String(error))
  });
  const pauseMutation = useMutation({
    mutationFn: (sessionId: string) => pauseLiveSession(authedFetch, sessionId),
    onSuccess: invalidate
  });
  const resumeMutation = useMutation({
    mutationFn: (sessionId: string) => resumeLiveSession(authedFetch, sessionId),
    onSuccess: invalidate
  });

  const sessions = useMemo(() => sessionsQuery.data?.sessions ?? [], [sessionsQuery.data]);
  const activeCount = sessions.filter((s) => ACTIVE.includes(String(s.status).toLowerCase())).length;

  // Picker: only completed runs that have a trained model.
  const completedRuns = useMemo(
    () =>
      (completedRunsQuery.data ?? []).filter(
        (r) => String(r.status || "").toLowerCase() === "completed" && r.run_type !== "rule_based"
      ),
    [completedRunsQuery.data]
  );

  return {
    sessionsQuery,
    sessions,
    activeCount,
    completedRuns,
    message,
    isLoaded,
    isSignedIn,
    startLive: startMutation.mutate,
    startPending: startMutation.isPending,
    stopLive: stopMutation.mutate,
    pauseLive: pauseMutation.mutate,
    resumeLive: resumeMutation.mutate,
    errorText: sessionsQuery.error ? String(sessionsQuery.error) : ""
  };
}
