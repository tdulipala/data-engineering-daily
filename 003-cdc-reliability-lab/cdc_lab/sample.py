"""Deterministic synthetic fixtures. No real customers or employer data."""

import json


def event(event_id: str, order_id: str, sequence: int, amount_cents: int = 10000,
          operation: str = "upsert", currency: str = "USD") -> dict:
    value = dict(event_id=event_id, order_id=order_id, sequence=sequence,
                 operation=operation, event_time="2026-01-01T12:00:00Z")
    if operation == "upsert":
        value["payload"] = dict(order_date="2026-01-01", customer_id="synthetic-customer",
                                amount_cents=amount_cents, currency=currency)
    return value


def sample_lines() -> list[str]:
    rows = [
        event("e1", "o100", 1),
        event("e2", "o101", 1, 2500),
        event("e3", "o100", 3, 9000),
        event("e4", "o100", 2, 9500),  # Valid late arrival, retained but not applied.
        event("e1", "o100", 1),  # Exact replay.
        event("e5", "o102", 4, operation="delete"),  # Tombstone arrives first.
        event("e6", "o102", 2, 8000),  # Must not resurrect deleted state.
        event("bad-amount", "o104", 1, -5),
        "{not-json",
        event("e1", "o100", 1, 999),  # Same ID, changed content.
        event("e7", "o101", 2, operation="delete"),
        event("e8", "o103", 1, 4000, currency="EUR"),
        event("conflicting-seq", "o100", 3, 7000),
    ]
    return [row if isinstance(row, str) else json.dumps(row) for row in rows]
