"""Transactional JSONL ingestion with explicit ordering and quarantine rules."""

from __future__ import annotations

import hashlib
import json
import re
import sqlite3
from datetime import date, datetime
from pathlib import Path
from typing import Iterable


SCHEMA = Path(__file__).resolve().parent.parent / "sql" / "schema.sql"
MAX_SQLITE_INTEGER = 2**63 - 1


def connect(path: str | Path) -> sqlite3.Connection:
    db = sqlite3.connect(str(path), isolation_level=None)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    db.executescript(SCHEMA.read_text(encoding="utf-8"))
    return db


def _text(value: object, field: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{field} must be a nonempty string")
    try:
        value.encode("utf-8")
    except UnicodeEncodeError as exc:
        raise ValueError(f"{field} must contain valid Unicode text") from exc
    return value


def _integer(value: object, field: str, minimum: int) -> int:
    if type(value) is not int or not minimum <= value <= MAX_SQLITE_INTEGER:
        raise ValueError(f"{field} must be an integer in [{minimum}, {MAX_SQLITE_INTEGER}]")
    return value


def _reject_duplicate_keys(pairs: list[tuple[str, object]]) -> dict:
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key: {key!r}")
        result[key] = value
    return result


def validate(raw: str) -> tuple[dict, str]:
    event = json.loads(raw, object_pairs_hook=_reject_duplicate_keys)
    if not isinstance(event, dict):
        raise ValueError("record must be a JSON object")
    required = {"event_id", "order_id", "sequence", "operation", "event_time"}
    if not required <= event.keys():
        raise ValueError("missing fields: " + ", ".join(sorted(required - event.keys())))
    for field in ("event_id", "order_id"):
        _text(event[field], field)
    _integer(event["sequence"], "sequence", 1)
    if event["operation"] not in ("upsert", "delete"):
        raise ValueError("operation must be upsert or delete")
    timestamp = _text(event["event_time"], "event_time")
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d{1,6})?Z", timestamp):
        raise ValueError("event_time must be a UTC ISO timestamp ending in Z")
    datetime.fromisoformat(timestamp.replace("Z", "+00:00"))
    allowed = required | ({"payload"} if event["operation"] == "upsert" else set())
    if set(event) != allowed:
        raise ValueError("unexpected or missing fields for operation")
    if event["operation"] == "upsert":
        payload = event["payload"]
        fields = {"order_date", "customer_id", "amount_cents", "currency"}
        if not isinstance(payload, dict) or set(payload) != fields:
            raise ValueError("upsert payload must contain exactly: " + ", ".join(sorted(fields)))
        _text(payload["customer_id"], "customer_id")
        day = _text(payload["order_date"], "order_date")
        if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day):
            raise ValueError("order_date must be YYYY-MM-DD")
        date.fromisoformat(day)
        _integer(payload["amount_cents"], "amount_cents", 0)
        if payload["currency"] not in ("USD", "EUR"):
            raise ValueError("currency must be USD or EUR in this demo contract")
    canonical = json.dumps(event, sort_keys=True, separators=(",", ":"), allow_nan=False)
    return event, canonical


def quarantine(db: sqlite3.Connection, raw: str, reason: str) -> None:
    digest = hashlib.sha256(raw.encode("utf-8")).hexdigest()
    db.execute(
        "INSERT OR IGNORE INTO quarantine VALUES (?, ?, ?)", (digest, raw, reason)
    )


def process(db: sqlite3.Connection, raw: str) -> str:
    try:
        event, canonical = validate(raw)
    except (ValueError, TypeError) as exc:
        quarantine(db, raw, "schema: " + str(exc))
        return "quarantined"
    existing = db.execute(
        "SELECT canonical_json FROM events WHERE event_id = ?", (event["event_id"],)
    ).fetchone()
    if existing:
        if existing["canonical_json"] == canonical:
            return "duplicates"
        quarantine(db, raw, "event_id_conflict: accepted event_id has different content")
        return "quarantined"
    existing_sequence = db.execute(
        "SELECT event_id FROM events WHERE order_id = ? AND sequence = ?",
        (event["order_id"], event["sequence"]),
    ).fetchone()
    if existing_sequence:
        quarantine(db, raw, "sequence_conflict: another event_id owns this order sequence")
        return "quarantined"
    current = db.execute(
        "SELECT sequence FROM order_state WHERE order_id = ?", (event["order_id"],)
    ).fetchone()
    outcome = "stale" if current and current["sequence"] > event["sequence"] else "applied"
    db.execute(
        "INSERT INTO events VALUES (?, ?, ?, ?, ?, ?, ?)",
        (event["event_id"], event["order_id"], event["sequence"], event["operation"],
         event["event_time"], canonical, outcome),
    )
    if outcome == "applied":
        deleted = event["operation"] == "delete"
        payload = event.get("payload", {})
        db.execute(
            """INSERT INTO order_state VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(order_id) DO UPDATE SET
                sequence = excluded.sequence, last_event_id = excluded.last_event_id,
                event_time = excluded.event_time, deleted = excluded.deleted,
                order_date = excluded.order_date, customer_id = excluded.customer_id,
                amount_cents = excluded.amount_cents, currency = excluded.currency""",
            (event["order_id"], event["sequence"], event["event_id"], event["event_time"],
             int(deleted), payload.get("order_date"), payload.get("customer_id"),
             payload.get("amount_cents"), payload.get("currency")),
        )
    return outcome


def ingest(db: sqlite3.Connection, records: Iterable[str], source: str = "memory",
           fail_after: int | None = None) -> dict:
    """Commit an entire batch, or roll it back on an operational failure.

    Contract violations are quarantined within the batch, not fatal errors.
    fail_after is a deliberate crash simulator used to verify atomicity.
    """
    counts = dict(processed=0, applied=0, stale=0, duplicates=0, quarantined=0)
    db.execute("BEGIN IMMEDIATE")
    try:
        for raw in records:
            outcome = process(db, raw.rstrip("\r\n"))
            counts[outcome] += 1
            counts["processed"] += 1
            if fail_after is not None and counts["processed"] == fail_after:
                raise RuntimeError(f"simulated failure after {fail_after} records")
        db.execute(
            """INSERT INTO batch_audit
            (source, processed, applied, stale, duplicates, quarantined)
            VALUES (?, ?, ?, ?, ?, ?)""",
            (source, counts["processed"], counts["applied"], counts["stale"],
             counts["duplicates"], counts["quarantined"]),
        )
        db.execute("COMMIT")
    except BaseException:
        db.execute("ROLLBACK")
        raise
    return counts


def report(db: sqlite3.Connection) -> dict:
    return {
        "counts": {
            name: db.execute(f"SELECT COUNT(*) FROM {name}").fetchone()[0]
            for name in ("events", "order_state", "current_orders", "quarantine", "batch_audit")
        },
        "daily_order_value": [dict(row) for row in db.execute(
            "SELECT * FROM daily_order_value ORDER BY order_date, currency"
        )],
    }
