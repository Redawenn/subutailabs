import { ZodType } from "zod";

export const API_BASE =
  process.env.NEXT_PUBLIC_API_BASE_URL?.trim() || "http://localhost:8000";

// API error response; carries the HTTP status so the calling layer can decide
// (e.g. refresh the token + retry on 401).
export class ApiError extends Error {
  readonly status: number;
  constructor(status: number, message: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
  }
}

export type ApiFetchOptions<T> = RequestInit & {
  token?: string | null;
  schema?: ZodType<T>;
};

export type ApiBinaryFetchOptions = RequestInit & {
  token?: string | null;
};

export async function apiFetch<T>(
  path: string,
  options?: ApiFetchOptions<T>
): Promise<T> {
  const headers = new Headers(options?.headers || {});
  headers.set("Content-Type", "application/json");
  const token = String(options?.token || "").trim();
  if (token) {
    headers.set("Authorization", `Bearer ${token}`);
  }

  let response: Response;
  try {
    response = await fetch(`${API_BASE}${path}`, {
      // The SSE stream-session endpoints (POST /events/session) return Set-Cookie in the
      // response; in a cross-origin setup (frontend :3000, backend :8000) the browser only
      // stores this cookie if the request is credentialed. Otherwise the EventSource GET
      // /events/stream goes out without the cookie and a 401 -> connected/disconnected loop follows.
      credentials: "include",
      ...options,
      headers,
      cache: "no-store"
    });
  } catch (error) {
    throw new Error(
      `Cannot reach the API (${API_BASE}). Is Server1 running and is CORS configured correctly? Details: ${String(error)}`
    );
  }

  if (!response.ok) {
    const body = await response.text();
    throw new ApiError(response.status, parseApiErrorMessage(response.status, response.statusText, body));
  }
  if (response.status === 204 || response.status === 205) {
    return undefined as T;
  }
  const rawPayload = await response.text();
  if (!rawPayload) {
    return undefined as T;
  }
  const payload = JSON.parse(rawPayload) as unknown;
  if (options?.schema) {
    return options.schema.parse(payload);
  }
  return payload as T;
}

export async function apiFetchBlob(
  path: string,
  options?: ApiBinaryFetchOptions
): Promise<Blob> {
  const headers = new Headers(options?.headers || {});
  const token = String(options?.token || "").trim();
  if (token) {
    headers.set("Authorization", `Bearer ${token}`);
  }

  let response: Response;
  try {
    response = await fetch(`${API_BASE}${path}`, {
      credentials: "include",
      ...options,
      headers,
      cache: "no-store"
    });
  } catch (error) {
    throw new Error(
      `Cannot reach the API (${API_BASE}). Is Server1 running and is CORS configured correctly? Details: ${String(error)}`
    );
  }

  if (!response.ok) {
    const body = await response.text();
    throw new ApiError(response.status, parseApiErrorMessage(response.status, response.statusText, body));
  }

  return await response.blob();
}

function parseApiErrorMessage(status: number, statusText: string, bodyText: string): string {
  const fallback = `${status} ${statusText}: ${bodyText}`;
  const raw = String(bodyText || "").trim();
  if (!raw) {
    return `${status} ${statusText}`;
  }

  try {
    const payload = JSON.parse(raw) as unknown;
    if (!payload || typeof payload !== "object") {
      return fallback;
    }
    const payloadRecord = payload as Record<string, unknown>;
    const detail = payloadRecord.detail ?? payloadRecord;
    if (typeof detail === "string") {
      return detail;
    }
    if (!detail || typeof detail !== "object") {
      return fallback;
    }
    const detailRecord = detail as Record<string, unknown>;
    const messageCandidate =
      (typeof detailRecord.upgrade_hint === "string" && detailRecord.upgrade_hint.trim()) ||
      (typeof detailRecord.message === "string" && detailRecord.message.trim()) ||
      (typeof detailRecord.error === "string" && detailRecord.error.trim()) ||
      (typeof detailRecord.detail === "string" && detailRecord.detail.trim()) ||
      "";
    const code = typeof detailRecord.code === "string" ? detailRecord.code.trim() : "";
    if (messageCandidate && code) {
      return `[${code}] ${messageCandidate}`;
    }
    if (messageCandidate) {
      return messageCandidate;
    }
    return fallback;
  } catch {
    return fallback;
  }
}
