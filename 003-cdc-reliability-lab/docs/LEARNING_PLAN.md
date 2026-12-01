# Make this project your own

This is an AI-assisted starting implementation. Run it, inspect its decisions, and add an independently understood extension before presenting it as evidence of your engineering work. Do not claim workplace usage, production scale, or tools that are only on this roadmap.

## Week 1: correctness and ownership

1. Run every documented command from a fresh checkout. Inspect the event ledger, tombstones, quarantine reasons, and audit rows with SQL.
2. Explain why event time is insufficient to order conflicting updates, why deletes need retained state, and why replay counts differ from stored row counts.
3. Add tests for two edge cases you choose. Explain what incorrect implementation each test would catch.
4. Implement an operational feature: a quarantine export/review CLI, source reconciliation report, or a batch-size limit with explicit checkpoint semantics. Document the tradeoff.
5. Record a short demo showing a normal batch, a failed batch, and a successful replay. Use synthetic data only.

## Week 2: choose one deployment extension

- **Streaming direction:** integrate Kafka or Redpanda and PostgreSQL. Document how consumer offsets relate to database commits. Demonstrate restart, duplicate delivery, late arrival, and tombstone retention. Keep the same correctness tests where possible; add integration tests for the broker path.
- **Analytics engineering direction:** move the mart to dbt with DuckDB or PostgreSQL. Add uniqueness, not-null, accepted-value, relationship, and reconciliation checks; preserve currency grouping. Document incremental model assumptions and backfill behavior.
- **Operations direction:** add scheduling, explicit retries with bounds, a durable failed-run log, CI, and a measured workload. Publish reproducible benchmark commands and actual results, including failure recovery.

Choose one direction and finish it before adding more components. A smaller project whose behavior you can defend is easier to evaluate than a list of untested integrations.

## Resume wording

While learning, label it **in progress** and describe only implemented behavior. After running the tests, understanding the code, and making the project your own, these bullets can be adapted:

- Implemented a Python/SQL change-event pipeline with event deduplication, sequence-aware updates, tombstones, and quarantine to preserve current-state order analytics under replay and late arrivals.
- Validated transactional rollback and recovery with integration tests covering duplicate delivery, conflicting events, schema failures, and source-read interruptions; exposed reconciled batch audit counts and currency-separated SQL marts.

Do not add a percentage improvement or events-per-second number without a documented, reproducible measurement. Do not call this a Kafka, cloud, or production project unless those capabilities have actually been implemented and verified.
