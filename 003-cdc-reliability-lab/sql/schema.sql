PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS events (
    event_id TEXT PRIMARY KEY,
    order_id TEXT NOT NULL,
    sequence INTEGER NOT NULL,
    operation TEXT NOT NULL CHECK(operation IN ('upsert', 'delete')),
    event_time TEXT NOT NULL,
    canonical_json TEXT NOT NULL,
    outcome TEXT NOT NULL CHECK(outcome IN ('applied', 'stale')),
    UNIQUE(order_id, sequence)
);

CREATE TABLE IF NOT EXISTS order_state (
    order_id TEXT PRIMARY KEY,
    sequence INTEGER NOT NULL,
    last_event_id TEXT NOT NULL REFERENCES events(event_id),
    event_time TEXT NOT NULL,
    deleted INTEGER NOT NULL CHECK(deleted IN (0, 1)),
    order_date TEXT,
    customer_id TEXT,
    amount_cents INTEGER,
    currency TEXT
);

CREATE TABLE IF NOT EXISTS quarantine (
    fingerprint TEXT PRIMARY KEY,
    raw_record TEXT NOT NULL,
    reason TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS batch_audit (
    batch_id INTEGER PRIMARY KEY AUTOINCREMENT,
    source TEXT NOT NULL,
    processed INTEGER NOT NULL,
    applied INTEGER NOT NULL,
    stale INTEGER NOT NULL,
    duplicates INTEGER NOT NULL,
    quarantined INTEGER NOT NULL,
    committed_at TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%fZ', 'now')),
    CHECK(processed = applied + stale + duplicates + quarantined)
);

CREATE VIEW IF NOT EXISTS current_orders AS
SELECT order_id, sequence, last_event_id, event_time,
       order_date, customer_id, amount_cents, currency
FROM order_state WHERE deleted = 0;

-- This is a current-state order-value mart, NOT booked revenue or change history.
-- The currency key intentionally prevents summing amounts across currencies.
CREATE VIEW IF NOT EXISTS daily_order_value AS
SELECT order_date, currency, COUNT(*) AS order_count,
       SUM(amount_cents) AS amount_cents
FROM current_orders GROUP BY order_date, currency;
