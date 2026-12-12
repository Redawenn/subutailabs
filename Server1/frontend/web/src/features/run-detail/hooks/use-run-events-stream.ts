import { useEffect } from "react";
import { API_BASE } from "@/shared/lib/api";
import { runEventSchema, type RunEvent } from "@/shared/lib/schemas";
import { createRunEventsSession, type AuthedFetch } from "../api/run-detail-api";

type UseRunEventsStreamParams = {
  runId: string;
  authedFetch: AuthedFetch;
  isLoaded: boolean;
  isSignedIn: boolean;
  getLastEventId: () => number;
  onEvent: (event: RunEvent) => void;
  onStatusChange: (status: string) => void;
};

export function useRunEventsStream({
  runId,
  authedFetch,
  isLoaded,
  isSignedIn,
  getLastEventId,
  onEvent,
  onStatusChange
}: UseRunEventsStreamParams) {
  useEffect(() => {
    if (!runId || !isLoaded || !isSignedIn) {
      return;
    }

    let eventSource: EventSource | null = null;
    let closed = false;
    let reconnectTimer: ReturnType<typeof setTimeout> | null = null;

    const scheduleReconnect = () => {
      if (closed || reconnectTimer) {
        return;
      }
      reconnectTimer = setTimeout(() => {
        reconnectTimer = null;
        void connect();
      }, 1500);
    };

    const onRunEvent = (rawEvent: MessageEvent) => {
      try {
        const parsed = runEventSchema.safeParse(JSON.parse(rawEvent.data));
        if (!parsed.success) {
          return;
        }
        onEvent(parsed.data);
      } catch {
        // no-op
      }
    };

    const onError = () => {
      onStatusChange("disconnected");
      if (eventSource) {
        eventSource.removeEventListener("run_event", onRunEvent as EventListener);
        eventSource.removeEventListener("error", onError as EventListener);
        eventSource.close();
        eventSource = null;
      }
      scheduleReconnect();
    };

    const connect = async () => {
      if (closed) {
        return;
      }

      try {
        onStatusChange("connecting");
        await createRunEventsSession(authedFetch, runId);
      } catch (error) {
        onStatusChange(`session_error: ${String(error)}`);
        return;
      }

      if (closed) {
        return;
      }

      const streamUrl = `${API_BASE}/api/v1/runs/${runId}/events/stream?last_event_id=${getLastEventId()}`;
      eventSource = new EventSource(streamUrl, { withCredentials: true });
      eventSource.addEventListener("run_event", onRunEvent as EventListener);
      eventSource.addEventListener("error", onError as EventListener);
      onStatusChange("connected");
    };

    void connect();

    return () => {
      closed = true;
      if (reconnectTimer) {
        clearTimeout(reconnectTimer);
      }
      if (eventSource) {
        eventSource.removeEventListener("run_event", onRunEvent as EventListener);
        eventSource.removeEventListener("error", onError as EventListener);
        eventSource.close();
      }
      onStatusChange("closed");
    };
  }, [authedFetch, getLastEventId, isLoaded, isSignedIn, onEvent, onStatusChange, runId]);
}
