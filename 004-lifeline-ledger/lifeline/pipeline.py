"""Immutable source observations and explainable geographic exposure matching.

The result is an analyst verification queue, never an assertion that a store is
open, closed, stocked, safe, or reachable. All spatial findings are as-of a
captured snapshot. Source and entity history remain queryable in DuckDB.
"""
from __future__ import annotations

import hashlib
import json
import math
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import quote, urlparse

import duckdb
from shapely.errors import GEOSException
from shapely.geometry import Point, mapping, shape
from shapely.ops import unary_union
from shapely.strtree import STRtree

# Bump whenever normalization, eligibility, matching, or history semantics change.
PIPELINE_VERSION = "1.0.1"
SCHEMA = Path(__file__).resolve().parent.parent / "sql" / "schema.sql"
SEVERITY = {"Extreme": 0, "Severe": 1, "Moderate": 2, "Minor": 3, "Unknown": 4}


def canonical(value: object) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True, allow_nan=False)


def digest(value: object) -> str:
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def instant(value: str) -> datetime:
    if not isinstance(value, str):
        raise ValueError("timestamp must be an ISO string with timezone")
    result = datetime.fromisoformat(value.replace("Z", "+00:00"))
    if result.tzinfo is None:
        raise ValueError("timestamp must have a timezone")
    return result.astimezone(timezone.utc)


def iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")


def _issue(quality: list, source: str, code: str, message: str) -> None:
    quality.append({"source": source, "code": code, "message": message})


def _source_url(feature: dict, identity: str) -> str:
    for value in (feature.get("id"), feature.get("properties", {}).get("id")):
        if isinstance(value, str):
            parts = urlparse(value)
            if parts.scheme == "https" and parts.netloc == "api.weather.gov" and parts.path.startswith("/alerts/"):
                return value
    return "https://api.weather.gov/alerts/" + quote(identity, safe="")


def _polygon(value: object):
    geom = shape(value)
    if geom.geom_type not in ("Polygon", "MultiPolygon") or geom.is_empty or not geom.is_valid:
        raise ValueError("expected a nonempty valid Polygon or MultiPolygon")
    x0, y0, x1, y1 = geom.bounds
    if not all(math.isfinite(v) for v in geom.bounds) or not (-180 <= x0 <= x1 <= 180 and -90 <= y0 <= y1 <= 90):
        raise ValueError("geometry outside longitude/latitude bounds")
    return geom


def _unique(records: list, kind: str, identify, quality: list) -> list:
    """Quarantine conflicting IDs entirely, independent of arrival order."""
    found, conflicts = {}, set()
    for record in records:
        try:
            identity = identify(record)
            if identity is None or isinstance(identity, bool) or not str(identity).strip():
                raise ValueError("missing ID")
            identity = str(identity)
            content = canonical(record)
        except (ValueError, TypeError, AttributeError) as exc:
            _issue(quality, kind, "invalid_record", str(exc))
            continue
        if identity in found:
            if found[identity][0] != content:
                conflicts.add(identity)
            else:
                _issue(quality, kind, "duplicate_id", f"Exact repeated ID {identity} was deduplicated")
        else:
            found[identity] = (content, record)
    for identity in sorted(conflicts):
        _issue(quality, kind, "conflicting_id", f"Conflicting records for {identity}; all versions excluded from this run")
    return [found[key][1] for key in sorted(found) if key not in conflicts]


def _retailers(bundle: dict, quality: list) -> list:
    result = []
    for raw in _unique(bundle["retailers"], "usda_snap", lambda r: r.get("id"), quality):
        identity = str(raw["id"])
        try:
            lat, lon = raw.get("lat"), raw.get("lon")
            if isinstance(lat, bool) or isinstance(lon, bool):
                raise ValueError("boolean coordinate")
            lat, lon = float(lat), float(lon)
            if not math.isfinite(lat) or not math.isfinite(lon) or not (-90 <= lat <= 90 and -180 <= lon <= 180):
                raise ValueError("coordinate outside WGS84 range")
            if lat == 0 and lon == 0:
                raise ValueError("zero/zero coordinate is not a supported US retailer location")
            if not isinstance(raw.get("name"), str) or not raw["name"].strip():
                raise ValueError("missing retailer name")
            state = str(raw.get("state", "")).upper()
            if state != bundle["scope"]["state"]:
                raise ValueError("retailer outside requested state")
            county = str(raw.get("county", ""))
            if bundle["scope"].get("county") and county.upper() != bundle["scope"]["county"]:
                raise ValueError("retailer outside requested county")
        except (ValueError, TypeError) as exc:
            _issue(quality, "usda_snap", "invalid_retailer", f"{identity}: {exc}")
            continue
        fields = {key: str(raw.get(key) or "").strip() for key in ("address", "city", "county", "state", "zip", "type")}
        for key in ("city", "county", "state"):
            fields[key] = " ".join(fields[key].split()).upper()
        if not fields["city"] or fields["city"].isdigit():
            _issue(quality, "usda_snap", "suspicious_city", f"{identity}: city value {fields['city']!r} needs source verification; location retained using coordinates")
        result.append({"id": identity, "name": raw["name"].strip(), **fields, "lat": lat, "lon": lon})
    return result


def _alerts(bundle: dict, at: datetime, quality: list) -> tuple[list, dict]:
    result, geometries = [], {}
    records = _unique(bundle["alerts"], "nws_alerts", lambda f: f.get("properties", {}).get("id") or f.get("id"), quality)
    for feature in records:
        prop = feature.get("properties", {})
        identity = str(prop.get("id") or feature.get("id"))
        if prop.get("status") != "Actual" or prop.get("messageType") == "Cancel":
            continue
        try:
            effective = instant(prop.get("effective") or prop.get("sent"))
            expires = instant(prop.get("expires"))
            if expires <= effective:
                raise ValueError("expires must follow effective")
            ends = instant(prop["ends"]) if prop.get("ends") else expires
            if effective > at or min(expires, ends) <= at:
                continue
        except (ValueError, TypeError) as exc:
            _issue(quality, "nws_alerts", "invalid_alert_time", f"{identity}: {exc}")
            continue
        geometry, basis, unresolved = None, "unresolved", 0
        zones_used = []
        if feature.get("geometry") is not None:
            try:
                geometry = _polygon(feature["geometry"])
                basis = "alert_polygon"
            except (ValueError, TypeError, KeyError, IndexError, GEOSException) as exc:
                _issue(quality, "nws_alerts", "invalid_alert_geometry", f"{identity}: {exc}")
        if geometry is None:
            polygons = []
            zone_urls = prop.get("affectedZones") or []
            if not isinstance(zone_urls, list):
                zone_urls = []
            for url in sorted(set(str(u) for u in zone_urls)):
                try:
                    feature_zone = bundle.get("zones", {}).get(url)
                    if not feature_zone:
                        raise ValueError("zone was not retrieved")
                    polygons.append(_polygon(feature_zone.get("geometry")))
                    zones_used.append(url)
                except (ValueError, TypeError, KeyError, AttributeError, IndexError, GEOSException) as exc:
                    unresolved += 1
                    _issue(quality, "nws_zones", "unresolved_zone", f"{identity} / {url}: {exc}")
            if polygons:
                geometry = unary_union(polygons)
                basis = "zone_geometry"
            elif not zone_urls:
                _issue(quality, "nws_alerts", "no_geographic_coverage", f"{identity}: no usable polygon or affected zone")
        if geometry is not None:
            geometries[identity] = geometry
        severity = prop.get("severity")
        if severity not in SEVERITY:
            severity = "Unknown"
        result.append({"id": identity, "event": str(prop.get("event") or "Unspecified alert"),
                       "severity": severity, "headline": str(prop.get("headline") or ""),
                       "description": str(prop.get("description") or ""), "instruction": str(prop.get("instruction") or ""),
                       "effective": iso(effective), "expires": iso(min(expires, ends)),
                       "onset": prop.get("onset"), "sent": prop.get("sent"),
                       "source_url": _source_url(feature, identity),
                       "geometry": mapping(geometry) if geometry is not None else None,
                       "match_basis": basis, "unresolved_zone_count": unresolved,
                       "zone_urls": zones_used, "coverage_complete": geometry is not None and unresolved == 0})
    result.sort(key=lambda a: (SEVERITY[a["severity"]], a["event"], a["id"]))
    return result, geometries


def _validate_bundle(bundle: dict, at: str | None) -> tuple[datetime, datetime]:
    if not isinstance(bundle, dict) or bundle.get("schema_version") != 1:
        raise ValueError("unsupported bundle schema_version")
    captured = instant(bundle.get("captured_at"))
    evaluated = instant(at) if at else captured
    scope = bundle.get("scope")
    if not isinstance(scope, dict) or not isinstance(scope.get("state"), str) or len(scope["state"]) != 2:
        raise ValueError("scope must include a two-letter state")
    if scope["state"] != scope["state"].upper() or (scope.get("county") and scope["county"] != scope["county"].upper()):
        raise ValueError("scope state and county must be uppercase")
    if not isinstance(bundle.get("alerts"), list) or not isinstance(bundle.get("retailers"), list):
        raise ValueError("alerts and retailers must be arrays")
    sources = bundle.get("sources", [])
    if not isinstance(sources, list) or not all(isinstance(s, dict) for s in sources):
        raise ValueError("sources must be an array of source objects")
    names = [s.get("name") for s in sources if isinstance(s, dict)]
    if len(names) != len(set(names)):
        raise ValueError("duplicate source names")
    for name, data_key in (("nws_alerts", "alerts"), ("usda_snap", "retailers")):
        matches = [s for s in sources if s.get("name") == name]
        if len(matches) != 1 or matches[0].get("complete") is not True:
            raise ValueError(f"{name} must be a complete source snapshot")
        source = matches[0]
        if type(source.get("record_count")) is not int or source["record_count"] != len(bundle[data_key]):
            raise ValueError(f"{name} source record_count mismatch")
        instant(source.get("retrieved_at"))
        if not isinstance(source.get("sha256"), str) or len(source["sha256"]) != 64 or any(c not in "0123456789abcdef" for c in source["sha256"]):
            raise ValueError(f"{name} requires a SHA-256 provenance digest")
        if source["sha256"] != digest(bundle[data_key]):
            raise ValueError(f"{name} source content digest mismatch")
        if not isinstance(source.get("url"), str) or not source["url"].startswith("https://"):
            raise ValueError(f"{name} requires an HTTPS source URL")
    return captured, evaluated


def _history(current: dict, previous: dict | None) -> tuple[dict, list]:
    changes = {"previous_run_id": previous["run_id"] if previous else None}
    history = []
    for kind, key, plural in (("alert", "alerts", "alerts"), ("retailer", "facilities", "retailers")):
        old = {x["id"]: x for x in previous[key]} if previous else {}
        new = {x["id"]: x for x in current[key]}
        # Exposure changes are separate observations; don't call them retailer-source edits.
        excluded = {"exposures", "priority", "operating_status"}
        old = {i: {k:v for k,v in x.items() if k not in excluded} for i,x in old.items()}
        new = {i: {k:v for k,v in x.items() if k not in excluded} for i,x in new.items()}
        added, removed, changed = sorted(new.keys()-old.keys()), sorted(old.keys()-new.keys()), []
        for identity in sorted(new.keys() & old.keys()):
            fields = [{"field": k, "before": old[identity].get(k), "after": new[identity].get(k)}
                      for k in sorted(old[identity].keys() | new[identity].keys())
                      if canonical(old[identity].get(k)) != canonical(new[identity].get(k))]
            if fields:
                changed.append(identity)
                history.append({"entity_type": kind, "entity_id": identity, "change": "changed", "fields": fields})
        # First capture is a baseline, not thousands of claimed new openings.
        if previous:
            history.extend({"entity_type":kind,"entity_id":i,"change":"added","fields":[]} for i in added)
            history.extend({"entity_type":kind,"entity_id":i,"change":"not_observed","fields":[]} for i in removed)
        for suffix, values in (("added", added), ("removed", removed), ("changed", changed)):
            changes[f"{plural}_{suffix}"] = len(values) if previous else 0
    return changes, history


def _persist(connection, output: dict, version_records: dict) -> None:
    """All writes are inside build's transaction; deliberately separate for failure tests."""
    run = output["run_id"]
    connection.execute("INSERT INTO ingestion_runs (run_id,scope_key,captured_at,as_of,previous_run_id,output_json) VALUES (?,?,?,?,?,?)",
                       [run, canonical(output["scope"]), output["captured_at"], output["as_of"], output["changes"]["previous_run_id"], canonical(output)])
    for source in output["sources"]:
        connection.execute("INSERT INTO source_snapshots VALUES (?,?,?,?,?,?)", [run, source["name"], source["url"], source["retrieved_at"], source["sha256"], canonical(source)])
    for kind, records in version_records.items():
        table = "alert_versions" if kind == "alert" else "retailer_versions"
        for record in records:
            content_hash = digest(record)
            connection.execute(f"INSERT INTO {table} VALUES (?,?,?,?) ON CONFLICT DO NOTHING", [record["id"], content_hash, canonical(record), output["captured_at"]])
            connection.execute("INSERT INTO run_entities VALUES (?,?,?,?)", [run, kind, record["id"], content_hash])
    for index, issue in enumerate(output["quality"]):
        connection.execute("INSERT INTO quality_issues VALUES (?,?,?,?,?)", [run,index,issue["source"],issue["code"],issue["message"]])
    rows = [(run,f["id"],e["alert_id"],e["severity"],e["match_basis"],e["source_url"]) for f in output["facilities"] for e in f["exposures"]]
    if rows:
        connection.executemany("INSERT INTO exposures VALUES (?,?,?,?,?,?)",rows)


def build(bundle: dict, db_path: str, as_of: str | None = None) -> dict:
    """Transform one complete capture, append immutable observations, return dashboard JSON.

    Exact reruns return their previously committed result. Backfills compare to
    the preceding captured snapshot of the SAME scope, not the most recently
    executed run. Existing run outputs are never retroactively rewritten.
    """
    captured, evaluated = _validate_bundle(bundle, as_of)
    run_id = digest({"bundle":bundle,"as_of":iso(evaluated),"pipeline_version":PIPELINE_VERSION})[:24]
    if db_path != ":memory:":
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    connection = duckdb.connect(db_path)
    try:
        connection.execute(SCHEMA.read_text())
        cached = connection.execute("SELECT output_json FROM ingestion_runs WHERE run_id=?", [run_id]).fetchone()
        if cached:
            return json.loads(cached[0])
        quality = []
        retailers = _retailers(bundle, quality)
        alerts, geometry = _alerts(bundle, evaluated, quality)
        source_versions = {"retailer":retailers, "alert":alerts}
        points = [Point(f["lon"],f["lat"]) for f in retailers]
        tree = STRtree(points) if points else None
        exposures = {r["id"]:[] for r in retailers}
        for alert in alerts:
            if tree is None or alert["id"] not in geometry:
                continue
            for index in tree.query(geometry[alert["id"]], predicate="covers"):
                exposures[retailers[int(index)]["id"]].append({"alert_id":alert["id"],"event":alert["event"],"severity":alert["severity"],"match_basis":alert["match_basis"],"source_url":alert["source_url"]})
        facilities = []
        for retailer in retailers:
            matches = exposures[retailer["id"]]
            matches.sort(key=lambda e:(SEVERITY[e["severity"]],e["alert_id"]))
            facilities.append({**retailer,"exposures":matches,"priority":matches[0]["severity"] if matches else "No spatial match","operating_status":"Unverified"})
        facilities.sort(key=lambda f:(SEVERITY.get(f["priority"],5),f["name"],f["id"]))
        previous_row = connection.execute("SELECT output_json FROM ingestion_runs WHERE scope_key=? AND captured_at<? ORDER BY captured_at DESC, recorded_at DESC, run_id DESC LIMIT 1",[canonical(bundle["scope"]),captured]).fetchone()
        previous = json.loads(previous_row[0]) if previous_row else None
        output = {"schema_version":1,"pipeline_version":PIPELINE_VERSION,"generated_at":iso(datetime.now(timezone.utc)),"captured_at":iso(captured),"as_of":iso(evaluated),
                  "mode":"synthetic_fixture" if bundle.get("mode")=="synthetic_fixture" else "captured_public_data",
                  "scope":bundle["scope"],"run_id":run_id,"sources":bundle["sources"],"alerts":alerts,"facilities":facilities,"quality":quality,
                  "metrics":{"retailers":len(facilities),"active_alerts":len(alerts),"exposed_retailers":sum(bool(f["exposures"]) for f in facilities),"exposure_pairs":sum(len(f["exposures"]) for f in facilities),"unresolved_alerts":sum(not a["coverage_complete"] for a in alerts),"quality_issues":len(quality)}}
        output["changes"],output["history"] = _history(output,previous)
        # JSON-normalize tuples and detach caller-owned source metadata.
        output = json.loads(canonical(output))
        connection.execute("BEGIN TRANSACTION")
        try:
            _persist(connection, output, source_versions)
            connection.execute("COMMIT")
        except BaseException:
            connection.execute("ROLLBACK")
            raise
        return output
    finally:
        connection.close()
