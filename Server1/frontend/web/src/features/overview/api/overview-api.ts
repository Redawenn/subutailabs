import { type ApiFetchOptions } from "@/shared/lib/api";
import { overviewSchema } from "@/shared/lib/schemas";

export type AuthedFetch = <T>(path: string, options?: ApiFetchOptions<T>) => Promise<T>;

export function getOverview(authedFetch: AuthedFetch) {
  return authedFetch("/api/v1/overview", { schema: overviewSchema });
}
