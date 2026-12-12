"use client";

import { Boxes, CheckCircle2, Clock3, Database, Plus, Search } from "lucide-react";
import Link from "next/link";
import { useAuthedApi } from "@/shared/lib/use-authed-api";
import { KpiCard } from "@/shared/ui/kpi-card";
import { PageHeader } from "@/shared/ui/page-header";
import { RowActionsMenu } from "@/shared/ui/row-actions-menu";
import { TableCard } from "@/shared/ui/table-card";
import { useFeatureSetsListController } from "../hooks/use-feature-sets-list-controller";

function formatTimestamp(value: string): string {
  const parsed = new Date(value);
  return Number.isNaN(parsed.valueOf()) ? value : parsed.toLocaleString("en-US", { month: "short", day: "2-digit", year: "numeric" });
}

export function FeatureSetsListScreen() {
  const { authedFetch, isLoaded, isSignedIn } = useAuthedApi();
  const controller = useFeatureSetsListController({ authedFetch, isLoaded, isSignedIn });

  return (
    <section className="app-page">
      <PageHeader title="Features" description="Manage saved feature sets and open workflow-based builders." />
      <div className="kpi-grid">
        <KpiCard icon={<CheckCircle2 />} label="Ready Sets" value={controller.readyCount} tone="green" />
        <KpiCard icon={<Boxes />} label="Feature Columns" value={controller.featureCount} tone="purple" />
        <KpiCard icon={<Clock3 />} label="Req. Lookback" value={controller.reqLookback} />
        <KpiCard icon={<Database />} label="Data Inputs" value={controller.dataInputs} />
      </div>
      {!controller.isLoaded ? <div className="card muted">Auth loading...</div> : null}
      {controller.isLoaded && !controller.isSignedIn ? <div className="card muted">Sign in required.</div> : null}
      {controller.errorText ? <div className="card muted">{controller.errorText}</div> : null}
      {controller.message ? <div className="card muted">{controller.message}</div> : null}
      <div className="card toolbar toolbar--with-action">
        <label className="top-search" style={{ width: "100%" }}><Search size={18} /><input value={controller.search} onChange={(event) => controller.setSearch(event.target.value)} placeholder="Search feature sets..." /></label>
        <Link className="button primary toolbar__action" href="/features/new"><Plus size={18} /> New Feature Set</Link>
      </div>
      <TableCard>
        <table><thead><tr><th>Name</th><th>Features</th><th>Source Groups</th><th>Lookback</th><th>Status</th><th>Updated</th><th>Action</th></tr></thead>
          <tbody>{controller.filtered.map((item) => <tr key={item.id}><td><strong>{item.name}</strong><div className="muted">{item.description || "-"}</div></td><td>{item.feature_columns.join(", ") || "-"}</td><td>{item.required_source_groups.join(", ") || "-"}</td><td>{item.max_lookback_bars}</td><td><span className="status-badge status-badge--success">{item.status}</span></td><td>{formatTimestamp(item.updated_at)}</td><td><RowActionsMenu actions={[{ label: "Edit", href: `/features/${item.id}` }, { label: "Delete", onSelect: () => controller.deleteFeatureSet(item.id), danger: true, disabled: controller.deletePending }]} /></td></tr>)}
          {controller.filtered.length === 0 && !controller.loading ? <tr><td colSpan={7} className="muted">No feature sets found.</td></tr> : null}</tbody></table>
      </TableCard>
    </section>
  );
}
