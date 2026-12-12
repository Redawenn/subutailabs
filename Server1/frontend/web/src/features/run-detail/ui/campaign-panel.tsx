import { asRecord, formatFixed, formatInt } from "../lib/run-detail-utils";
import { type CampaignTrialRow, type RunAnalytics } from "@/shared/lib/schemas";
import { useState } from "react";
import { CampaignParetoChart } from "./campaign-pareto-chart";
import { CampaignDiagnostics } from "./campaign-diagnostics";
import {
  type CampaignGateFilter,
  type CampaignSortKey,
  type CampaignStatusFilter
} from "../hooks/use-run-campaign-trials";

type CampaignPanelProps = {
  campaign: NonNullable<RunAnalytics["campaign"]>;
  rows: CampaignTrialRow[];
  selectedTrialId: number | null;
  total: number;
  pageIndex: number;
  totalPages: number;
  canGoPrev: boolean;
  canGoNext: boolean;
  searchQuery: string;
  statusFilter: CampaignStatusFilter;
  gateFilter: CampaignGateFilter;
  sort: CampaignSortKey;
  loading: boolean;
  errorText: string;
  onSearchQueryChange: (value: string) => void;
  onStatusFilterChange: (value: CampaignStatusFilter) => void;
  onGateFilterChange: (value: CampaignGateFilter) => void;
  onSortChange: (value: CampaignSortKey) => void;
  onPrevPage: () => void;
  onNextPage: () => void;
  onSelectTrialId: (value: number | null) => void;
};

function gateLabel(value: unknown): string {
  if (value === true) return "passed";
  if (value === false) return "failed";
  return "-";
}

export function CampaignPanel(props: CampaignPanelProps) {
  const [trialsOpen, setTrialsOpen] = useState(false);
  const activeTrial = asRecord(props.campaign.active_trial);
  const controlsDisabled = !trialsOpen;

  return (
    <article className="card campaign-panel-card">
      <div className="section-title-row">
        <h3>Campaign</h3>
        <span className="soft-pill">Optuna NSGA-II</span>
      </div>

      {activeTrial.message ? <p className="muted">Active trial: {String(activeTrial.message)}</p> : null}

      <div style={{ marginTop: 12 }}>
        <h4 style={{ marginBottom: 8 }}>Pareto Front</h4>
        <CampaignParetoChart
          pareto={props.campaign.pareto}
          selectedTrialId={props.selectedTrialId}
          onSelectTrialId={props.onSelectTrialId}
        />
      </div>

      <div style={{ marginTop: 12 }}>
        <CampaignDiagnostics aggregateMetrics={asRecord(props.campaign.aggregate_metrics)} />
      </div>

      <div className={`campaign-controls-row${controlsDisabled ? " is-disabled" : ""}`}>
        <input
          type="text"
          value={props.searchQuery}
          placeholder="Search trial, model, status"
          disabled={controlsDisabled}
          onChange={(event) => props.onSearchQueryChange(event.target.value)}
        />
        <div className="campaign-controls-buttons">
          <button type="button" className="button secondary" onClick={() => setTrialsOpen((value) => !value)}>
            {trialsOpen ? "Hide trials" : "Show trials"}
          </button>
        </div>
      </div>

      <div className={`campaign-filter-grid${controlsDisabled ? " is-disabled" : ""}`}>
        <label>Status
          <select
            value={props.statusFilter}
            disabled={controlsDisabled}
            onChange={(event) => props.onStatusFilterChange(event.target.value as CampaignStatusFilter)}
          >
            <option value="all">all</option>
            <option value="success">success</option>
            <option value="failed">failed</option>
          </select>
        </label>
        <label>Gate
          <select
            value={props.gateFilter}
            disabled={controlsDisabled}
            onChange={(event) => props.onGateFilterChange(event.target.value as CampaignGateFilter)}
          >
            <option value="all">all</option>
            <option value="passed">passed</option>
            <option value="failed">failed</option>
          </select>
        </label>
        <label>Sort
          <select
            value={props.sort}
            disabled={controlsDisabled}
            onChange={(event) => props.onSortChange(event.target.value as CampaignSortKey)}
          >
            <option value="run_index_desc">run_index_desc</option>
            <option value="run_index_asc">run_index_asc</option>
            <option value="rank_score_desc">rank_score_desc</option>
            <option value="rank_score_asc">rank_score_asc</option>
            <option value="mean_net_desc">mean_net_desc</option>
            <option value="mean_net_asc">mean_net_asc</option>
            <option value="trade_count_desc">trade_count_desc</option>
            <option value="trade_count_asc">trade_count_asc</option>
          </select>
        </label>
      </div>

      {props.loading ? <p className="muted" style={{ marginTop: 12 }}>Campaign trials loading...</p> : null}
      {props.errorText ? <p className="muted" style={{ marginTop: 12 }}>{props.errorText}</p> : null}
      {trialsOpen && !props.loading && !props.errorText ? (
        <div className="table-wrap" style={{ marginTop: 12 }}>
          <div className="section-title-row" style={{ marginBottom: 10 }}>
            <span className="muted">Trials: {props.total}</span>
            <span className="muted">Page {props.pageIndex + 1}/{props.totalPages}</span>
          </div>
          <table>
            <thead>
              <tr>
                <th>run_index</th>
                <th>trial</th>
                <th>status</th>
                <th>gate</th>
                <th>rank</th>
                <th>score</th>
                <th>mean_net_bps</th>
                <th>worst_fold_bps</th>
                <th>trade_count</th>
                <th>model_id</th>
              </tr>
            </thead>
            <tbody>
              {props.rows.map((row) => (
                <tr
                  key={`${row.run_index}-${row.trial_id ?? "na"}`}
                  onClick={() => {
                    if (row.trial_id === null || row.trial_id === undefined) return;
                    props.onSelectTrialId(row.trial_id);
                  }}
                  style={{
                    cursor: row.trial_id === null || row.trial_id === undefined ? "default" : "pointer",
                    backgroundColor: row.trial_id === props.selectedTrialId ? "rgba(59, 130, 246, 0.08)" : "transparent"
                  }}
                >
                  <td>{formatInt(row.run_index)}</td>
                  <td>{formatInt(row.trial_id)}</td>
                  <td>{row.status}</td>
                  <td>{gateLabel(row.gate_passed)}</td>
                  <td>{formatInt(row.rank)}</td>
                  <td>{formatFixed(row.rank_score, 5)}</td>
                  <td>{formatFixed(row.baseline_mean_net_bps_all, 4)}</td>
                  <td>{formatFixed(row.baseline_worst_fold_mean_net_bps_all, 4)}</td>
                  <td>{formatInt(row.baseline_trade_count)}</td>
                  <td>{String(row.model_id || "-")}</td>
                </tr>
              ))}
              {props.rows.length === 0 ? (
                <tr>
                  <td colSpan={10} className="muted">No trials for current filter.</td>
                </tr>
              ) : null}
            </tbody>
          </table>
          <div className="form-actions" style={{ marginTop: 10 }}>
            <button type="button" onClick={props.onPrevPage} disabled={!props.canGoPrev}>Prev</button>
            <button type="button" onClick={props.onNextPage} disabled={!props.canGoNext}>Next</button>
          </div>
        </div>
      ) : null}
    </article>
  );
}
