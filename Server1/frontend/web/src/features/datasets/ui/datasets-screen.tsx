"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { CheckCircle2, Database, Plus, RefreshCw, Search } from "lucide-react";
import Link from "next/link";
import { useMemo, useState } from "react";
import { useAuthedApi } from "@/shared/lib/use-authed-api";
import type { SavedDataset } from "@/shared/lib/schemas";
import { KpiCard } from "@/shared/ui/kpi-card";
import { PageHeader } from "@/shared/ui/page-header";
import { RowActionsMenu } from "@/shared/ui/row-actions-menu";
import { TableCard } from "@/shared/ui/table-card";
import { deleteDataset, listDatasets } from "../api/datasets-api";

function StatusPill({ status }: { status: string }) {
  return <span className="status-badge status-badge--success">{status}</span>;
}

function formatRangeDate(value: string): string {
  const parts = value.split(".");
  if (parts.length !== 3) {
    return value;
  }
  const [day, month, year] = parts;
  const iso = `${year}-${month}-${day}T00:00:00Z`;
  const parsed = new Date(iso);
  if (Number.isNaN(parsed.valueOf())) {
    return value;
  }
  return parsed.toLocaleDateString("en-US", { month: "short", day: "2-digit", year: "numeric", timeZone: "UTC" });
}

function DatasetStats({ datasets }: { datasets: SavedDataset[] }) {
  const ready = datasets.filter((item) => item.status === "ready").length;
  const symbols = new Set(datasets.map((item) => item.symbol)).size;
  const timeframes = new Set(datasets.map((item) => item.timeframe)).size;
  return (
    <div className="kpi-grid">
      <KpiCard icon={<Database />} label="Datasets" value={datasets.length} />
      <KpiCard icon={<CheckCircle2 />} label="Ready for Training" value={ready} tone="green" />
      <KpiCard icon={<RefreshCw />} label="Symbols" value={symbols} tone="orange" />
      <KpiCard icon={<RefreshCw />} label="Timeframes" value={timeframes} />
    </div>
  );
}

export function DatasetsScreen() {
  const { authedFetch, isLoaded, isSignedIn } = useAuthedApi();
  const queryClient = useQueryClient();
  const [search, setSearch] = useState("");
  const [provider, setProvider] = useState("all");
  const [symbol, setSymbol] = useState("all");
  const [message, setMessage] = useState("");

  const listQuery = useQuery({
    queryKey: ["saved-datasets"],
    queryFn: () => listDatasets(authedFetch),
    enabled: isLoaded && isSignedIn
  });

  const deleteMutation = useMutation({
    mutationFn: (datasetId: string) => deleteDataset(authedFetch, datasetId),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["saved-datasets"] });
      setMessage("Dataset deleted.");
    },
    onError: (error) => setMessage(String(error))
  });

  const datasets = listQuery.data || [];
  const providers = useMemo(() => [...new Set(datasets.map((item) => item.provider))], [datasets]);
  const symbols = useMemo(() => [...new Set(datasets.map((item) => item.symbol))], [datasets]);
  const filtered = datasets.filter((item) => {
    const haystack = `${item.name} ${item.provider} ${item.symbol} ${item.status}`.toLowerCase();
    return (
      (!search.trim() || haystack.includes(search.trim().toLowerCase())) &&
      (provider === "all" || item.provider === provider) &&
      (symbol === "all" || item.symbol === symbol)
    );
  });

  return (
    <section className="app-page">
      <PageHeader
        title="Datasets"
        description="Manage saved market datasets and create reusable train/backtest windows."
      />
      <DatasetStats datasets={datasets} />
      {listQuery.error ? <div className="card muted">{String(listQuery.error)}</div> : null}
      {message ? <div className="card muted">{message}</div> : null}
      <div className="card toolbar toolbar--with-action">
        <label className="top-search" style={{ width: "100%" }}><Search size={18} /><input value={search} onChange={(event) => setSearch(event.target.value)} placeholder="Search datasets..." /></label>
        <select value={provider} onChange={(event) => setProvider(event.target.value)}><option value="all">All Provider</option>{providers.map((item) => <option key={item}>{item}</option>)}</select>
        <select value={symbol} onChange={(event) => setSymbol(event.target.value)}><option value="all">All Symbol</option>{symbols.map((item) => <option key={item}>{item}</option>)}</select>
        <Link href="/datasets/new" className="button primary toolbar__action"><Plus size={18} /> New Dataset</Link>
      </div>
      <TableCard>
        <table><thead><tr><th>Dataset</th><th>Provider</th><th>Symbol</th><th>Timeframe</th><th>Train Range</th><th>Backtest Range</th><th>Status</th><th>Action</th></tr></thead>
          <tbody>{filtered.map((item) => <tr key={item.id}><td><div className="table-primary-cell"><span className="asset-avatar">{item.symbol.slice(0, 2)}</span><div><strong>{item.name}</strong><div className="muted">{item.market_type}</div></div></div></td><td>{item.provider}</td><td>{item.symbol}</td><td>{item.timeframe}</td><td>{formatRangeDate(item.train_start_date)} - {formatRangeDate(item.train_end_date)}</td><td>{formatRangeDate(item.backtest_start_date)} - {formatRangeDate(item.backtest_end_date)}</td><td><StatusPill status={item.status} /></td><td><RowActionsMenu actions={[{ label: "Delete", onSelect: () => deleteMutation.mutate(item.id), disabled: deleteMutation.isPending, danger: true }]} /></td></tr>)}
          {filtered.length === 0 && !listQuery.isLoading ? <tr><td colSpan={8} className="muted">No datasets found.</td></tr> : null}</tbody></table>
      </TableCard>
    </section>
  );
}
