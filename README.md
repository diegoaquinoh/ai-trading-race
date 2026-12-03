# Fixed Income Research Lab (AI Trading Race) 🏁

A reproducible fixed income research and paper-trading lab. Independent strategies (cash, passive,
quantitative and AI decision architectures) each manage an isolated portfolio of **synthetic**
U.S. Treasury-style notes priced from observed Treasury par curves. The lab measures what document
retrieval (RAG), graph-assisted retrieval and a bounded specialist team change, with an auditable
trail from evidence to trade.

[![Backend CI](https://github.com/diegoaquinoh/ai-trading-race/workflows/Backend%20CI%2FCD/badge.svg?branch=main)](https://github.com/diegoaquinoh/ai-trading-race/actions)
[![Functions CI](https://github.com/diegoaquinoh/ai-trading-race/workflows/Azure%20Functions%20CI%2FCD/badge.svg?branch=main)](https://github.com/diegoaquinoh/ai-trading-race/actions)
[![Frontend CI](https://github.com/diegoaquinoh/ai-trading-race/workflows/Frontend%20CI%2FCD/badge.svg?branch=main)](https://github.com/diegoaquinoh/ai-trading-race/actions)
[![ML Service CI](https://github.com/diegoaquinoh/ai-trading-race/workflows/ML%20Service%20CI%2FCD/badge.svg?branch=main)](https://github.com/diegoaquinoh/ai-trading-race/actions)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://opensource.org/licenses/MIT)

## 📈 Fixed Income Research Lab

Specification: [docs/FIXED_INCOME_PLATFORM_SPEC.md](./docs/FIXED_INCOME_PLATFORM_SPEC.md) ·
plan: [docs/fixed-income/IMPLEMENTATION_PLAN.md](./docs/fixed-income/IMPLEMENTATION_PLAN.md) ·
requirement status: [docs/fixed-income/traceability.md](./docs/fixed-income/traceability.md)

### What is implemented

- **Canonical Python engine** (`ai-trading-race-ml/research_engine`, QuantLib 1.44): synthetic
  fixed-rate notes, U.S. government-bond calendar, Treasury par-curve bootstrap, settlement- and
  valuation-anchored pricing, accrued interest, DV01/key-rate/duration, versioned scenarios, fills
  at the next session's observation with declared half-spreads, balanced ledger postings, FIFO lots,
  settlement, coupons and redemptions, risk policy, and a daily replay runner with checkpoints.
- **.NET transactional authority** (schema `fi`, `/api/v1`): verifies HMAC-signed transition
  proposals, re-checks policy and commits atomically with idempotent command ids. Durable
  orchestration for replay and (disabled by default) forward paper cycles.
- **Evidence:** Federal Reserve FOMC statements and minutes 2023–2024 (offline fixtures, provenance
  and reconstructed availability), chunking, hybrid retrieval (BM25 + deterministic local
  embedding), a typed knowledge graph (in-memory default, Neo4j optional), graph-assisted
  retrieval, citation validation, and a 60-question benchmark.
- **Strategies:** `cash`, `static_ladder`, `quant_duration`, and `llm_market`, `llm_rag`,
  `llm_graph`, `llm_team` (lead + macro researcher + critical reviewer) under shared decision
  budgets, typed tools, validation and audit.
- **Reproducibility:** immutable hashed manifests, separate fresh-inference and recorded-replay
  modes, recorded demo bundle, reports and methodology card. Dashboard pages under `/fi`.

### What it is not (yet)

- **No hosted LLM has been run.** No LLM credentials exist for this project. AI strategies run on
  provider `reference` (`reference-heuristic-v1`), a deterministic rule-based policy model, not an
  LLM. Anthropic/OpenAI-compatible clients exist and are tested only with mocked transports.
- **No real bonds or market quotes.** Instruments are synthetic; prices are curve-model observations.
  Observed-security mode (M8) and intraday execution (M9) are gated, not delivered.
- The Neo4j path is untested against a live server. The repository targets .NET 8, whose support
  ends 10 Nov 2026; the upgrade is a pending migration
  ([ADR 0007](./docs/fixed-income/adr/0007-dotnet-10-upgrade-deferred.md)).

### Run the recorded demo offline (no services, no credentials)

```bash
cd ai-trading-race-ml
python3 -m venv .venv && .venv/bin/pip install -r requirements.txt -r requirements-dev.txt
.venv/bin/python -m research_engine demo verify     # replays the bundle with every provider disabled (~20 s)
.venv/bin/python -m research_engine demo build --overwrite   # optional: rebuild the bundle (~70 s)
```

The bundle `ai-trading-race-ml/fixtures/demo/fi-demo-2024q1/` replays 2024-01-02 → 2024-03-28
(61 sessions, covering the 31 Jan and 20 Mar 2024 FOMC statements and two minutes releases) for
seven competitors. Headline from that recorded run: synthetic instruments, reference model (not an
LLM), one repetition, **not statistically significant**. In a quarter in which the 2Y, 5Y and 10Y
Treasury par yields rose 25–28 bp, net returns ranged from 0.00% (`cash`) and −0.35% (`llm_rag`/`llm_graph`/
`llm_team`, which made identical decisions) to −0.72% (`llm_market`), mostly following each
portfolio's rate exposure (average DV01 305–438 USD/bp). See the
[demo report](./docs/fixed-income/reports/demo-experiment.md).

### Fixed income documentation

| Document | Content |
|---|---|
| [docs/fixed-income/reports/demo-experiment.md](./docs/fixed-income/reports/demo-experiment.md) | Demo experiment report (results, risk, costs, failures, evidence, limitations) |
| [docs/fixed-income/reports/cost-sensitivity.md](./docs/fixed-income/reports/cost-sensitivity.md) | Half-spread 0.00 / 0.02 / 0.05 reruns |
| [docs/fixed-income/reports/evidence-benchmark.md](./docs/fixed-income/reports/evidence-benchmark.md) | Hybrid vs graph retrieval benchmark |
| [docs/fixed-income/reports/methodology-card.md](./docs/fixed-income/reports/methodology-card.md) | Hypotheses, variants, metrics, splits, trial registry |
| [docs/fixed-income/operations.md](./docs/fixed-income/operations.md) | Local startup, secrets, migrations, checkpoints, backups, index rebuild, troubleshooting |
| [docs/fixed-income/traceability.md](./docs/fixed-income/traceability.md) | FI-01…FI-16 and milestone status |
| [docs/fixed-income/adr/](./docs/fixed-income/adr/) | Architecture decision records 0001–0009 |
| [numerical-methods](./docs/fixed-income/numerical-methods.md) · [accounting](./docs/fixed-income/accounting.md) · [execution-and-policy](./docs/fixed-income/execution-and-policy.md) | Engine design |
| [evidence-and-retrieval](./docs/fixed-income/evidence-and-retrieval.md) · [provenance-and-time-policy](./docs/fixed-income/provenance-and-time-policy.md) · [agents-and-validation](./docs/fixed-income/agents-and-validation.md) | Evidence, time policy, agents |

Local application startup (SQL Server, Azurite, Python engine, .NET API, React, optional
`docker compose --profile graph` Neo4j) is in the
[operations guide](./docs/fixed-income/operations.md). The quick start below starts the same
infrastructure.

## 🏗️ Architecture

```
React dashboard (/fi)
        │  /api/v1 (JWT or X-API-Key)
        ▼
.NET API (hosted run queue)  ─or─  Azure Functions (durable replay, paper cycles)
        │  verify signed proposals, re-check policy, commit atomically
        ├─────────────────────────►  SQL Server (schema fi)
        │  /internal/v1 (X-API-Key)
        ▼
Python research engine (FastAPI + research_engine)
  pricing · ledger · evidence retrieval · strategies
```

- **Research engine** (`ai-trading-race-ml`): the canonical numerical, accounting, evidence and agent
  code (`research_engine`, CLI `fi-research`) behind a FastAPI adapter serving `/internal/v1/*`. It
  signs `TransitionProposal`s and `StrategyResult`s; it never writes application state.
- **.NET API** (`AiTradingRace.Web`): public `/api/v1`, JWT/API-key authentication and rate limiting.
  Verifies signatures, re-checks policy and commits with idempotent command ids. By default it also
  executes queued runs (`FixedIncome:Execution:RunExecutionHost=web`).
- **Azure Functions** (`AiTradingRace.Functions`): durable replay orchestration when
  `RunExecutionHost=functions`, and forward paper cycles (disabled by default).
- **Dashboard** (`ai-trading-race-web`): experiments, runs, instruments, curves, portfolios, decisions,
  evidence and health pages under `/fi`.

### Local Services (Docker Compose)

```
┌─────────────────────────────────────────────────────────────────┐
│                     Docker Compose Services                     │
├─────────────────────────────────────────────────────────────────┤
│  • SQL Server 2022 (port 1433)                                  │
│  • Research engine FastAPI (port 8000)                          │
│  • Azurite (ports 10000-10002) — Durable Functions storage      │
│  • Neo4j (ports 7474/7687) — optional, --profile graph          │
└─────────────────────────────────────────────────────────────────┘
                              │
┌─────────────────────────────┴─────────────────────────────────┐
│  ASP.NET Core API (port 5001)                                 │
│  Azure Functions (port 7071) — when runs execute in Functions │
│  React Dashboard (port 5173)                                  │
└───────────────────────────────────────────────────────────────┘
```

### Cloud Services (Azure)

```
┌─────────────────────────────────────────────────────────────────┐
│                    Azure (francecentral)                        │
├─────────────────────────────────────────────────────────────────┤
│  App Service (F1)      — ASP.NET Core API                       │
│  Azure SQL (Free tier) — Database                               │
│  Container App         — Python research engine (ghcr.io image) │
├─────────────────────────────────────────────────────────────────┤
│                    Azure (westeurope)                           │
├─────────────────────────────────────────────────────────────────┤
│  Functions (Consumption) — Durable orchestration                │
│  Static Web App (Free)   — React frontend                       │
└─────────────────────────────────────────────────────────────────┘
```

### Project Structure

```
ai-trading-race/
├── AiTradingRace.Web/              # ASP.NET Core API: /api/v1, authentication, hosted run queue
├── AiTradingRace.Domain/           # Entities (schema fi, users, API keys)
├── AiTradingRace.Application/      # Fixed income contracts, options and service interfaces
├── AiTradingRace.Infrastructure/   # EF Core (schema fi), commit protocol, research-engine client
├── AiTradingRace.Functions/        # Durable replay and paper-cycle orchestration
├── AiTradingRace.Tests/            # .NET tests (contracts, parity, commit protocol, orchestration)
├── ai-trading-race-web/            # React dashboard (Vite + TypeScript), pages under /fi
├── ai-trading-race-ml/             # Python research engine (research_engine) + FastAPI adapter
├── contracts/                      # JSON Schemas, OpenAPI, canonical-JSON vectors, parity fixtures
├── docs/                           # Specification, ADRs, reports, operations guide
├── infra/                          # Azure Bicep IaC
├── scripts/                        # Database setup, deploy & credential scripts
└── .github/workflows/              # CI/CD pipelines
```

## 🛠️ Tech Stack

| Layer               | Technologies                                                            |
| ------------------- | ----------------------------------------------------------------------- |
| **Backend**         | .NET 8, ASP.NET Core, Entity Framework Core                             |
| **Orchestration**   | Azure Functions v4 (isolated worker), Durable Functions                 |
| **Research engine** | Python 3.13, FastAPI, QuantLib, NumPy, SQLAlchemy                       |
| **Database**        | SQL Server 2022 (Neo4j optional for the evidence graph)                 |
| **Frontend**        | React 19, TypeScript, Vite, TanStack Query, Recharts                    |
| **Infrastructure**  | Docker Compose (local), Azure Bicep (cloud)                             |
| **Cloud**           | Azure App Service, Functions, Container Apps, Static Web App, Azure SQL |
| **CI/CD**           | GitHub Actions                                                          |

## 📋 Prerequisites

- **Docker Desktop** — SQL Server, Azurite, research engine (optional Neo4j)
- **.NET 8 SDK** — API, Functions and tests
- **Node.js 20+** — React dashboard
- **Python 3.13** — research engine, demo and tests (optional for the service if using Docker)
- **Azure Functions Core Tools v4** — only when runs execute in Functions

<details>
<summary><b>macOS Installation (Apple Silicon)</b></summary>

```bash
# .NET 8 SDK
brew install dotnet@8
brew link dotnet@8 --force
export PATH="/opt/homebrew/opt/dotnet@8/bin:$PATH"

# EF Core tools
dotnet tool install --global dotnet-ef
export PATH="$HOME/.dotnet/tools:$PATH"

# Azure Functions Core Tools
brew tap azure/functions
brew install azure-functions-core-tools@4

# Process manager (optional, recommended)
brew install overmind
```

</details>

## 🚀 Quick Start

### 1. Configure environment

```bash
cp .env.example .env
# Fill in SA_PASSWORD, ML_SERVICE_API_KEY, ML_SERVICE_SIGNING_KEY, RESEARCH_SIGNING_KEY
# and the matching ResearchEngine__* values
```

> ⚠️ **SQL Server password requirements:** Min 8 chars, uppercase, lowercase, digit, special char (`@#$` — avoid `!` on macOS/zsh)

### 2. Start infrastructure

```bash
docker compose up -d
```

This starts SQL Server, Azurite (Durable Functions storage) and the research engine service.
`docker compose --profile graph up -d neo4j` adds the optional Neo4j graph backend.

### 3. Initialize database

```bash
source .env
./scripts/setup-database.sh
```

### 4. Start services

**Option A: One command (recommended)**

```bash
overmind start -f Procfile.dev
```

**Option B: Manual**

```bash
# Terminal 1: Backend API
source .env && cd AiTradingRace.Web && dotnet run

# Terminal 2: Frontend
cd ai-trading-race-web && npm install && npm run dev

# Terminal 3 (only if FixedIncome__Execution__RunExecutionHost=functions): Azure Functions
cd AiTradingRace.Functions && func start
```

### 5. Access the app

| Service         | URL                                                |
| --------------- | -------------------------------------------------- |
| Dashboard       | http://localhost:5173/fi                           |
| API health      | http://localhost:5001/api/v1/health/fixed-income   |
| Functions       | http://localhost:7071/api/health                   |
| Research engine | http://localhost:8000/health                       |

Experiments, runs, evidence ingestion and index builds are described in the
[operations guide](./docs/fixed-income/operations.md).

## 🧪 Testing

```bash
make test               # backend, frontend and Python checks (as in CI)
make test-backend       # .NET tests without the Docker-based Integration category
make test-backend-all   # .NET tests including SQL Server integration tests (requires Docker)
make test-frontend      # lint, type check and production build
cd ai-trading-race-ml && .venv/bin/python -m pytest -q   # Python engine suites
```

On 2026-12-02: .NET 307 passed (plus 3 SQL Server integration tests); Python 390 passed
(2 integration tests deselected).

## ☁️ Cloud Deployment (Azure)

> ⚠️ The templates and scripts below deploy the API, Functions, research engine container and
> dashboard, but they do not provision the fixed income signing keys (`ResearchEngine__SigningKey`,
> `ML_SERVICE_SIGNING_KEY`, `RESEARCH_SIGNING_KEY`), and .NET 8 is out of support
> ([ADR 0007](./docs/fixed-income/adr/0007-dotnet-10-upgrade-deferred.md)). Do not use them for a new
> public deployment yet.

### First-time setup

```bash
# 1. Copy and fill in all values (API keys, passwords, domain)
cp .env.example .env

# 2. Log in to Azure
az login

# 3. Provision all Azure resources (Bicep IaC)
source .env
./scripts/deploy-infra.sh

# 4. Deploy all application code
./scripts/deploy-app.sh
```

`deploy-infra.sh` creates: resource group, App Service, Azure SQL, Azure Functions, Container App, Static Web App.
`deploy-app.sh` builds & pushes the research engine Docker image, runs DB migrations, deploys the API + Functions + Container App, and injects Function keys.

### CI/CD (GitHub Actions)

On every push to `main`, the `deploy.yml` workflow runs automatically. Some deploy steps use publish profiles (automated), others require `AZURE_CREDENTIALS` service principal which isn't available when Entra ID is org-controlled (manual).

**Automated deploys (on push to `main`):**

| Workflow Job       | Target         | Secret                              |
| ------------------ | -------------- | ----------------------------------- |
| `deploy-api`       | App Service    | `AZURE_WEBAPP_PUBLISH_PROFILE`      |
| `deploy-functions` | Function App   | `AZURE_FUNCTIONAPP_PUBLISH_PROFILE` |
| `deploy-frontend`  | Static Web App | `AZURE_STATIC_WEB_APPS_API_TOKEN`   |

**Manual operations (require `az login`):**

| Task                    | Command                                                              |
| ----------------------- | -------------------------------------------------------------------- |
| DB Migration            | `./scripts/migrate-azure-db.sh`                                      |
| Research engine deploy  | `./scripts/deploy-app.sh` (or see below)                             |
| Post-deploy checks      | `curl https://ai-trading-race-api.azurewebsites.net/api/auth/health` |

<details>
<summary><b>Manual Research Engine Deploy</b></summary>

```bash
# Build and push Docker image
docker build -t ghcr.io/diegoaquinoh/ai-trading-race-ml:latest ./ai-trading-race-ml
docker push ghcr.io/diegoaquinoh/ai-trading-race-ml:latest

# Update Container App
az containerapp update \
  --name ai-trading-ml \
  --resource-group ai-trading-rg \
  --image ghcr.io/diegoaquinoh/ai-trading-race-ml:latest
```

</details>

<details>
<summary><b>Manual DB Migration</b></summary>

```bash
# Option A: Use the existing script
./scripts/migrate-azure-db.sh

# Option B: Direct EF Core update (requires connection string)
dotnet ef database update \
  --project AiTradingRace.Infrastructure \
  --startup-project AiTradingRace.Web
```

</details>

#### Required GitHub Secrets

| Secret                              | How to get it                                          |
| ----------------------------------- | ------------------------------------------------------ |
| `AZURE_WEBAPP_PUBLISH_PROFILE`      | Azure Portal → App Service → Download publish profile  |
| `AZURE_FUNCTIONAPP_PUBLISH_PROFILE` | Azure Portal → Function App → Download publish profile |
| `AZURE_STATIC_WEB_APPS_API_TOKEN`   | Auto-created when SWA linked to GitHub                 |

### Required tools

```bash
brew install azure-cli jq sqlcmd
dotnet tool install --global dotnet-ef
```

## 📚 Documentation

| Document                                                       | Description                                                |
| -------------------------------------------------------------- | ---------------------------------------------------------- |
| [docs/fixed-income/](./docs/fixed-income/)                     | Fixed income lab: reports, ADRs, operations, traceability  |
| [scripts/README.md](./scripts/README.md)                       | Database & deployment scripts guide                        |
| [ai-trading-race-ml/README.md](./ai-trading-race-ml/README.md) | Research engine service setup and internal API             |

## 🔒 Security

- Environment variables via `.env` (excluded from git)
- API keys in `local.settings.json` (not versioned)
- JWT authentication with API key fallback
- Rate limiting (global, per-user, auth-endpoint)
- Service-to-service auth with `X-API-Key` headers
- Production: Azure Key Vault for managed secrets

## 📄 License

This project is licensed under the MIT License — see [LICENSE](./LICENSE) for details.

## 🤝 Contributing

Contributions are welcome! Please feel free to submit a Pull Request.
