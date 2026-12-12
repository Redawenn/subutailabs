import { type ApiFetchOptions } from "@/shared/lib/api";
import {
  adminAuditLogListSchema,
  adminMeSchema,
  adminPlanAssignRequestSchema,
  adminPlanAssignResponseSchema,
  type AdminPlanAssignRequest
} from "@/shared/lib/schemas";

export type AuthedFetch = <T>(path: string, options?: ApiFetchOptions<T>) => Promise<T>;

export type AdminAuditLogQueryParams = {
  limit: number;
  offset: number;
  outcome: "all" | "success" | "denied" | "failed";
  action: string;
};

function buildAuditLogQuery(params: AdminAuditLogQueryParams): string {
  const query = new URLSearchParams();
  query.set("limit", String(Math.max(1, Math.trunc(params.limit))));
  query.set("offset", String(Math.max(0, Math.trunc(params.offset))));
  query.set("outcome", params.outcome);
  if (params.action.trim()) {
    query.set("action", params.action.trim());
  }
  return query.toString();
}

export function getAdminMe(authedFetch: AuthedFetch) {
  return authedFetch("/api/v1/admin/me", { schema: adminMeSchema });
}

export function assignAdminPlan(
  authedFetch: AuthedFetch,
  payload: AdminPlanAssignRequest
) {
  const validated = adminPlanAssignRequestSchema.parse(payload);
  return authedFetch("/api/v1/admin/plans/assign", {
    method: "POST",
    body: JSON.stringify(validated),
    schema: adminPlanAssignResponseSchema
  });
}

export function listAdminAuditLogs(
  authedFetch: AuthedFetch,
  params: AdminAuditLogQueryParams
) {
  const query = buildAuditLogQuery(params);
  return authedFetch(`/api/v1/admin/audit-logs?${query}`, { schema: adminAuditLogListSchema });
}
