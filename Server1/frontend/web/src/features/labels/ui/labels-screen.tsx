"use client";

import { Tag, Tags, Plus, Search } from "lucide-react";
import Link from "next/link";
import { useAuthedApi } from "@/shared/lib/use-authed-api";
import { KpiCard } from "@/shared/ui/kpi-card";
import { PageHeader } from "@/shared/ui/page-header";
import { RowActionsMenu } from "@/shared/ui/row-actions-menu";
import { TableCard } from "@/shared/ui/table-card";
import { useLabelsListController } from "../hooks/use-labels-list-controller";

function formatTimestamp(value: string): string {
  const parsed = new Date(value);
  if (Number.isNaN(parsed.valueOf())) {
    return value;
  }
  return parsed.toLocaleString("en-US", { month: "short", day: "2-digit", year: "numeric" });
}

export function LabelsScreen() {
  const { authedFetch, isLoaded, isSignedIn } = useAuthedApi();
  const controller = useLabelsListController({ authedFetch, isLoaded, isSignedIn });

  return (
    <section className="app-page">
      <PageHeader
        title="Labels"
        description="Manage saved label sets and prepare objective-specific targets for New Run packaging."
      />

      <div className="kpi-grid">
        <KpiCard icon={<Tag />} label="Ready Labels" value={controller.readyCount} tone="green" />
        <KpiCard icon={<Tags />} label="Objectives" value={controller.objectiveCount} tone="purple" />
        <KpiCard icon="H" label="Horizon" value="Derived Bars" />
        <KpiCard icon="SQL" label="Delete Mode" value="Hard" />
      </div>

      {!controller.isLoaded ? <div className="card muted">Auth loading...</div> : null}
      {controller.isLoaded && !controller.isSignedIn ? <div className="card muted">Sign in required.</div> : null}
      {controller.errorText ? <div className="card muted">{controller.errorText}</div> : null}
      {controller.message ? <div className="card muted">{controller.message}</div> : null}

      <div className="card toolbar toolbar--with-action">
        <label className="top-search" style={{ width: "100%" }}><Search size={18} /><input value={controller.search} onChange={(event) => controller.setSearch(event.target.value)} placeholder="Search label sets..." /></label>
        <select value={controller.objectiveFilter} onChange={(event) => controller.setObjectiveFilter(event.target.value)}>
          <option value="all">All objectives</option>
          {controller.objectives.map((item) => <option key={item}>{item}</option>)}
        </select>
        <Link className="button primary toolbar__action" href="/labels/new"><Plus size={18} /> New Label Set</Link>
      </div>

      <TableCard>
        <table><thead><tr><th>Label Set</th><th>Objective</th><th>Output</th><th>Source Groups</th><th>Status</th><th>Updated</th><th>Action</th></tr></thead>
          <tbody>{controller.filtered.map((item) => <tr key={item.id}><td><strong>{item.name}</strong><div className="muted">{item.description || "-"}</div></td><td>{item.objective}</td><td>{item.output_format}</td><td>{item.required_source_groups.join(", ") || "-"}</td><td><span className="status-badge status-badge--success">{item.status}</span></td><td>{formatTimestamp(item.updated_at)}</td><td><RowActionsMenu actions={[{ label: "Edit", href: `/labels/${item.id}/edit` }, { label: "Duplicate", href: `/labels/new?from=${item.id}` }, { label: "Delete", onSelect: () => controller.deleteLabelSet(item.id), danger: true, disabled: controller.deletePending }]} /></td></tr>)}
          {controller.filtered.length === 0 && !controller.loading ? <tr><td colSpan={7} className="muted">No label sets found.</td></tr> : null}</tbody></table>
      </TableCard>
    </section>
  );
}
