"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { BrainCircuit, CheckCircle2, Plus, Search, SlidersHorizontal } from "lucide-react";
import Link from "next/link";
import { useMemo, useState } from "react";
import { useAuthedApi } from "@/shared/lib/use-authed-api";
import type { SavedModel } from "@/shared/lib/schemas";
import { KpiCard } from "@/shared/ui/kpi-card";
import { PageHeader } from "@/shared/ui/page-header";
import { RowActionsMenu } from "@/shared/ui/row-actions-menu";
import { TableCard } from "@/shared/ui/table-card";
import { deleteModel, listModels } from "../api/models-api";

function StatusPill({ status }: { status: string }) {
  return <span className="status-badge status-badge--success">{status}</span>;
}

function getParam(model: SavedModel, key: string): string {
  const params = model.modeltrainer.lightgbm_params;
  if (!params || typeof params !== "object" || Array.isArray(params)) {
    return "-";
  }
  const value = (params as Record<string, unknown>)[key];
  return value === undefined || value === null ? "-" : String(value);
}

export function ModelsCatalogScreen() {
  const { authedFetch, isLoaded, isSignedIn } = useAuthedApi();
  const queryClient = useQueryClient();
  const [search, setSearch] = useState("");
  const [objective, setObjective] = useState("all");
  const [message, setMessage] = useState("");

  const listQuery = useQuery({ queryKey: ["saved-models"], queryFn: () => listModels(authedFetch), enabled: isLoaded && isSignedIn });
  const deleteMutation = useMutation({
    mutationFn: (modelId: string) => deleteModel(authedFetch, modelId),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["saved-models"] });
      setMessage("Model deleted.");
    },
    onError: (error) => setMessage(String(error))
  });

  const models = listQuery.data || [];
  const objectives = useMemo(() => [...new Set(models.map((item) => item.objective))], [models]);
  const filtered = models.filter((item) => {
    const haystack = `${item.name} ${item.description || ""} ${item.model_type} ${item.objective} ${item.status}`.toLowerCase();
    return (!search.trim() || haystack.includes(search.trim().toLowerCase())) &&
      (objective === "all" || item.objective === objective);
  });

  return (
    <section className="app-page">
      <PageHeader
        title="Models"
        description="Maintain ready LightGBM configurations for New Run. Unsupported model families are intentionally excluded."
      />

      <div className="kpi-grid">
        <KpiCard icon={<BrainCircuit />} label="LightGBM Models" value={models.length} tone="purple" />
        <KpiCard icon={<CheckCircle2 />} label="Ready" value={models.length} tone="green" />
        <KpiCard icon={<SlidersHorizontal />} label="Objectives" value={objectives.length} tone="orange" />
        <KpiCard icon="LGBM" label="Allowed Family" value="LightGBM" />
      </div>

      {!isLoaded ? <div className="card muted">Auth loading...</div> : null}
      {isLoaded && !isSignedIn ? <div className="card muted">Sign in required.</div> : null}
      {listQuery.error ? <div className="card muted">{String(listQuery.error)}</div> : null}
      {message ? <div className="card muted">{message}</div> : null}

      <div className="card toolbar toolbar--with-action">
        <label className="top-search" style={{ width: "100%" }}><Search size={18} /><input value={search} onChange={(event) => setSearch(event.target.value)} placeholder="Search models..." /></label>
        <select value={objective} onChange={(event) => setObjective(event.target.value)}><option value="all">Objective</option>{objectives.map((item) => <option key={item}>{item}</option>)}</select>
        <Link href="/models/new" className="button primary toolbar__action"><Plus size={18} /> New Model</Link>
      </div>

      <TableCard>
        <table><thead><tr><th>Model</th><th>Type</th><th>Objective</th><th>Validation</th><th>Key Params</th><th>Status</th><th>Action</th></tr></thead>
          <tbody>{filtered.map((item) => <tr key={item.id}><td><strong>{item.name}</strong></td><td>{item.model_type}</td><td>{item.objective}</td><td>{item.validation_strategy}</td><td>lr {getParam(item, "learning_rate")} | leaves {getParam(item, "num_leaves")}</td><td><StatusPill status={item.status} /></td><td><RowActionsMenu actions={[{ label: "Delete", onSelect: () => deleteMutation.mutate(item.id), disabled: deleteMutation.isPending, danger: true }]} /></td></tr>)}
          {filtered.length === 0 && !listQuery.isLoading ? <tr><td colSpan={7} className="muted">No models found.</td></tr> : null}</tbody></table>
      </TableCard>
    </section>
  );
}
