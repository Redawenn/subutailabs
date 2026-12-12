"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useMemo, useState } from "react";
import type { AdminPlanAssignRequest } from "@/shared/lib/schemas";
import { useAuthedApi } from "@/shared/lib/use-authed-api";
import { PageHeader } from "@/shared/ui/page-header";
import { TableCard } from "@/shared/ui/table-card";
import { assignAdminPlan, getAdminMe, listAdminAuditLogs } from "../api/admin-api";

const PAGE_LIMIT = 50;

type AuditOutcomeFilter = "all" | "success" | "denied" | "failed";

function buildPlanPayload(args: {
  targetUserId: string;
  planKey: "free" | "starter" | "pro" | "enterprise";
  note: string;
}): AdminPlanAssignRequest {
  const payload: AdminPlanAssignRequest = {
    plan_key: args.planKey,
    target_user_id: args.targetUserId.trim()
  };
  if (args.note.trim()) {
    payload.note = args.note.trim();
  }
  return payload;
}

function formatCompactDate(rawIso: string): string {
  const dt = new Date(rawIso);
  if (!Number.isFinite(dt.getTime())) {
    return rawIso;
  }
  return dt.toLocaleString("en-GB", {
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
    hour: "2-digit",
    minute: "2-digit",
    second: "2-digit",
    hour12: false
  });
}

function stringifyDetails(details: Record<string, unknown>): string {
  const keys = Object.keys(details || {});
  if (keys.length === 0) {
    return "-";
  }
  const raw = JSON.stringify(details);
  if (raw.length <= 120) {
    return raw;
  }
  return `${raw.slice(0, 117)}...`;
}

export function AdminScreen() {
  const { authedFetch, isLoaded, isSignedIn } = useAuthedApi();
  const queryClient = useQueryClient();
  const enabled = isLoaded && isSignedIn;

  const [targetUserId, setTargetUserId] = useState("");
  const [planKey, setPlanKey] = useState<"free" | "starter" | "pro" | "enterprise">("free");
  const [note, setNote] = useState("");
  const [outcomeFilter, setOutcomeFilter] = useState<AuditOutcomeFilter>("all");
  const [actionFilter, setActionFilter] = useState("");
  const [page, setPage] = useState(1);
  const [assignFeedback, setAssignFeedback] = useState<string>("");

  const meQuery = useQuery({
    queryKey: ["admin", "me"],
    queryFn: () => getAdminMe(authedFetch),
    enabled
  });

  const auditQuery = useQuery({
    queryKey: ["admin", "audit-logs", page, outcomeFilter, actionFilter],
    queryFn: () => listAdminAuditLogs(authedFetch, {
      limit: PAGE_LIMIT,
      offset: (page - 1) * PAGE_LIMIT,
      outcome: outcomeFilter,
      action: actionFilter
    }),
    enabled: enabled && meQuery.isSuccess
  });

  const assignMutation = useMutation({
    mutationFn: () => assignAdminPlan(
      authedFetch,
      buildPlanPayload({
        targetUserId,
        planKey,
        note
      })
    ),
    onSuccess: (result) => {
      setAssignFeedback(`Plan assigned: ${result.user_id} -> ${result.plan_key}`);
      setTargetUserId("");
      setNote("");
      queryClient.invalidateQueries({ queryKey: ["admin", "audit-logs"] });
    },
    onError: (error) => {
      setAssignFeedback(String(error));
    }
  });

  const auditRows = auditQuery.data?.rows || [];
  const total = Number(auditQuery.data?.total || 0);
  const pageCount = Math.max(1, Math.ceil(total / PAGE_LIMIT));
  const canPrev = page > 1;
  const canNext = page < pageCount;

  const hasAccessError = useMemo(() => {
    if (!meQuery.error) {
      return "";
    }
    return String(meQuery.error);
  }, [meQuery.error]);

  return (
    <section className="app-page">
      <PageHeader
        title="Admin Panel"
        description="Hidden management view for plan assignment and append-only admin audit records."
      />

      {!isLoaded ? <p className="muted">Auth loading...</p> : null}
      {isLoaded && !isSignedIn ? <p className="muted">Sign in required.</p> : null}
      {meQuery.isLoading ? <p className="muted">Verifying admin access...</p> : null}
      {hasAccessError ? <div className="card muted">{hasAccessError}</div> : null}

      {meQuery.data ? (
        <article className="card">
          <div className="section-title-row">
            <h3>Admin Identity</h3>
            <span className="soft-pill">{meQuery.data.user_id.slice(0, 8)}...</span>
          </div>
          <div className="summary-list" style={{ marginTop: 10 }}>
            <div className="summary-row"><span>User ID</span><strong>{meQuery.data.user_id}</strong></div>
            <div className="summary-row"><span>Email</span><strong>{meQuery.data.email || "-"}</strong></div>
            <div className="summary-row"><span>Status</span><strong>{meQuery.data.is_active ? "active" : "inactive"}</strong></div>
          </div>
        </article>
      ) : null}

      {meQuery.isSuccess ? (
        <article className="card">
          <div className="section-title-row">
            <h3>Assign Plan</h3>
          </div>
          <div className="form-grid" style={{ marginTop: 12 }}>
            <label>
              Plan
              <select value={planKey} onChange={(event) => setPlanKey(event.target.value as "free" | "starter" | "pro" | "enterprise")}>
                <option value="free">free</option>
                <option value="starter">starter</option>
                <option value="pro">pro</option>
                <option value="enterprise">enterprise</option>
              </select>
            </label>
            <label style={{ gridColumn: "1 / -1" }}>
              Target User ID (UUID)
              <input
                value={targetUserId}
                onChange={(event) => setTargetUserId(event.target.value)}
                placeholder="00000000-0000-0000-0000-000000000000"
              />
            </label>
            <label style={{ gridColumn: "1 / -1" }}>
              Note (optional)
              <textarea value={note} onChange={(event) => setNote(event.target.value)} />
            </label>
          </div>
          <div className="form-actions">
            <button
              type="button"
              className="primary"
              onClick={() => {
                if (!targetUserId.trim()) {
                  setAssignFeedback("Target user id is required.");
                  return;
                }
                setAssignFeedback("");
                assignMutation.mutate();
              }}
              disabled={assignMutation.isPending}
            >
              {assignMutation.isPending ? "Assigning..." : "Assign Plan"}
            </button>
          </div>
          {assignFeedback ? <p className="muted">{assignFeedback}</p> : null}
        </article>
      ) : null}

      {meQuery.isSuccess ? (
        <TableCard
          title="Admin Audit Logs"
          action={<span className="muted">{total} total</span>}
          footer={
            <>
              <span className="muted">Page {page} / {pageCount}</span>
              <div className="pagination">
                <button type="button" onClick={() => canPrev && setPage(page - 1)} disabled={!canPrev}>Prev</button>
                <button type="button" onClick={() => canNext && setPage(page + 1)} disabled={!canNext}>Next</button>
              </div>
            </>
          }
        >
          <table>
            <thead>
              <tr>
                <th style={{ width: 180 }}>Occurred</th>
                <th>Action</th>
                <th>Outcome</th>
                <th>Method</th>
                <th>Endpoint</th>
                <th>Actor</th>
                <th>Target</th>
                <th>Details</th>
              </tr>
              <tr>
                <th colSpan={2}>
                  <input
                    value={actionFilter}
                    onChange={(event) => {
                      setPage(1);
                      setActionFilter(event.target.value);
                    }}
                    placeholder="Filter action"
                  />
                </th>
                <th>
                  <select value={outcomeFilter} onChange={(event) => {
                    setPage(1);
                    setOutcomeFilter(event.target.value as AuditOutcomeFilter);
                  }}>
                    <option value="all">all</option>
                    <option value="success">success</option>
                    <option value="denied">denied</option>
                    <option value="failed">failed</option>
                  </select>
                </th>
                <th colSpan={5} />
              </tr>
            </thead>
            <tbody>
              {auditRows.map((row) => (
                <tr key={row.id}>
                  <td>{formatCompactDate(row.occurred_at)}</td>
                  <td>{row.action}</td>
                  <td>{row.outcome}</td>
                  <td>{row.http_method}</td>
                  <td>{row.endpoint}</td>
                  <td>{row.actor_user_id || "-"}</td>
                  <td>{row.target_user_id || "-"}</td>
                  <td title={JSON.stringify(row.details)}>{stringifyDetails(row.details)}</td>
                </tr>
              ))}
              {!auditQuery.isLoading && auditRows.length === 0 ? (
                <tr>
                  <td colSpan={8} className="muted">No audit rows found.</td>
                </tr>
              ) : null}
            </tbody>
          </table>
        </TableCard>
      ) : null}
    </section>
  );
}
