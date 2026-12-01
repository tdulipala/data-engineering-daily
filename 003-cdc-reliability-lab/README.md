# CDC Reliability Lab

A small, runnable data engineering project that answers a practical question: **how can an order analytics table stay correct when change events arrive twice, arrive late, contain invalid data, or stop halfway through a batch?**

The input is synthetic JSONL. The implementation uses Python 3.10+ and SQLite from the Python standard library, with no paid services or third-party packages. It models change-event processing; it does **not** capture a database transaction log or claim distributed, production-scale performance.

## Run it

From the `data-engineering-daily` repository root:

```sh
cd 003-cdc-reliability-lab
python3 -m unittest discover -s tests -v
python3 -m cdc_lab demo --db work/demo.sqlite
python3 -m cdc_lab demo --db work/demo.sqlite
```

The second demo invocation deliberately replays the same batch. If using the standalone ZIP, enter its extracted `cdc-reliability-lab` directory instead. Use a new database filename to repeat a clean first run.

| Metric | First run | Replay |
|---|---:|---:|
| Input records | 13 | 13 |
| Applied | 6 | 0 |
| Valid stale events | 2 | 0 |
| Duplicate events | 1 | 9 |
| Quarantine attempts | 4 | 4 |
| Stored valid events | 8 | 8 |
| Stored quarantine records | 4 | 4 |
| Current active orders | 2 | 2 |

The mart contains one USD order worth 9,000 cents and one EUR order worth 4,000 cents. These amounts are deliberately kept separate. They are **current order value**, not recognized revenue.

To generate and ingest an inspectable file:

```sh
python3 -m cdc_lab generate --output work/events.jsonl
python3 -m cdc_lab ingest --input work/events.jsonl --db work/file-demo.sqlite
python3 -m cdc_lab report --db work/file-demo.sqlite
```

## Architecture

```mermaid
flowchart LR
    A[Synthetic JSONL events] --> B[Strict contract validation]
    B -->|invalid| Q[Quarantine with reason]
    B -->|valid| C[Event ID and sequence checks]
    C -->|conflict| Q
    C -->|new event| D[Immutable accepted-event ledger]
    D --> E[Highest-sequence current state and tombstones]
    E --> F[SQL current_orders view]
    F --> G[SQL daily_order_value mart]
    C --> H[Per-batch audit counts]
```

Ledger, state, quarantine, and audit writes commit in **one SQLite transaction per batch**. Operational exceptions roll everything back. Invalid business records are quarantined while other records in the same batch continue.

## Contract and invariants

- Each event has a globally unique `event_id`, an `order_id`, a positive integer `sequence`, an operation, and a UTC event timestamp. The sequence is authoritative for ordering; timestamps are retained for inspection.
- An upsert is a **complete after-image**, with `order_date`, `customer_id`, integer `amount_cents`, and `currency` (`USD` or `EUR` in this example). A delete contains no payload.
- Exact replays, including changes to JSON key ordering or whitespace, do not mutate accepted state.
- Reusing an accepted event ID with different content is quarantined. Two IDs claiming the same order sequence are also quarantined after the first accepted event. This conflict policy requires upstream investigation; it does not pretend to know which conflicting event is correct.
- A lower sequence is retained as a valid stale event but cannot overwrite a newer state.
- A delete retains a tombstone, even if it arrives before an insert. Older events cannot resurrect it; an explicitly newer upsert can.
- Unknown fields, duplicate JSON keys, missing timezone information, malformed JSON, invalid dates, negative amounts, booleans in integer fields, and unsupported currencies are rejected by the contract.
- Quarantine records are deduplicated by a hash of the raw line. Audit counts measure **attempts**, so repeated invalid input still contributes to a replay's quarantine count.
- Every committed batch reconciles: processed = applied + stale + duplicates + quarantined. Replays add audit records even when data state remains unchanged.

## Prove failure recovery

Use a fresh database filename:

```sh
python3 -m cdc_lab demo --db work/recovery.sqlite --fail-after 3
# Expected: nonzero exit with a deliberate RuntimeError.
python3 -m cdc_lab report --db work/recovery.sqlite
# Expected: all five table/view counts are zero; the schema still exists.
python3 -m cdc_lab demo --db work/recovery.sqlite
# Expected: the same first-run result shown above.
```

The integration suite checks all six arrival orders of a three-event history, full-batch replay, ID/sequence conflicts, tombstones, reactivation, schema failures, rollback after state and quarantine writes, rollback after a source-read failure, and reconciliation. Tests use isolated in-memory databases; CLI examples demonstrate persistent databases.

## Inspect the SQL

`sql/schema.sql` defines the accepted-event ledger, latest state, quarantine, audit table, and both analytics views. The ledger records whether an event was applied **at ingestion time**; that label is not a claim that the event remains the latest version.

Example query, if the optional `sqlite3` command-line client is available:

```sh
sqlite3 -header -column work/demo.sqlite 'SELECT * FROM daily_order_value;'
sqlite3 -header -column work/demo.sqlite 'SELECT reason, COUNT(*) FROM quarantine GROUP BY reason;'
```

## Deliberate limits

- This is a local single-writer lab. There is no Kafka, dbt, Spark, cloud deployment, scheduler, SCD Type 2 history, or throughput benchmark in the implementation.
- Per-order sequences must be assigned reliably upstream. Sparse sequences are allowed; missing-sequence detection and source reconciliation are future work.
- Batch atomicity is not a claim of end-to-end exactly-once delivery. External source offsets and destination commits are not coordinated here.
- Accepted history and tombstones are not expired. There is no schema migration system or automated quarantine correction/replay workflow.
- A source read error is fatal to the batch. A failed batch leaves no committed audit row; an external runner would need to capture failures and alert.
- Integer cents avoid floating-point rounding. The application allows signed-64-bit values per record; a sufficiently large aggregate can exceed SQLite integer capacity. No financial accuracy or production suitability is claimed.
- Fixtures are intentionally small. A benchmark must state hardware, dataset, size, transaction settings, and failure behavior before any scale claim is made.

See [the learning and extension plan](docs/LEARNING_PLAN.md) for next steps and what to be able to explain before using this project in an interview.
