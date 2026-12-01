"""Behavioral tests, intentionally independent of live government availability."""
import copy
import json
from pathlib import Path

import duckdb
import pytest

from lifeline.pipeline import build, digest
import lifeline.pipeline as pipeline

FIXTURE = Path(__file__).resolve().parents[1] / "fixtures" / "demo_bundle.json"


@pytest.fixture
def bundle():
    return json.loads(FIXTURE.read_text())


@pytest.fixture
def db(tmp_path):
    return str(tmp_path / "history.duckdb")


def reconcile_sources(bundle):
    for source, key in zip(bundle["sources"], ["alerts", "retailers"]):
        source["record_count"] = len(bundle[key])
        source["sha256"] = digest(bundle[key])
    return bundle


def by_id(result):
    return {f["id"]: f for f in result["facilities"]}


def sql_count(db, table):
    with duckdb.connect(db) as conn:
        return conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]


def test_polygon_boundary_hole_and_multipolygon(bundle, db):
    result = build(bundle, db)
    items = by_id(result)
    assert items["inside"]["exposures"]
    assert items["boundary"]["exposures"]
    assert not items["hole"]["exposures"]
    assert items["island"]["exposures"]
    assert not items["outside"]["exposures"]
    assert result["metrics"]["exposed_retailers"] == 4
    assert result["metrics"]["exposure_pairs"] == 4
    assert all(x["operating_status"] == "Unverified" for x in items.values())


def test_zone_fallback_with_partial_coverage_is_explicit(bundle, db):
    bundle["alerts"][1]["properties"]["affectedZones"].append("https://api.weather.gov/zones/forecast/CAZ999")
    reconcile_sources(bundle)
    result = build(bundle, db)
    alert = next(a for a in result["alerts"] if a["id"] == "synthetic-zone-watch")
    assert alert["match_basis"] == "zone_geometry"
    assert alert["unresolved_zone_count"] == 1
    assert alert["coverage_complete"] is False
    assert result["metrics"]["unresolved_alerts"] == 1
    assert by_id(result)["zone"]["exposures"][0]["match_basis"] == "zone_geometry"


def test_missing_geometry_never_claims_coverage(bundle, db):
    bundle["zones"] = {}
    bundle["alerts"][0]["geometry"] = None
    reconcile_sources(bundle)
    result = build(bundle, db)
    assert result["metrics"]["exposed_retailers"] == 0
    assert result["metrics"]["unresolved_alerts"] == 2
    assert result["metrics"]["quality_issues"] >= 2
    assert all(a["match_basis"] == "unresolved" for a in result["alerts"])


def test_expired_future_effective_test_cancel_excluded_but_future_onset_retained(bundle, db):
    base = bundle["alerts"][0]
    for identity, changes in [
        ("expired", {"expires":"2026-11-30T11:00:00Z","effective":"2026-11-30T09:00:00Z"}),
        ("future", {"effective":"2026-12-01T10:00:00Z","expires":"2026-12-01T18:00:00Z"}),
        ("test", {"status":"Test"}),
        ("cancel", {"messageType":"Cancel"}),
        ("ended", {"ends":"2026-11-30T11:00:00Z"}),
    ]:
        item = copy.deepcopy(base)
        item["properties"].update(changes, id=identity)
        bundle["alerts"].append(item)
    bundle["alerts"][0]["properties"]["onset"] = "2026-12-01T12:00:00Z"
    reconcile_sources(bundle)
    result = build(bundle, db)
    assert {a["id"] for a in result["alerts"]} == {"synthetic-flood-warning", "synthetic-zone-watch"}
    assert next(a for a in result["alerts"] if a["id"] == "synthetic-flood-warning")["onset"] == "2026-12-01T12:00:00Z"


def test_invalid_coordinates_are_quarantined(bundle, db):
    for value in [None, True, 91, "missing"]:
        item = copy.deepcopy(bundle["retailers"][0])
        item.update(id="bad-"+str(value),lat=value)
        bundle["retailers"].append(item)
    reconcile_sources(bundle)
    result = build(bundle, db)
    assert result["metrics"]["retailers"] == 6
    assert len([q for q in result["quality"] if q["code"] == "invalid_retailer"]) == 4


def test_rerun_is_idempotent_and_returns_original_generated_timestamp(bundle, db):
    first = build(bundle, db)
    again = build(bundle, db)
    assert again == first
    assert sql_count(db,"ingestion_runs") == 1
    assert sql_count(db,"exposures") == 4
    assert sql_count(db,"retailer_versions") == 6


def test_later_capture_reuses_unchanged_versions(bundle, db):
    first = build(bundle, db)
    bundle["captured_at"] = "2026-11-30T13:00:00Z"
    second = build(bundle, db)
    assert first["run_id"] != second["run_id"]
    assert second["changes"]["previous_run_id"] == first["run_id"]
    assert second["changes"]["retailers_changed"] == 0
    assert sql_count(db,"retailer_versions") == 6
    assert sql_count(db,"run_entities") == 16


def test_history_has_field_changes_and_not_observed_not_closures(bundle, db):
    build(bundle, db)
    bundle["captured_at"] = "2026-11-30T13:00:00Z"
    bundle["retailers"][0]["name"] = "Changed synthetic name"
    removed_id = bundle["retailers"].pop()["id"]
    bundle["alerts"][0]["properties"]["headline"] = "Updated synthetic headline"
    reconcile_sources(bundle)
    result = build(bundle, db)
    assert result["changes"]["retailers_changed"] == 1
    assert result["changes"]["retailers_removed"] == 1
    assert result["changes"]["alerts_changed"] == 1
    missing = next(h for h in result["history"] if h["entity_id"] == removed_id)
    assert missing["change"] == "not_observed"
    changes = next(h for h in result["history"] if h["entity_id"] == "inside")
    assert changes["fields"] == [{"field":"name","before":"Synthetic Harbor Market","after":"Changed synthetic name"}]
    assert sql_count(db,"retailer_versions") == 7


def test_different_scope_does_not_compare(bundle, db):
    build(bundle, db)
    bundle["captured_at"] = "2026-11-30T13:00:00Z"
    bundle["scope"]["county"] = "OTHER"
    for r in bundle["retailers"]:
        r["county"] = "OTHER"
    reconcile_sources(bundle)
    result = build(bundle, db)
    assert result["changes"]["previous_run_id"] is None
    assert not result["history"]


def test_backfill_uses_preceding_capture_not_last_execution(bundle, db):
    first = build(bundle, db)
    later = copy.deepcopy(bundle)
    later["captured_at"] = "2026-11-30T15:00:00Z"
    build(later, db)
    middle = copy.deepcopy(bundle)
    middle["captured_at"] = "2026-11-30T13:00:00Z"
    result = build(middle, db)
    assert result["changes"]["previous_run_id"] == first["run_id"]


@pytest.mark.parametrize("mutation", ["incomplete","count","schema","missing_source"])
def test_source_failures_do_not_mutate_existing_history(bundle, db, mutation):
    first = build(bundle, db)
    if mutation == "incomplete": bundle["sources"][0]["complete"] = False
    if mutation == "count": bundle["sources"][0]["record_count"] += 1
    if mutation == "schema": bundle["schema_version"] = 2
    if mutation == "missing_source": bundle["sources"].pop()
    with pytest.raises(ValueError):
        build(bundle, db)
    assert sql_count(db,"ingestion_runs") == 1
    with duckdb.connect(db) as conn:
        assert json.loads(conn.execute("SELECT output_json FROM ingestion_runs").fetchone()[0]) == first


def test_all_writes_roll_back_after_persist_failure(bundle, db, monkeypatch):
    original = pipeline._persist
    def crash(conn, output, records):
        original(conn, output, records)
        raise RuntimeError("injected disk/publication failure")
    monkeypatch.setattr(pipeline, "_persist", crash)
    with pytest.raises(RuntimeError):
        build(bundle, db)
    for table in ["ingestion_runs","source_snapshots","alert_versions","retailer_versions","run_entities","quality_issues","exposures"]:
        assert sql_count(db,table) == 0
    monkeypatch.setattr(pipeline,"_persist",original)
    assert build(bundle,db)["metrics"]["exposure_pairs"] == 4


def test_duplicate_and_conflicting_ids_are_deterministic(bundle, db):
    bundle["retailers"].append(copy.deepcopy(bundle["retailers"][0]))
    conflict = copy.deepcopy(bundle["retailers"][1])
    conflict["name"] = "Conflicting name"
    bundle["retailers"].append(conflict)
    reconcile_sources(bundle)
    result = build(bundle, db)
    assert "inside" in by_id(result)
    assert "boundary" not in by_id(result)
    assert {q["code"] for q in result["quality"]} >= {"duplicate_id","conflicting_id"}
    reverse = copy.deepcopy(bundle)
    reverse["retailers"].reverse()
    reconcile_sources(reverse)
    assert by_id(build(reverse, ":memory:")) == by_id(result)


def test_priority_is_highest_severity_and_pairs_are_unique(bundle, db):
    another = copy.deepcopy(bundle["alerts"][0])
    another["properties"].update(id="extreme",severity="Extreme")
    bundle["alerts"].extend([another,copy.deepcopy(another)])
    reconcile_sources(bundle)
    result = build(bundle,db)
    facility = by_id(result)["inside"]
    assert facility["priority"] == "Extreme"
    assert len(facility["exposures"]) == 2
    assert result["metrics"]["exposure_pairs"] == 7


def test_invalid_polygon_falls_back_with_quality_issue(bundle, db):
    bundle["alerts"][1]["geometry"] = {"type":"Polygon","coordinates":[[[-117,32],[-116,33],[-117,33],[-116,32],[-117,32]]]}
    reconcile_sources(bundle)
    result = build(bundle,db)
    alert = next(a for a in result["alerts"] if a["id"] == "synthetic-zone-watch")
    assert alert["match_basis"] == "zone_geometry"
    assert any(q["code"]=="invalid_alert_geometry" for q in result["quality"])


def test_missing_timezone_is_quarantined_not_silently_local(bundle, db):
    bundle["alerts"][0]["properties"]["expires"] = "2026-12-02T12:00:00"
    reconcile_sources(bundle)
    result = build(bundle,db)
    assert result["metrics"]["active_alerts"] == 1
    assert any(q["code"]=="invalid_alert_time" for q in result["quality"])


def test_fixture_mode_and_source_provenance_survive(bundle, db):
    result = build(bundle,db)
    assert result["mode"] == "synthetic_fixture"
    assert result["sources"] == bundle["sources"]
    assert result["as_of"] == bundle["captured_at"]
    assert sql_count(db,"source_snapshots") == 2


def test_tampered_content_digest_rejected_without_mutation(bundle, db):
    first = build(bundle, db)
    bundle["retailers"][0]["name"] = "Untracked modification"
    with pytest.raises(ValueError, match="content digest mismatch"):
        build(bundle, db)
    assert sql_count(db, "ingestion_runs") == 1
    with duckdb.connect(db) as conn:
        assert json.loads(conn.execute("SELECT output_json FROM ingestion_runs").fetchone()[0]) == first

def test_city_formatting_normalizes_without_guessing_bad_source_values(bundle, db):
    bundle['retailers'][0]['city'] = ' san   diego  '
    bundle['retailers'][1]['city'] = '92026'
    reconcile_sources(bundle)
    result = build(bundle, db)
    records = by_id(result)
    assert records[bundle['retailers'][0]['id']]['city'] == 'SAN DIEGO'
    assert records[bundle['retailers'][1]['id']]['city'] == '92026'
    assert any(i['code'] == 'suspicious_city' for i in result['quality'])
