import itertools
import json
import unittest

from cdc_lab.pipeline import connect, ingest, report
from cdc_lab.sample import event, sample_lines


def lines(*events):
    return [json.dumps(value) for value in events]


class PipelineIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.db = connect(":memory:")

    def tearDown(self):
        self.db.close()

    def state(self, order_id="order"):
        row = self.db.execute("SELECT * FROM order_state WHERE order_id = ?", (order_id,)).fetchone()
        return dict(row) if row else None

    def test_demo_expected_counts_and_currency_separation(self):
        counts = ingest(self.db, sample_lines())
        self.assertEqual(counts, dict(processed=13, applied=6, stale=2, duplicates=1, quarantined=4))
        summary = report(self.db)
        self.assertEqual(summary["counts"], dict(events=8, order_state=4, current_orders=2, quarantine=4, batch_audit=1))
        self.assertEqual(summary["daily_order_value"], [
            dict(order_date="2026-01-01", currency="EUR", order_count=1, amount_cents=4000),
            dict(order_date="2026-01-01", currency="USD", order_count=1, amount_cents=9000),
        ])

    def test_full_batch_replay_changes_only_batch_audit(self):
        ingest(self.db, sample_lines())
        before = report(self.db)
        counts = ingest(self.db, sample_lines())
        self.assertEqual(counts, dict(processed=13, applied=0, stale=0, duplicates=9, quarantined=4))
        after = report(self.db)
        before["counts"]["batch_audit"] += 1
        self.assertEqual(after, before)

    def test_reordered_json_is_same_event(self):
        first = event("one", "order", 1)
        ingest(self.db, lines(first))
        reordered = dict(reversed(list(first.items())))
        self.assertEqual(ingest(self.db, [json.dumps(reordered, indent=2)])["duplicates"], 1)

    def test_every_arrival_order_converges_on_highest_sequence(self):
        values = [event("one", "order", 1, 100), event("two", "order", 2, 200), event("three", "order", 3, 300)]
        for ordering in itertools.permutations(values):
            with self.subTest(order=[x["sequence"] for x in ordering]):
                db = connect(":memory:")
                ingest(db, lines(*ordering))
                row = db.execute("SELECT sequence, amount_cents FROM order_state").fetchone()
                self.assertEqual(tuple(row), (3, 300))
                self.assertEqual(db.execute("SELECT COUNT(*) FROM events").fetchone()[0], 3)
                db.close()

    def test_tombstone_before_insert_blocks_resurrection(self):
        ingest(self.db, lines(event("delete", "order", 4, operation="delete"), event("late", "order", 2)))
        self.assertEqual(self.state()["deleted"], 1)
        self.assertEqual(self.state()["sequence"], 4)
        self.assertEqual(report(self.db)["counts"]["current_orders"], 0)

    def test_newer_upsert_can_explicitly_reactivate_order(self):
        ingest(self.db, lines(event("delete", "order", 4, operation="delete"), event("new", "order", 5, 500)))
        self.assertEqual(self.state()["deleted"], 0)
        self.assertEqual(self.state()["amount_cents"], 500)

    def test_event_id_conflict_does_not_mutate_state(self):
        ingest(self.db, lines(event("one", "order", 1, 100)))
        before = self.state()
        self.assertEqual(ingest(self.db, lines(event("one", "order", 1, 900)))["quarantined"], 1)
        self.assertEqual(self.state(), before)

    def test_sequence_conflict_does_not_mutate_state(self):
        ingest(self.db, lines(event("one", "order", 1, 100)))
        before = self.state()
        self.assertEqual(ingest(self.db, lines(event("two", "order", 1, 200)))["quarantined"], 1)
        self.assertEqual(self.state(), before)

    def test_malformed_records_quarantine_without_stopping_good_records(self):
        bad_bool = event("bool", "b", True)
        bad_date = event("date", "d", 1)
        bad_date["payload"]["order_date"] = "2026-02-30"
        missing_timezone = event("time", "t", 1)
        missing_timezone["event_time"] = "2026-01-01T12:00:00"
        unknown_field = event("extra", "x", 1)
        unknown_field["undocumented"] = "schema drift"
        records = ["{broken", '[]', '{"a":1,"a":2}'] + lines(
            bad_bool, bad_date, missing_timezone, unknown_field,
            event("negative", "n", 1, -1), event("too-large", "l", 1, 2**64),
            event("valid", "order", 1),
        )
        self.assertEqual(ingest(self.db, records)["quarantined"], 9)
        self.assertEqual(report(self.db)["counts"]["current_orders"], 1)

    def test_failure_rolls_back_state_events_quarantine_and_audit(self):
        ingest(self.db, lines(event("initial", "order", 1, 100)))
        before = report(self.db)
        state_before = self.state()
        with self.assertRaisesRegex(RuntimeError, "simulated failure"):
            ingest(self.db, lines(event("update", "order", 2, 200)) + ["bad"], fail_after=2)
        self.assertEqual(report(self.db), before)
        self.assertEqual(self.state(), state_before)
        # Retrying the identical batch after failure commits normally.
        counts = ingest(self.db, lines(event("update", "order", 2, 200)) + ["bad"])
        self.assertEqual((counts["applied"], counts["quarantined"]), (1, 1))

    def test_invalid_unicode_is_quarantined_without_losing_good_records(self):
        invalid = event("bad-unicode", "bad-order", 1)
        invalid["payload"]["customer_id"] = "\ud800"
        duplicate_invalid_key = '{"\\ud800": 1, "\\ud800": 2}'
        counts = ingest(self.db, lines(event("valid", "order", 1), invalid) + [duplicate_invalid_key])
        self.assertEqual((counts["applied"], counts["quarantined"]), (1, 2))
        self.assertEqual(report(self.db)["counts"]["current_orders"], 1)

    def test_source_read_failure_rolls_back_earlier_records(self):
        def failing_source():
            yield json.dumps(event("one", "order", 1))
            raise OSError("simulated source read failure")
        with self.assertRaises(OSError):
            ingest(self.db, failing_source())
        self.assertEqual(report(self.db)["counts"], dict(events=0, order_state=0, current_orders=0, quarantine=0, batch_audit=0))

    def test_delete_removes_order_from_daily_mart(self):
        ingest(self.db, lines(event("one", "order", 1, 100)))
        self.assertEqual(report(self.db)["daily_order_value"][0]["amount_cents"], 100)
        ingest(self.db, lines(event("two", "order", 2, operation="delete")))
        self.assertEqual(report(self.db)["daily_order_value"], [])

    def test_audit_reconciles_processed_records(self):
        ingest(self.db, sample_lines(), source="test-fixture")
        row = self.db.execute("SELECT * FROM batch_audit").fetchone()
        self.assertEqual(row["source"], "test-fixture")
        self.assertEqual(row["processed"], sum(row[key] for key in ("applied", "stale", "duplicates", "quarantined")))


if __name__ == "__main__":
    unittest.main()
