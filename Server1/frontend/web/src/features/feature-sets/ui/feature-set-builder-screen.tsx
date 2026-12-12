"use client";

import { Eye, Plus, Save, Trash2, Workflow } from "lucide-react";
import { useMemo, useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { useAuthedApi } from "@/shared/lib/use-authed-api";
import { PageHeader } from "@/shared/ui/page-header";
import { type BuiltinFeature } from "../model/types";
import { useFeatureSetBuilderController } from "../hooks/use-feature-set-builder-controller";
import { listIndicatorCatalog } from "../api/feature-sets-api";
import { FeaturePreviewTable } from "./feature-preview-table";
import { FeatureSummaryPanel } from "./feature-summary-panel";
import { FeatureWorkflowBuilder } from "./feature-workflow-builder";

const ADD_FEATURES_PAGE_SIZE = 5;
const SOURCE_LABEL_MAP: Record<string, string> = {
  aggtrade: "OHLCV",
  metrics: "Metrics",
  markprice: "MarkPrice",
};

function featureTags(card: { mode: "create" | "select"; builtinKey: BuiltinFeature; builtinParams?: Record<string, string | number | boolean>; nodes: Array<{ type: string; source?: string; window?: number | string; input?: string }> }) {
  const tags: string[] = [];
  const sourceLabelFromField = (field: string) => {
    const key = String(field || "").toLowerCase();
    if (key.startsWith("metrics_")) return "Metrics";
    if (key === "funding_rate") return "FundingRate";
    if (["mark_price", "index_price", "premium_price"].includes(key)) return "MarkPrice";
    return "OHLCV";
  };
  const readNumeric = (value: number | string | undefined) => {
    if (value === undefined || value === "") return null;
    const parsed = Number(value);
    if (!Number.isFinite(parsed) || parsed <= 0) return null;
    return Math.floor(parsed);
  };
  const lookback =
    card.mode === "select"
      ? Number(card.builtinParams?.period || card.builtinParams?.timeperiod || card.builtinParams?.slowperiod || card.builtinParams?.period3 || 1)
      : card.nodes.reduce((max, node) => {
          const byWindow = readNumeric(node.window);
          if (byWindow) return Math.max(max, byWindow);
          return max;
        }, 1);

  tags.push(`n=${lookback}`);

  if (card.mode === "select") {
    tags.push("OHLCV");
    return tags;
  }
  const sourceNode = card.nodes.find((node) => node.type === "source" && node.source);
  if (sourceNode?.source) tags.push(sourceLabelFromField(sourceNode.source));
  return tags;
}

export function FeatureSetBuilderScreen({ featureSetId }: { featureSetId?: string }) {
  const { authedFetch, isLoaded, isSignedIn } = useAuthedApi();
  const controller = useFeatureSetBuilderController({ authedFetch, isLoaded, isSignedIn, featureSetId });
  const indicatorCatalogQuery = useQuery({
    queryKey: ["indicator-catalog"],
    queryFn: () => listIndicatorCatalog(authedFetch),
    enabled: isLoaded && isSignedIn
  });
  const [search, setSearch] = useState("");
  const [categoryFilter, setCategoryFilter] = useState<string>("all");
  const [sourceFilter, setSourceFilter] = useState<string>("all");
  const [page, setPage] = useState(1);

  const filteredBuiltins = useMemo(() => {
    const searchKey = search.trim().toLowerCase();
    const list = indicatorCatalogQuery.data || [];
    return list.filter((item) => {
      if (categoryFilter !== "all" && item.category !== categoryFilter) return false;
      if (sourceFilter !== "all" && !item.source_groups.map((x) => x.toLowerCase()).includes(sourceFilter.toLowerCase())) return false;
      if (!searchKey) return true;
      const haystack = `${item.label} ${item.formula} ${item.category} ${item.source_groups.join(" ")}`.toLowerCase();
      return haystack.includes(searchKey);
    });
  }, [search, categoryFilter, sourceFilter, indicatorCatalogQuery.data]);

  const totalItems = filteredBuiltins.length;
  const totalPages = Math.max(1, Math.ceil(totalItems / ADD_FEATURES_PAGE_SIZE));
  const safePage = Math.min(page, totalPages);
  const start = (safePage - 1) * ADD_FEATURES_PAGE_SIZE;
  const end = start + ADD_FEATURES_PAGE_SIZE;
  const pageItems = filteredBuiltins.slice(start, end);
  const sampleRows = controller.preview?.preview.row_count || 0;
  const includedSources = controller.groups.length || 0;
  const lookbackCoverage = controller.maxLookback || 0;
  const complexity = useMemo(() => {
    const score = (controller.featureColumns.length * 0.45) + (lookbackCoverage * 0.35) + (includedSources * 8);
    if (score >= 80) return "High";
    if (score >= 35) return "Medium";
    return "Low";
  }, [controller.featureColumns.length, lookbackCoverage, includedSources]);
  const compileReady = Boolean(controller.preview && controller.preview.validation.status === "valid");
  const toDefaultParams = (params: Array<{ name: string; default?: unknown }>) => {
    const out: Record<string, string | number | boolean> = {};
    params.forEach((p) => {
      const v = p.default;
      if (typeof v === "string" || typeof v === "number" || typeof v === "boolean") out[p.name] = v;
      else out[p.name] = "";
    });
    return out;
  };

  return (
    <section className="app-page">
      <PageHeader
        backLink={{ href: "/features", label: "Back to features" }}
        title={featureSetId ? "Edit Feature Set" : "New Feature Set"}
        description="Build reusable feature packages with built-ins and one-output workflow canvases."
      />
      {!isLoaded ? <div className="card muted">Auth loading...</div> : null}
      {isLoaded && !isSignedIn ? <div className="card muted">Sign in required.</div> : null}
      {controller.errorText ? <div className="card muted">{controller.errorText}</div> : null}
      {controller.statusText ? <div className="card muted">{controller.statusText}</div> : null}
      {controller.draftPrompt ? (
        <div className={`draft-banner ${controller.draftPrompt.isStale ? "is-stale" : ""}`}>
          <div>
            <strong>{controller.draftPrompt.message}</strong>
            <span className="muted">{controller.draftPrompt.draft.savedAt || "local draft"}</span>
          </div>
          <div className="row">
            {controller.draftPrompt.canRestore ? (
              <button type="button" className="secondary" onClick={controller.restoreDraft}>Restore Draft</button>
            ) : null}
            <button type="button" className="secondary" onClick={controller.discardDraft}>Discard</button>
          </div>
        </div>
      ) : null}
      <div className="feature-builder-layout">
        <div className="form-stack">
          <article className="card">
            <h3>Feature Set Identity</h3>
            <div className="form-grid">
              <label>Name<input value={controller.name} onChange={(event) => controller.setName(event.target.value)} placeholder="flow_features_v1" /></label>
              <label>Preview Dataset<select value={controller.datasetId} onChange={(event) => controller.setDatasetId(event.target.value)} disabled={controller.readyDatasets.length === 0}>
                {controller.readyDatasets.length === 0 ? <option value="">No ready dataset</option> : null}
                {controller.readyDatasets.map((item) => <option key={item.id} value={item.id}>{item.name} ({item.symbol})</option>)}
              </select></label>
            </div>
            <label style={{ marginTop: 16 }}>Description<textarea value={controller.description} onChange={(event) => controller.setDescription(event.target.value)} placeholder="What this feature set is meant to test" /></label>
          </article>

          <article className="card">
            <div className="section-title-row"><h3>Add Features</h3><button type="button" className="secondary" onClick={controller.addCustom}><Workflow size={16} /> Open Workflow Builder</button></div>
            <div className="row" style={{ gap: 10, marginBottom: 10 }}>
              <input value={search} onChange={(event) => { setSearch(event.target.value); setPage(1); }} placeholder="Search built-in indicators..." />
              <select value={categoryFilter} onChange={(event) => { setCategoryFilter(event.target.value); setPage(1); }}>
                <option value="all">All Categories</option>
                <option value="Momentum">Momentum</option>
                <option value="Trend">Trend</option>
                <option value="Volatility">Volatility</option>
                <option value="Volume">Volume</option>
              </select>
              <select value={sourceFilter} onChange={(event) => { setSourceFilter(event.target.value); setPage(1); }}>
                <option value="all">All Sources</option>
                <option value="aggtrade">OHLCV</option>
                <option value="aggtrade_raw">AggTrade</option>
                <option value="metrics">Metrics</option>
                <option value="markprice">MarkPrice</option>
              </select>
            </div>
            <div className="feature-row-list">
              {pageItems.map((item) => (
                <div key={item.key} className="feature-row" style={{ alignItems: "center" }}>
                  <div>
                    <strong>{item.label}</strong>
                    <span className="muted" style={{ display: "block" }}>{item.formula}</span>
                    <div className="row" style={{ gap: 6, marginTop: 6, flexWrap: "wrap" }}>
                      {item.params.map((param) => (
                        <span key={`${item.key}-${param.name}`} className="muted" style={{ border: "1px solid var(--line)", borderRadius: 999, padding: "2px 8px" }}>{`${param.name}=${String(param.default ?? "-")}`}</span>
                      ))}
                      <span className="muted" style={{ border: "1px solid var(--line)", borderRadius: 999, padding: "2px 8px" }}>
                        {item.source_groups.map((group) => SOURCE_LABEL_MAP[String(group).toLowerCase()] || group).join(", ")}
                      </span>
                      <span className="muted" style={{ border: "1px solid var(--line)", borderRadius: 999, padding: "2px 8px" }}>{item.category}</span>
                    </div>
                  </div>
                  <button
                    type="button"
                    className="secondary"
                    onClick={() => controller.addBuiltin(
                      item.key as BuiltinFeature,
                      toDefaultParams(item.params),
                      item.key
                    )}
                  ><Plus size={15} /> Add</button>
                </div>
              ))}
              {pageItems.length === 0 ? <div className="muted">No built-in indicators found.</div> : null}
            </div>
            <div className="row row--between" style={{ marginTop: 10 }}>
              <span className="muted">{`Showing ${totalItems === 0 ? 0 : start + 1}-${Math.min(end, totalItems)} of ${totalItems} features`}</span>
              <div className="row" style={{ gap: 8 }}>
                <button type="button" className="secondary" onClick={() => setPage((prev) => Math.max(1, prev - 1))} disabled={safePage <= 1}>Prev</button>
                <span className="muted">{`Page ${safePage}/${totalPages}`}</span>
                <button type="button" className="secondary" onClick={() => setPage((prev) => Math.min(totalPages, prev + 1))} disabled={safePage >= totalPages}>Next</button>
              </div>
            </div>
          </article>

          <article className="card">
            <h3>Selected Features</h3>
            <div className="feature-row-list">
              {controller.cards.map((card) => (
                <div key={card.id} className="feature-row" style={{ alignItems: "center" }}>
                  <div>
                    <strong>{card.featureName}</strong>
                    <span className="muted" style={{ display: "block" }}>{card.nodes.length} nodes</span>
                    <div className="row" style={{ gap: 6, marginTop: 6, flexWrap: "wrap" }}>
                      {featureTags(card).map((tag) => (
                        <span key={tag} className="muted" style={{ border: "1px solid var(--line)", borderRadius: 999, padding: "2px 8px" }}>{tag}</span>
                      ))}
                    </div>
                    {controller.cardErrors[card.id] ? <span className="muted">{controller.cardErrors[card.id]}</span> : null}
                    {card.mode === "select" ? (
                      <div className="row" style={{ gap: 8, marginTop: 8, flexWrap: "wrap" }}>
                        {(indicatorCatalogQuery.data || []).find((x) => x.key === card.builtinKey)?.params.map((param) => (
                          <label key={`${card.id}-${param.name}`} className="muted" style={{ display: "flex", alignItems: "center", gap: 6 }}>
                            <span>{param.name}</span>
                            <input
                              style={{ width: 90 }}
                              value={String(card.builtinParams?.[param.name] ?? param.default ?? "")}
                              onChange={(event) => {
                                const nextVal = param.type === "int" || param.type === "float" ? Number(event.target.value) : event.target.value;
                                controller.updateCard(card.id, {
                                  builtinParams: {
                                    ...(card.builtinParams || {}),
                                    [param.name]: nextVal
                                  }
                                });
                              }}
                            />
                          </label>
                        ))}
                      </div>
                    ) : null}
                  </div>
                  {card.mode === "select" ? (
                    <select value={card.builtinKey} onChange={(event) => controller.updateCard(card.id, { builtinKey: event.target.value as BuiltinFeature, featureName: event.target.value })}>
                      {(indicatorCatalogQuery.data || []).map((item) => <option key={item.key} value={item.key}>{item.label}</option>)}
                    </select>
                  ) : <button type="button" className="secondary" onClick={() => controller.setEditingWorkflowId(card.id)}><Workflow size={16} /> Edit</button>}
                  <button type="button" className="icon-button" aria-label="Delete feature" onClick={() => controller.deleteCard(card.id)}><Trash2 size={16} /></button>
                </div>
              ))}
            </div>
            <div className="row row--between" style={{ marginTop: 10 }}>
              <span className="muted">{`${controller.cards.length} features selected`}</span>
              <button type="button" className="secondary" onClick={controller.clearAllCards} disabled={controller.cards.length === 0}>Clear All</button>
            </div>
          </article>

          <article className="card">
            <h3>Compile & Preview</h3>
            <p className="muted">Preview table appears here after a successful compile.</p>
            <div className="row" style={{ marginTop: 16 }}>
              <button
                type="button"
                className="primary"
                disabled={controller.primaryActionDisabled}
                onClick={controller.runPrimaryAction}
              >
                {controller.primaryActionLabel.includes("Save") || controller.primaryActionLabel.includes("Update")
                  ? <Save size={16} />
                  : <Eye size={16} />}
                {controller.primaryActionLabel}
              </button>
            </div>
            {controller.isPreviewStale ? <p className="muted">Preview is stale. Compile again before saving.</p> : null}
          </article>
          <FeaturePreviewTable preview={controller.preview} />
        </div>
        <aside className="form-stack">
          <article className="card">
            <h3>Summary</h3>
            <FeatureSummaryPanel
              featureCount={controller.featureColumns.length}
              maxLookback={controller.maxLookback}
              groups={controller.groups}
              statusText={compileReady ? "Ready to save" : "Not ready yet"}
            />
          </article>
          <article className="card">
            <h3>Estimated Coverage</h3>
            <div className="summary-list">
              <div className="summary-row"><span>Sample Rows</span><strong>{sampleRows || "-"}</strong></div>
              <div className="summary-row"><span>Complexity</span><strong>{complexity}</strong></div>
              <div className="summary-row"><span>Lookback Coverage</span><strong>{lookbackCoverage || "-"}</strong></div>
              <div className="summary-row"><span>Included Sources</span><strong>{includedSources}</strong></div>
            </div>
          </article>
        </aside>
      </div>
      {controller.editingCard ? (
        <FeatureWorkflowBuilder
          card={controller.editingCard}
          onSave={controller.validateAndApplyWorkflow}
          onClose={() => controller.setEditingWorkflowId(null)}
        />
      ) : null}
    </section>
  );
}
