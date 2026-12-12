"use client";

import { useAuth } from "@clerk/nextjs";
import { useCallback } from "react";
import { apiFetch, apiFetchBlob, ApiError, ApiFetchOptions } from "./api";

// Clerk session tokens are short-lived; a token cached during polling may get a 401 when it
// reaches the backend at the expiry boundary. In that case the token is force-refreshed with
// skipCache and the request is retried once.
function isUnauthorized(error: unknown): boolean {
  return error instanceof ApiError && error.status === 401;
}

export function useAuthedApi() {
  const { getToken, isLoaded, isSignedIn } = useAuth();
  const signedIn = Boolean(isSignedIn);

  const authedFetch = useCallback(
    async <T>(path: string, options?: ApiFetchOptions<T>): Promise<T> => {
      if (!isLoaded || !signedIn) {
        throw new Error("Authentication required");
      }
      const token = await getToken();
      if (!token) {
        throw new Error("Could not get a session token");
      }
      try {
        return await apiFetch<T>(path, { ...options, token });
      } catch (error) {
        if (!isUnauthorized(error)) {
          throw error;
        }
        const freshToken = await getToken({ skipCache: true });
        if (!freshToken) {
          throw error;
        }
        return await apiFetch<T>(path, { ...options, token: freshToken });
      }
    },
    [getToken, isLoaded, signedIn]
  );

  const authedFetchBlob = useCallback(
    async (path: string, options?: RequestInit): Promise<Blob> => {
      if (!isLoaded || !signedIn) {
        throw new Error("Authentication required");
      }
      const token = await getToken();
      if (!token) {
        throw new Error("Could not get a session token");
      }
      try {
        return await apiFetchBlob(path, { ...options, token });
      } catch (error) {
        if (!isUnauthorized(error)) {
          throw error;
        }
        const freshToken = await getToken({ skipCache: true });
        if (!freshToken) {
          throw error;
        }
        return await apiFetchBlob(path, { ...options, token: freshToken });
      }
    },
    [getToken, isLoaded, signedIn]
  );

  return { authedFetch, authedFetchBlob, isLoaded, isSignedIn: signedIn };
}
