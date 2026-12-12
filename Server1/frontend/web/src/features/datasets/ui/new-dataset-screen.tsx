"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { Database, LineChart, Save } from "lucide-react";
import { useMemo, useState, type FormEvent } from "react";
import { useRouter } from "next/navigation";
import { useAuthedApi } from "@/shared/lib/use-authed-api";
import { TIMEFRAMES, TIMEFRAME_TO_MINUTES, type Timeframe } from "@/shared/lib/timeframe";
import { PageHeader } from "@/shared/ui/page-header";
import { createDataset } from "../api/datasets-api";
import { dateInputToDDMMYYYY, formatRows } from "../lib/dataset-format";

type DatasetForm = {
  name: string;
  market_type: string;
  provider: string;
  symbol: string;
  timeframe: Timeframe;
  train_start: string;
  train_end: string;
  backtest_start: string;
  backtest_end: string;
};

const DEFAULT_FORM: DatasetForm = {
  name: "BTCUSDT research window",
  market_type: "Crypto Futures",
  provider: "Binance",
  symbol: "BTCUSDT",
  timeframe: "5m",
  train_start: "2024-01-01",
  train_end: "2024-12-31",
  backtest_start: "2025-01-01",
  backtest_end: "2025-03-31"
};

const SOURCE_CARDS = [
  ["OHLCV", "Open, High, Low, Close, Volume"],
  ["Metrics", "Exchange-level context metrics"],
  ["AggTrade", "Aggregated trade flow and pressure"],
  ["Funding / Mark Price", "Funding context and mark price stream"]
] as const;

function estimateRows(start: string, end: string, timeframe: Timeframe): number {
  const startDate = new Date(`${start}T00:00:00Z`);
  const endDate = new Date(`${end}T00:00:00Z`);
  if (Number.isNaN(startDate.valueOf()) || Number.isNaN(endDate.valueOf()) || endDate < startDate) {
    return 0;
  }
  const rowsPerDay = Math.floor(1440 / TIMEFRAME_TO_MINUTES[timeframe]);
  return (Math.floor((endDate.valueOf() - startDate.valueOf()) / 86_400_000) + 1) * rowsPerDay;
}

export function NewDatasetScreen() {
  const { authedFetch, isLoaded, isSignedIn } = useAuthedApi();
  const queryClient = useQueryClient();
  const router = useRouter();
  const [form, setForm] = useState<DatasetForm>(DEFAULT_FORM);
  const [message, setMessage] = useState("");

  const trainRows = useMemo(
    () => estimateRows(form.train_start, form.train_end, form.timeframe),
    [form.train_start, form.train_end, form.timeframe]
  );
  const backtestRows = useMemo(
    () => estimateRows(form.backtest_start, form.backtest_end, form.timeframe),
    [form.backtest_start, form.backtest_end, form.timeframe]
  );
  const estRows = trainRows + backtestRows;

  const mutation = useMutation({
    mutationFn: () =>
      createDataset(authedFetch, {
        name: form.name.trim(),
        provider: form.provider.trim(),
        market_type: form.market_type.trim(),
        symbol: form.symbol.trim().toUpperCase(),
        timeframe: form.timeframe,
        train_start_date: dateInputToDDMMYYYY(form.train_start),
        train_end_date: dateInputToDDMMYYYY(form.train_end),
        backtest_start_date: dateInputToDDMMYYYY(form.backtest_start),
        backtest_end_date: dateInputToDDMMYYYY(form.backtest_end)
      }),
    onSuccess: async () => {
      await queryClient.invalidateQueries({ queryKey: ["saved-datasets"] });
      router.push("/datasets");
    },
    onError: (error) => setMessage(String(error))
  });

  const setField = (key: Exclude<keyof DatasetForm, "timeframe">, value: string) =>
    setForm((prev) => ({ ...prev, [key]: value }));

  const onSubmit = async (event: FormEvent) => {
    event.preventDefault();
    setMessage("");
    try {
      await mutation.mutateAsync();
    } catch {
      // onError owns the user-visible message.
    }
  };

  return (
    <section className="app-page">
      <PageHeader
        backLink={{ href: "/datasets", label: "Back to datasets" }}
        title="New Dataset"
        description="Define one reusable market-data window for the selected timeframe. Creation is metadata-only; the dataset starts ready."
      />

      {!isLoaded ? <div className="card muted">Auth loading...</div> : null}
      {isLoaded && !isSignedIn ? <div className="card muted">Sign in required.</div> : null}
      {message ? <div className="card muted">{message}</div> : null}

      <form className="form-layout" onSubmit={onSubmit}>
        <div className="form-stack">
          <article className="card">
            <h3><Database size={18} /> Dataset Identity</h3>
            <div className="form-grid">
              <label>Dataset Name<input value={form.name} onChange={(event) => setField("name", event.target.value)} /></label>
              <label>Market Type<select value={form.market_type} onChange={(event) => setField("market_type", event.target.value)}><option value="Crypto Futures">Crypto Futures</option></select></label>
              <label>Data Provider<select value={form.provider} onChange={(event) => setField("provider", event.target.value)}><option value="Binance">Binance</option></select></label>
              <label>Symbol / Pair<select value={form.symbol} onChange={(event) => setField("symbol", event.target.value)}><option value="BTCUSDT">BTCUSDT</option></select></label>
              <label>Timeframe<select value={form.timeframe} onChange={(event) => setForm((prev) => ({ ...prev, timeframe: event.target.value as Timeframe }))}>{TIMEFRAMES.map((tf) => <option key={tf} value={tf}>{tf}</option>)}</select></label>
              <label>Train Data Range
                <div className="row">
                  <input type="date" value={form.train_start} onChange={(event) => setField("train_start", event.target.value)} />
                  <input type="date" value={form.train_end} onChange={(event) => setField("train_end", event.target.value)} />
                </div>
              </label>
              <label>Backtest Data Range
                <div className="row">
                  <input type="date" value={form.backtest_start} onChange={(event) => setField("backtest_start", event.target.value)} />
                  <input type="date" value={form.backtest_end} onChange={(event) => setField("backtest_end", event.target.value)} />
                </div>
              </label>
            </div>
          </article>

          <article className="card">
            <h3>Included Data Sources</h3>
            <div className="source-grid">
              {SOURCE_CARDS.map(([name, text]) => <div className="source-card" key={name}><strong>{name}</strong><p className="muted">{text}</p></div>)}
            </div>
          </article>
        </div>

        <aside className="form-stack">
          <article className="card">
            <h3><LineChart size={18} /> Dataset Summary</h3>
            <div className="summary-list">
              <div className="summary-row"><span>Provider</span><strong>{form.provider}</strong></div>
              <div className="summary-row"><span>Symbol</span><strong>{form.symbol}</strong></div>
              <div className="summary-row"><span>Timeframe</span><strong>{form.timeframe}</strong></div>
              <div className="summary-row"><span>Train Range</span><strong>{form.train_start || "-"} - {form.train_end || "-"}</strong></div>
              <div className="summary-row"><span>Backtest Range</span><strong>{form.backtest_start || "-"} - {form.backtest_end || "-"}</strong></div>
              <div className="summary-row"><span>Sources</span><strong>4</strong></div>
            </div>
          </article>
          <article className="card">
            <h3>Quick Preview</h3>
            <div className="summary-list">
              <div className="summary-row"><span>Est. Rows</span><strong>{formatRows(estRows)}</strong></div>
              <div className="summary-row"><span>Train Rows</span><strong>{formatRows(trainRows)}</strong></div>
              <div className="summary-row"><span>Backtest Rows</span><strong>{formatRows(backtestRows)}</strong></div>
            </div>
          </article>
          <article className="card">
            <h3>Launch Contract</h3>
            <p className="muted">Saved datasets expose ohlcv, aggtrade, metrics, and markprice source groups to feature sets.</p>
            <div className="form-actions"><button className="primary" disabled={mutation.isPending || !isSignedIn} type="submit"><Save size={16} /> Create Dataset</button></div>
          </article>
        </aside>
      </form>
    </section>
  );
}
