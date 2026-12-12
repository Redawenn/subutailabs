<div align="center">

# Subutai

**An open-source research and backtesting platform for algorithmic crypto futures strategies.**

Build features visually, train LightGBM models with walk-forward validation, write rule-based strategies,
backtest them with a paper broker, and forward-test on live market data, all from one web app.

**[Website](https://subutailabs.com)** · **[Getting started](#getting-started)** · **[Contributing](CONTRIBUTING.md)** · **[Contact](mailto:contact@subutailabs.com)**

[![License](https://img.shields.io/badge/license-Apache%202.0-blue.svg)](LICENSE)
![Python](https://img.shields.io/badge/python-3.11-3776AB?logo=python&logoColor=white)
![Next.js](https://img.shields.io/badge/Next.js-16-000000?logo=nextdotjs&logoColor=white)
![FastAPI](https://img.shields.io/badge/FastAPI-backend-009688?logo=fastapi&logoColor=white)
![Status](https://img.shields.io/badge/status-pre--alpha%20%C2%B7%20unfinished-red)

</div>

> [!WARNING]
> **Subutai is unfinished and in a very early stage of development (pre-alpha).** Most building blocks exist, but
> the system does not yet work reliably end to end: expect broken flows, missing pieces and incorrect results.
> Interfaces, configuration and data formats will change without notice. It is not ready for use; it is shared for
> reference and collaboration. See [Project status](#project-status).

> [!CAUTION]
> Subutai is a research tool. It does **not** place real orders and nothing it produces is financial advice.
> Backtest and paper-trading results do not guarantee future performance.

---

## Table of contents

- [What is Subutai?](#what-is-subutai)
- [Features](#features)
- [Architecture](#architecture)
- [Tech stack](#tech-stack)
- [Repository layout](#repository-layout)
- [Getting started](#getting-started)
- [Market data and artifacts](#market-data-and-artifacts)
- [Configuration reference](#configuration-reference)
- [Running tests](#running-tests)
- [Project status](#project-status)
- [Contributing](#contributing)
- [Security](#security)
- [Contact](#contact)
- [License](#license)

---

## What is Subutai?

Subutai is a self-hostable platform for researching systematic trading strategies on **Binance USD-M
perpetual futures**. You describe *what* to test (a time window, a feature set, a labeling rule, a model or a
rule-based strategy) and Subutai is designed to take care of the rest:

1. **Compiles** your definitions into an immutable, hashed run configuration.
2. **Dispatches** the run to a worker that executes it in an isolated Docker container.
3. **Builds** feature and label datasets from normalized market data.
4. **Trains** a LightGBM model with walk-forward, out-of-fold validation (or evaluates a rule-based strategy).
5. **Backtests** the resulting signals with a paper broker that replays 1-minute market data.
6. **Reports** metrics, equity curves, trades, signals, model diagnostics and downloadable artifacts in the UI.

Trained runs can also be attached to **live paper-trading sessions** that consume Binance's public market data
streams in real time, without sending orders anywhere.

## Features

**Research building blocks**

- **Datasets**: reusable research windows with a symbol, a timeframe (`5m`, `15m`, `30m`, `1h`, `4h`), training
  and backtest periods, and source groups: price/trade flow (aggTrades), exchange metrics (open interest,
  long/short ratios) and mark price / funding.
- **Feature sets**: a visual, node-based feature workflow builder (React Flow) with TA-Lib indicators and
  transform/window operations. The backend compiles and validates every feature plan, and you can preview the
  computed values on real data before saving.
- **Label sets**: future return, direction, and long/short take-profit / stop-loss outcome labels.
- **Models**: LightGBM regression and classification (binary, three-class, multi-class) with configurable
  hyperparameters or presets.
- **Strategies**: rule-based entry/exit logic (comparisons, `crosses_above` / `crosses_below`, long-only,
  short-only or long/short) built on top of your feature columns, with no ML required.

**Runs and analysis**

- **Three launch modes**: *Basic* (guided presets), *Advanced* (dataset + features + labels + model) and
  *Rule-Based* (saved strategy), each with a read-only launch preview before anything is queued.
- **Optimizer campaigns**: optional multi-objective hyperparameter search with Optuna, including Pareto front
  and per-trial diagnostics.
- **Paper-broker backtests**: fees, TP/SL handling, wallet sizing and leverage. Results include equity curve,
  drawdown, return distribution, trades, signals and timeline views.
- **Model insights**: out-of-fold metrics, fold breakdowns, feature importance and SHAP-based attributions.
- **Live paper trading**: forward-test a trained run on live Binance futures streams with real-time charts.
- **Artifacts**: every run writes its datasets, models and summaries to disk; you can preview or download them
  from the run page.

**Platform**

- Authentication with [Clerk](https://clerk.com), with per-user resource isolation enforced by the backend.
- Real-time run progress over Server-Sent Events.
- Plans and usage limits (Free / Starter / Pro / Enterprise), an admin panel, notifications and global search.

## Architecture

Subutai is split into a **control plane** (`Server1`) and a **compute plane** (`Server2`). PostgreSQL is the
single source of truth for all run and resource state; NATS JetStream is used only for job dispatch and event
streaming between the planes.

```mermaid
flowchart LR
    subgraph S1["Server1 - control plane"]
        FE["Next.js frontend<br/>(Clerk auth)"]
        BE["FastAPI backend<br/>+ orchestrator loops"]
    end
    subgraph S2["Server2 - compute plane"]
        WK["Worker"]
        EN["Engine container<br/>(Docker, one per run)"]
    end
    PG[("PostgreSQL")]
    NATS{{"NATS JetStream"}}
    FS[("artifacts/<br/>market data + run outputs")]
    BN["Binance public data<br/>and live streams"]

    FE -- "HTTP / SSE" --> BE
    BE <--> PG
    BE -- "runs.dispatch.v1" --> NATS
    NATS -- "dispatch" --> WK
    WK -- "runs.events.v1" --> NATS
    NATS -- "events" --> BE
    WK <--> PG
    WK -- "docker run" --> EN
    EN <--> FS
    BE -. "reads artifacts" .-> FS
    BN -. "download tool" .-> FS
    BN -. "live feed" .-> WK
```

| Component | Responsibilities | Does **not** |
|---|---|---|
| **Frontend** (`Server1/frontend/web`) | UI, Clerk sign-in, all calls go to the backend API | Talk to NATS, Postgres, Docker or the engine |
| **Backend** (`Server1/backend`) | REST API, Clerk JWT verification, entitlements, feature/label/strategy compile, run lifecycle, dispatch outbox, event ingestion, SSE, artifact preview/download | Run containers or call the engine |
| **Worker** (`Server2/worker`) | Consume dispatches, claim runs, verify config hashes, start engine containers, publish events, host live paper-trading sessions | Expose an HTTP API |
| **Engine** (`Server2/engine`) | Feature/label datasets, training, optimizer, inference, decisions, paper broker, artifacts (inside Docker) | Access NATS, the API or Postgres |
| **Shared contracts** (`services/shared_contracts`) | Cross-plane Pydantic models, feature/label/strategy compilers and hashing | Perform any I/O |

### Run lifecycle

```mermaid
sequenceDiagram
    participant U as Browser
    participant B as Backend
    participant DB as PostgreSQL
    participant N as NATS
    participant W as Worker
    participant E as Engine (Docker)
    U->>B: POST /api/v1/runs
    B->>DB: run + compressed config snapshot + outbox row (one transaction)
    B->>N: dispatch pointer on runs.dispatch.v1
    N->>W: dispatch
    W->>DB: claim run (queued to running), load config, verify hash
    W->>E: docker run, config passed via stdin
    E-->>W: stage markers and result summary
    W->>N: run events on runs.events.v1.{user}.{run}
    N->>B: events
    B->>DB: persist events, status and artifact references
    B-->>U: live progress (SSE), results and artifacts
```

Run states: `created` → `queued` → `running` → `uploading_results` → `completed` (or `failed` / `canceled`).

## Tech stack

| Layer | Technologies |
|---|---|
| Frontend | Next.js 16, React 18, TypeScript, TanStack Query, React Flow, ECharts, Zod, Clerk |
| Backend | Python 3.11, FastAPI, Uvicorn, asyncpg, Pydantic v2, PyJWT |
| Messaging | NATS JetStream (`nats-py`) |
| Compute | Docker, pandas, NumPy, PyArrow, LightGBM, scikit-learn, Optuna, SciPy, TA-Lib |
| Storage | PostgreSQL, Parquet/JSON files on local disk |
| Market data | Binance public data ([data.binance.vision](https://data.binance.vision)) and public futures streams |

## Repository layout

```text
.
├── Server1/
│   ├── backend/                 FastAPI API + orchestrator (outbox publisher, event consumer, SSE)
│   │   ├── app/                 routes, services, auth, NATS bus, repositories
│   │   ├── db/schema.sql        complete database schema (idempotent) and plan seeds
│   │   ├── scripts/             apply_schema.py, reset_schema.py
│   │   └── tests/
│   └── frontend/web/            Next.js app: src/app (routes), features, entities, shared
├── Server2/
│   ├── worker/                  NATS consumer, Docker runner, live session manager, Dockerfile.engine
│   └── engine/                  feature/label pipeline, training, optimizer, inference, paper broker
├── services/shared_contracts/   shared Pydantic models + feature/label/strategy compilers
├── tools/source_precompute/     Binance market data download + normalization pipeline
├── tools/source_precompute_orchestrator.py   single entry point for market data generation
├── toggle_current_user_admin.py grant/revoke admin rights for a signed-up user
├── START_V1_STACK.bat           Windows: start NATS, backend, worker and frontend
├── START_V1_STACK_NON_WORKER.bat Windows: start everything except the worker
├── BUILD_ENGINE_IMAGE.bat       Windows: build the engine Docker image
└── requirements.txt             full local Python environment
```

## Getting started

These steps run the whole stack on one machine. Commands are shown for Linux/macOS shells; Windows
(PowerShell) differences are noted where they matter.

### Prerequisites

| Requirement | Notes |
|---|---|
| **Python 3.11** | Backend, worker and tools. The engine image also uses Python 3.11. |
| **Node.js 20.9+** | Required by Next.js 16 (Node 22 LTS recommended). |
| **Docker** | The worker starts one engine container per run (Docker Desktop on Windows/macOS). |
| **PostgreSQL 14+** | A local install or a container. |
| **NATS server 2.10+** | Must run with JetStream enabled (`-js`). |
| **Clerk account** | A free development instance is enough. |
| **Disk space** | About 20 MB per day of downloaded raw market data (temporary) and ~0.4 MB per day of normalized data. |

### 1. Clone the repository

```bash
git clone https://github.com/Redawenn/subutailabs.git
cd subutailabs
```

### 2. Create the Python environment

```bash
python3.11 -m venv .venv
source .venv/bin/activate          # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

`requirements.txt` installs everything needed on the host (backend, worker, market data tools).
The engine container installs only `Server2/worker/requirements.txt`.

### 3. Start PostgreSQL and NATS

Using Docker is the quickest way:

```bash
docker run -d --name subutai-postgres \
  -e POSTGRES_USER=subutai -e POSTGRES_PASSWORD=subutai -e POSTGRES_DB=subutai \
  -p 5432:5432 postgres:16
```

For NATS, download `nats-server` from the [NATS releases page](https://github.com/nats-io/nats-server/releases)
and put it on your `PATH`. On Windows you can also place `nats-server.exe` in `Server1/nats/`, where the start
scripts will find it. The start scripts launch NATS for you; to start it manually:

```bash
nats-server -js -sd ./Server1/nats/data
```

### 4. Create a Clerk application

1. Create an application at [dashboard.clerk.com](https://dashboard.clerk.com) and enable the sign-in methods
   you want.
2. From **Configure → API keys**, copy the **Publishable key**, the **Secret key** and the **Frontend API URL**.

### 5. Configure environment files

Each service reads its own `.env` file. Copy the examples and fill them in:

```bash
cp Server1/backend/.env.example     Server1/backend/.env
cp Server1/frontend/web/.env.example Server1/frontend/web/.env
cp Server2/worker/.env.example      Server2/worker/.env
```

On Windows use `copy` with backslashes instead of `cp`.

| File | Values you must set |
|---|---|
| `Server1/backend/.env` | `CLERK_JWT_ISSUER` (Clerk Frontend API URL), `STREAM_TOKEN_SECRET` (any random string of 16+ characters). `DATABASE_URL` and `NATS_URL` already match step 3. |
| `Server1/frontend/web/.env` | `NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY`, `CLERK_SECRET_KEY` |
| `Server2/worker/.env` | Nothing for a default local setup. Uncomment `WORKER_LIVE_ENABLED=1` to use live paper trading. |

Generate a stream secret with:

```bash
python -c "import secrets; print(secrets.token_urlsafe(48))"
```

### 6. Create the database schema

```bash
python Server1/backend/scripts/apply_schema.py
```

The script reads `DATABASE_URL` from `Server1/backend/.env`. It is idempotent: it creates missing tables and
updates the plan definitions every time it runs. `reset_schema.py` drops all tables (`--dry-run` shows what it
would drop).

### 7. Build the engine Docker image

```bash
docker build -f Server2/worker/Dockerfile.engine -t subutai-engine:latest .
```

On Windows you can run `BUILD_ENGINE_IMAGE.bat`. The image contains only Python dependencies; the source code
and market data are mounted from the repository at runtime, so you only rebuild when
`Server2/worker/requirements.txt` changes.

### 8. Download market data

Runs read local, normalized market data, which is **not** included in the repository. Download the window you
want to research with a single command:

```bash
python tools/source_precompute_orchestrator.py --start-date 2026-06-01 --end-date 2026-11-30
```

Basic mode suggests the **last 180 days up to yesterday**, so download that range to try it right away (change
the dates above accordingly). See [Market data and artifacts](#market-data-and-artifacts) for all options.

### 9. Install frontend dependencies

```bash
cd Server1/frontend/web
npm install
cd ../../..
```

### 10. Start the stack

**Windows:** double-click `START_V1_STACK.bat` (or run it from a terminal). It opens one window each for NATS,
the backend, the worker and the frontend, and works from any folder you cloned into.

**Linux/macOS:** start each service in its own terminal from the repository root:

```bash
# 1. NATS (skip if it is already running)
nats-server -js -sd ./Server1/nats/data

# 2. Backend API on http://localhost:8000
cd Server1 && PYTHONPATH="..:." uvicorn backend.app.main:app --reload --port 8000

# 3. Worker (Docker must be running)
cd Server2 && PYTHONPATH="..:." python -m worker.app.main

# 4. Frontend on http://localhost:3000
cd Server1/frontend/web && npm run dev
```

The backend and worker import the shared `services` package from the repository root, so `PYTHONPATH` must
include both the repository root and the service folder. In PowerShell, use `$env:PYTHONPATH = "..;."`
before the command.

Open **http://localhost:3000**, sign up and start exploring. The interactive API documentation is available at
**http://localhost:8000/docs**.

### 11. Make yourself an admin (recommended)

New accounts start on the **Free** plan, which limits window lengths (120 training days, 60 backtest days),
source groups and the number of runs. For local research, promote yourself and assign a larger plan:

1. Sign in to the app once so that your user record exists.
2. Run `python toggle_current_user_admin.py`, pick your account from the list and choose option `1`
   (make admin).
3. Set `ADMIN_PANEL_SLUG` in `Server1/frontend/web/.env` (for example `ADMIN_PANEL_SLUG=admin-7f3k2q`) and
   restart the frontend.
4. Open `http://localhost:3000/<your-slug>` and assign the **Enterprise** plan to your account.

Plan limits are defined in `Server1/backend/db/schema.sql` and can be edited before applying the schema.

## Market data and artifacts

Everything under `artifacts/` is generated locally and is ignored by git. Nothing in it needs to be committed:
run outputs are created automatically, and market data is regenerated with one command.

### Market data (`artifacts/datasets`)

`tools/source_precompute_orchestrator.py` downloads daily files from the
[Binance public data portal](https://data.binance.vision), normalizes them and writes one Parquet file per day:

| Source | Folders | Contents | Used for |
|---|---|---|---|
| aggTrades | `aggtrade/{5m,15m,30m,1h,4h}` | OHLCV and trade-flow features built from aggregated trades | Price features, labels |
| Metrics | `metrics/{5m,15m,30m,1h,4h}` | Open interest and long/short ratios | Metrics features |
| Mark price | `markprice/{5m,15m,30m,1h,4h}` | Mark, index and premium price plus funding rate | Mark price / funding features |
| Klines | `klines/1m` | 1-minute OHLCV | Paper-broker replay |

```text
artifacts/datasets/market_data/
├── raw/csv/crypto/binance/<SYMBOL>/...          downloaded ZIP files (safe to delete afterwards)
└── normalized/parquet/crypto/binance/<SYMBOL>/
    ├── aggtrade/<tf>/<SYMBOL>-aggtrade-<tf>-YYYY-MM-DD.parquet
    ├── metrics/<tf>/<SYMBOL>-metrics-<tf>-YYYY-MM-DD.parquet
    ├── markprice/<tf>/<SYMBOL>-markprice-<tf>-YYYY-MM-DD.parquet
    └── klines/1m/<SYMBOL>-klines-1m-YYYY-MM-DD.parquet
```

**Options**

| Option | Default | Description |
|---|---|---|
| `--start-date`, `--end-date` | *(required)* | Inclusive date range, `YYYY-MM-DD` or `DD.MM.YYYY` |
| `--symbol` | `BTCUSDT` | Binance USD-M futures symbol |
| `--timeframes` | `5m,15m,30m,1h,4h` | Feature timeframes to build |
| `--pipeline` | `all` | `all`, `markprice`, `buckets` (aggTrades + metrics) or `klines` |
| `--source` | `all` | For `buckets`: `all`, `aggtrade` or `metrics` |
| `--klines-timeframe` | `1m` | Kline interval used by the paper broker |
| `--use-existing-csv` | off | Skip downloading and reuse files already in `raw/` |
| `--concurrency` | `8` | Parallel downloads |
| `--timeout-sec` | `300` | HTTP timeout per download |
| `--workers` | `min(4, CPUs-1)` | Parallel aggTrade day processing (lower it if RAM is limited) |

**Things to know**

- **Cover your dataset windows.** A run reads exactly the days between its training start and backtest end.
  If any day is missing, the run stops with an error that lists the missing dates. Download a range that covers
  every dataset you create.
- **Re-running is safe.** Files that were already downloaded are skipped and existing outputs are overwritten
  atomically. To extend your history, run the command again with a new range.
- **Raw files are temporary.** The engine reads only `normalized/`. After a successful run of the tool you can
  delete `artifacts/datasets/market_data/raw/` to free space; aggTrade archives are the largest part
  (about 20 MB per day on average for BTCUSDT, so one year is roughly 7 GB).
- **Binance publishes daily files with a delay** of about a day. Choose an end date whose files already exist.
- **Live paper trading** warms up its indicators from local history, so keep the data up to date (until
  yesterday) when you use live sessions.
- **Other symbols:** pass `--symbol ETHUSDT` (or any USD-M futures symbol) and create datasets for that symbol.

### Run outputs (`artifacts/users`)

The engine creates this tree automatically for every run; no setup is needed:

```text
artifacts/users/<user_id>/runs/<run_id>/
├── runtime/debug.log        raw engine output (admin-only in the UI)
├── used_data/               training/backtest feature datasets, labels, run summaries
├── models/                  LightGBM models, training report, feature importance, OOF predictions
├── optimizer/               campaign trials, Pareto front, summary (optimizer runs only)
├── paperbroker/             fills, positions, closed trades, wallet timeline
├── results/                 *_summary.json, equity_curve.json
└── live/<session_id>/       outputs of live paper-trading sessions started from this run
```

The backend stores only references to these files in PostgreSQL and serves previews and downloads through its
API; the browser never reads the filesystem directly. A background job deletes run artifacts when the plan's
retention period ends (7 days on Free, 30 on Starter, 120 on Pro, 365 on Enterprise).

## Configuration reference

All settings are environment variables loaded from each service's `.env` file. The `.env.example` files list
every supported variable with its default value:

- [`Server1/backend/.env.example`](Server1/backend/.env.example): database, NATS, Clerk, stream tokens, CORS,
  artifacts, optional Stripe webhooks, NATS stream tuning
- [`Server1/frontend/web/.env.example`](Server1/frontend/web/.env.example): API URL, Clerk keys, admin panel
  slug, extra dev origins
- [`Server2/worker/.env.example`](Server2/worker/.env.example): database, NATS, live trading switch, Docker
  image and resource limits, recovery behavior

<details>
<summary><b>Most important variables</b></summary>

| Variable | Service | Purpose |
|---|---|---|
| `DATABASE_URL` | backend, worker | PostgreSQL connection string |
| `NATS_URL` | backend, worker | NATS server URL (JetStream enabled) |
| `CLERK_JWT_ISSUER` | backend | Clerk Frontend API URL used to verify session tokens |
| `CLERK_AUTHORIZED_PARTIES` | backend | Frontend origins accepted in the token `azp` claim |
| `STREAM_TOKEN_SECRET` | backend | Signs short-lived SSE stream tokens (16+ characters) |
| `CORS_ALLOW_ORIGINS` | backend | Browser origins allowed to call the API |
| `ARTIFACTS_ROOT_DIR` | backend | Artifact root (default: `<repo>/artifacts`) |
| `NEXT_PUBLIC_API_BASE_URL` | frontend | Backend base URL |
| `NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY`, `CLERK_SECRET_KEY` | frontend | Clerk keys |
| `ADMIN_PANEL_SLUG` | frontend | URL path of the admin panel |
| `WORKER_LIVE_ENABLED` | worker | Enables live paper trading on this worker |
| `WORKER_DOCKER_IMAGE` | worker | Engine image name (default `subutai-engine:latest`) |
| `WORKER_DOCKER_HOST_WORKSPACE_DIR` | worker | Directory mounted into engine containers (default: repository root) |
| `WORKER_DOCKER_CPUS`, `WORKER_DOCKER_MEMORY_MB` | worker | Optional per-container resource limits |

</details>

## Running tests

The Python test suites use the standard library `unittest` runner. Run them from the repository root with the
virtual environment activated:

```bash
# Backend
(cd Server1/backend && PYTHONPATH=../.. python -m unittest discover -s tests)

# Engine
python -m unittest discover -s Server2/engine/tests

# Worker
PYTHONPATH=. python -m unittest discover -s Server2/worker/tests

# Market data tools
python -m unittest discover -s tools/source_precompute/tests

# Frontend: line limits, layered architecture rules and ESLint
(cd Server1/frontend/web && npm run lint)
```

In PowerShell, set the path first, for example `$env:PYTHONPATH = "../.."`.

## Project status

**Subutai is not finished.** It is in a very early stage of development (pre-alpha) and does not yet work
reliably end to end.

**What exists today**

- Implementations of the main building blocks: datasets, the visual feature builder, label sets, LightGBM
  training, rule-based strategies, the paper-broker backtest, optimizer campaigns, analytics views and live
  paper-trading sessions.
- Basic, Advanced and Rule-Based launch modes in the UI.
- Authentication, per-user isolation, plans with usage limits and an admin panel.
- Unit tests for the backend, engine, worker and market data tools.

These parts have been built and exercised individually, but they have not been stabilized as a whole.

**What is not finished yet**

- **End-to-end reliability**: the complete research loop (dataset → features → labels → model or strategy →
  backtest → analytics) does not run reliably yet, and its results have not been validated. Runs may fail or
  produce incorrect output.
- **Deployment**: designed for a single machine where the backend and the worker share the same
  database and `artifacts/` directory. Production deployment (reverse proxy, TLS, process supervision,
  multi-host setups) is not provided.
- **Hardening**: the system has not been security-audited. Run it locally or on a trusted network; do not expose
  it to the public internet.
- **Database migrations**: the schema lives in one idempotent `schema.sql`; there is no migration tooling yet.
- **Market data**: only Binance USD-M futures are supported, mainly exercised with BTCUSDT. Data is downloaded
  manually; there is no scheduled updater.
- **Billing**: Stripe support is limited to webhook ingestion; there is no checkout flow.
- **Tooling**: start scripts are Windows batch files (other platforms start services manually), and the frontend
  has no automated test suite yet.
- **Public pages**: the landing, pricing, docs and legal pages contain placeholder content.
- **Stability**: APIs, configuration and data formats may change between versions without migration paths.

Feedback, bug reports and pull requests are welcome.

## Contributing

Contributions are welcome. Please read [CONTRIBUTING.md](CONTRIBUTING.md) before opening a pull request.

## Security

Please do not report security vulnerabilities in public issues. Email
[security@subutailabs.com](mailto:security@subutailabs.com) instead, or see [SECURITY.md](SECURITY.md) for all
private reporting options.

## Contact

Subutai is built by **Subutai Labs**, founded by **Altan Geçer** (also known as Redawen, and
[Redawenn](https://github.com/Redawenn) on GitHub).

| Purpose | Contact |
|---|---|
| Website | [subutailabs.com](https://subutailabs.com) |
| General inquiries | [contact@subutailabs.com](mailto:contact@subutailabs.com) |
| Founder (Altan Geçer) | [founder@subutailabs.com](mailto:founder@subutailabs.com) |
| Security reports | [security@subutailabs.com](mailto:security@subutailabs.com) |

For bugs and feature requests, please open a [GitHub issue](https://github.com/Redawenn/subutailabs/issues).

## License

Copyright 2026 Subutai Labs.

Licensed under the [Apache License, Version 2.0](LICENSE). See [NOTICE](NOTICE) for attribution.

Market data is downloaded by each user directly from Binance and is subject to Binance's terms of use; it is not
distributed with this project. Binance and other exchange names are trademarks of their respective owners.
Subutai is not affiliated with or endorsed by Binance.
