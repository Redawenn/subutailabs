"use client";

import { Plus, Search, SlidersHorizontal, Sparkles } from "lucide-react";
import Link from "next/link";
import { useAuthedApi } from "@/shared/lib/use-authed-api";
import { KpiCard } from "@/shared/ui/kpi-card";
import { PageHeader } from "@/shared/ui/page-header";
import { RowActionsMenu } from "@/shared/ui/row-actions-menu";
import { TableCard } from "@/shared/ui/table-card";
import { useStrategiesListController } from "../hooks/use-strategies-list-controller";

function formatTimestamp(value: string): string {
  const parsed = new Date(value);
  if (Number.isNaN(parsed.valueOf())) {
    return value;
  }
  return parsed.toLocaleString("en-US", { month: "short", day: "2-digit", year: "numeric" });
}

export function StrategiesScreen() {
  const { authedFetch, isLoaded, isSignedIn } = useAuthedApi();
  const controller = useStrategiesListController({ authedFetch, isLoaded, isSignedIn });

  return (
    <section className="app-page">
      <PageHeader
        title="Strategies"
        description="Build and manage rule-based strategies over saved feature outputs."
      />

      <div className="kpi-grid">
        <KpiCard icon={<SlidersHorizontal />} label="Ready Strategies" value={controller.readyCount} tone="green" />
        <KpiCard icon={<Sparkles />} label="Directions" value={controller.directionCount} tone="purple" />
        <KpiCard icon="RB" label="Mode" value="Rule-Based" />
        <KpiCard icon="TF" label="Timeframes" value="5m–4h" />
      </div>

      {!controller.isLoaded ? <div className="card muted">Auth loading...</div> : null}
      {controller.isLoaded && !controller.isSignedIn ? <div className="card muted">Sign in required.</div> : null}
      {controller.errorText ? <div className="card muted">{controller.errorText}</div> : null}
      {controller.message ? <div className="card muted">{controller.message}</div> : null}

      <div className="card toolbar toolbar--with-action">
        <label className="top-search" style={{ width: "100%" }}>
          <Search size={18} />
          <input value={controller.search} onChange={(event) => controller.setSearch(event.target.value)} placeholder="Search strategies..." />
        </label>
        <select value={controller.directionFilter} onChange={(event) => controller.setDirectionFilter(event.target.value)}>
          <option value="all">All directions</option>
          {controller.directions.map((item) => <option key={item}>{item}</option>)}
        </select>
        <Link className="button primary toolbar__action" href="/strategies/new"><Plus size={18} /> New Strategy</Link>
      </div>

      <TableCard>
        <table>
          <thead>
            <tr>
              <th>Strategy</th>
              <th>Direction</th>
              <th>Dataset</th>
              <th>Feature Set</th>
              <th>Required Features</th>
              <th>Status</th>
              <th>Updated</th>
              <th>Action</th>
            </tr>
          </thead>
          <tbody>
            {controller.filtered.map((item) => (
              <tr key={item.id}>
                <td>
                  <strong>{item.name}</strong>
                  <div className="muted">{item.description || "-"}</div>
                </td>
                <td>{item.direction}</td>
                <td>{item.dataset_name || item.dataset_id}</td>
                <td>{item.feature_set_name || item.feature_set_id}</td>
                <td>{item.required_features.join(", ") || "-"}</td>
                <td><span className="status-badge status-badge--success">{item.status}</span></td>
                <td>{formatTimestamp(item.updated_at)}</td>
                <td>
                  <RowActionsMenu actions={[
                    { label: "Edit", href: `/strategies/${item.id}` },
                    { label: "Delete", onSelect: () => controller.deleteStrategyById(item.id), danger: true, disabled: controller.deletePending }
                  ]} />
                </td>
              </tr>
            ))}
            {controller.filtered.length === 0 && !controller.loading ? <tr><td colSpan={8} className="muted">No strategies found.</td></tr> : null}
          </tbody>
        </table>
      </TableCard>
    </section>
  );
}
