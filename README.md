# Data Engineering Daily

One runnable project at a time, progressing from fundamentals to original systems.

| Day | Project | Concepts |
| --- | --- | --- |
| 001 | [Trustworthy sales ETL](001-sales-etl/README.md) | Validation, deduplication, SQLite, idempotent loading, SQL aggregation |
| 002 | [Resumable API ingestion](002-resumable-api/README.md) | Pagination, retries, atomic checkpoints, crash recovery |
| 003 | [CDC Reliability Lab](003-cdc-reliability-lab/README.md) | Sequence-aware updates, tombstones, idempotent replay, quarantine, atomic rollback, SQL marts |

| 004 | [Lifeline Ledger](004-lifeline-ledger/README.md) | Official NWS/USDA ingestion, geospatial joins, versioned evidence, quality checks, disaster-access verification desk |

The CDC lab uses synthetic JSONL events and local SQLite; it does not implement live database-log capture or distributed streaming. Its README documents the invariants and limitations, and its [learning plan](003-cdc-reliability-lab/docs/LEARNING_PLAN.md) describes extensions.

Planned progression: dimensional models → orchestration → cloud warehousing → live streaming and CDC → lineage and schema-drift recovery. Future integrations are planned, not yet implemented.
