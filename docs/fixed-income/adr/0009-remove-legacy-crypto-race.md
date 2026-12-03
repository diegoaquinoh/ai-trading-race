# ADR 0009 — Remove the legacy crypto race

- **Status:** Accepted
- **Date:** 2026-12-02
- **Supersedes:** the coexistence part of [ADR 0001](0001-evolve-existing-repository.md)

## Context

ADR 0001 built the lab inside this repository next to the original crypto AI Trading Race and left
its removal to a separate decision. The crypto race (CoinGecko ingestion, LLM agents, the
five-minute Durable Functions cycle, the `/predict` model service, spot portfolios and its dashboard)
had no live deployment and shared no code path with the lab, but it still carried its own tables,
settings, dependencies (Redis, Azure OpenAI, scikit-learn) and documentation.

## Decision

Remove the crypto race from every layer:

- .NET: its entities, services, controllers, Blazor pages, `MarketCycleOrchestrator` and activities,
  and their tests. Migration `RemoveLegacyCryptoSchema` drops its twelve tables (`Agents`,
  `MarketAssets`, `MarketCandles`, `Portfolios`, `Positions`, `Trades`, `EquitySnapshots`,
  `DecisionLogs`, `DetectedRegimes`, `RuleNodes`, `RegimeNodes`, `RuleEdges`). Earlier migrations
  stay as history.
- Python: `/predict`, the scikit-learn model and its training scripts, the Redis cache and
  idempotency middleware.
- Dashboard: the crypto pages; the app opens on `/fi`.
- Configuration, Docker Compose (Redis), Bicep, scripts and documentation.

Kept: authentication (`Users`, `ApiKeys`, JWT and API keys), which the `/api/v1` endpoints use, and
the shared hosting, CI and deployment scaffolding.

## Consequences

- Applying the migration deletes any crypto race data. Its rollback recreates the tables with their
  original seed rows only.
- A local `ai-trading-race-ml/.env` that still sets `ML_SERVICE_MODEL_*`, `ML_SERVICE_REDIS_*` or the
  never-read `ML_SERVICE_LOG_LEVEL` must drop those lines: unknown `ML_SERVICE_*` keys in a dotenv
  file are rejected at startup.
- The Bicep templates now point `ResearchEngine__BaseUrl` and `ResearchEngine__ApiKey` at the research
  engine container; the signing keys are still not provisioned for a cloud deployment.
- The specification (§4) and the implementation plan describe the repository before this removal
  and are kept as written.
