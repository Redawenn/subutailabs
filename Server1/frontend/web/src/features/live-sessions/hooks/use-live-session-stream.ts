import { useEffect, useRef } from "react";
import { API_BASE } from "@/shared/lib/api";
import { liveSessionEventSchema, type LiveSessionEvent } from "@/shared/lib/schemas-live";
import { createLiveEventsSession, type AuthedFetch } from "../api/live-sessions-api";

type Params = {
  sessionId: string;
  authedFetch: AuthedFetch;
  isLoaded: boolean;
  isSignedIn: boolean;
  getLastEventId: () => number;
  onEvent: (event: LiveSessionEvent & { id?: number }) => void;
  onStatusChange: (status: string) => void;
};

// SSE is only an ACCELERATOR; all data already arrives via polling (DB authoritative).
// So it must never "storm" even if the connection drops: as errors accumulate the
// delay grows exponentially (2s -> 30s), and after a threshold it quietly retries once a
// minute. Otherwise a POST /events/session + a new EventSource would open every ~1.5s,
// fill the browser's ~6-connection limit to :8000 and block POLLING (heartbeat/timeline)
// too -> the detail screen would freeze. The circuit breaker prevents this permanently.
const BASE_DELAY_MS = 2000;
const MAX_DELAY_MS = 30000;
const BREAKER_THRESHOLD = 5; // slow mode (once a minute) after this many consecutive errors
const BREAKER_DELAY_MS = 60000;

export function useLiveSessionStream({
  sessionId,
  authedFetch,
  isLoaded,
  isSignedIn,
  getLastEventId,
  onEvent,
  onStatusChange
}: Params) {
  // Keep callbacks/closures in refs. The effect is ONLY rebuilt when sessionId/auth change;
  // there is NO tear-down/reconnect on every render (e.g. the 1s countdown tick on the detail
  // screen + authedFetch being recreated when the Clerk getToken identity changes).
  const authedFetchRef = useRef(authedFetch);
  const getLastEventIdRef = useRef(getLastEventId);
  const onEventRef = useRef(onEvent);
  const onStatusChangeRef = useRef(onStatusChange);
  authedFetchRef.current = authedFetch;
  getLastEventIdRef.current = getLastEventId;
  onEventRef.current = onEvent;
  onStatusChangeRef.current = onStatusChange;

  useEffect(() => {
    if (!sessionId || !isLoaded || !isSignedIn) {
      return;
    }
    let eventSource: EventSource | null = null;
    let closed = false;
    let reconnectTimer: ReturnType<typeof setTimeout> | null = null;
    let failures = 0;

    const nextDelay = () => {
      if (failures >= BREAKER_THRESHOLD) return BREAKER_DELAY_MS;
      // 1st error -> 2s, 2nd -> 4s, 3rd -> 8s ... capped at 30s.
      return Math.min(MAX_DELAY_MS, BASE_DELAY_MS * 2 ** Math.max(0, failures - 1));
    };

    const teardownEventSource = () => {
      if (eventSource) {
        eventSource.removeEventListener("open", onOpen as EventListener);
        eventSource.removeEventListener("live_event", onLiveEvent as EventListener);
        eventSource.removeEventListener("error", onErr as EventListener);
        eventSource.close();
        eventSource = null;
      }
    };

    const scheduleReconnect = () => {
      if (closed || reconnectTimer) return;
      reconnectTimer = setTimeout(() => {
        reconnectTimer = null;
        void connect();
      }, nextDelay());
    };

    const onOpen = () => {
      failures = 0; // successful connection -> reset the backoff
      onStatusChangeRef.current("connected");
    };

    const onLiveEvent = (raw: MessageEvent) => {
      try {
        const parsed = liveSessionEventSchema.safeParse(JSON.parse(raw.data));
        if (!parsed.success) return;
        onEventRef.current(parsed.data);
      } catch {
        // no-op
      }
    };

    const onErr = () => {
      failures += 1;
      onStatusChangeRef.current("disconnected");
      teardownEventSource();
      scheduleReconnect();
    };

    const connect = async () => {
      if (closed) return;
      try {
        onStatusChangeRef.current("connecting");
        await createLiveEventsSession(authedFetchRef.current, sessionId);
      } catch {
        // The stream session/cookie could not be set up: do not storm, retry quietly with backoff.
        failures += 1;
        onStatusChangeRef.current("disconnected");
        scheduleReconnect();
        return;
      }
      if (closed) return;
      const url = `${API_BASE}/api/v1/live-sessions/${sessionId}/events/stream?last_event_id=${getLastEventIdRef.current()}`;
      const es = new EventSource(url, { withCredentials: true });
      eventSource = es;
      es.addEventListener("open", onOpen as EventListener);
      es.addEventListener("live_event", onLiveEvent as EventListener);
      es.addEventListener("error", onErr as EventListener);
    };

    void connect();

    return () => {
      closed = true;
      if (reconnectTimer) clearTimeout(reconnectTimer);
      teardownEventSource();
      onStatusChangeRef.current("closed");
    };
  }, [isLoaded, isSignedIn, sessionId]);
}
