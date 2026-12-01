-- Immutable observations: no UPDATE or DELETE is used by the pipeline.
CREATE TABLE IF NOT EXISTS ingestion_runs (
 run_id VARCHAR PRIMARY KEY, scope_key VARCHAR NOT NULL,
 captured_at TIMESTAMPTZ NOT NULL, as_of TIMESTAMPTZ NOT NULL,
 recorded_at TIMESTAMPTZ DEFAULT current_timestamp,
 previous_run_id VARCHAR, output_json VARCHAR NOT NULL
);
CREATE TABLE IF NOT EXISTS source_snapshots (
 run_id VARCHAR NOT NULL, source_name VARCHAR NOT NULL,
 source_url VARCHAR NOT NULL, retrieved_at TIMESTAMPTZ NOT NULL,
 content_sha256 VARCHAR NOT NULL, metadata_json VARCHAR NOT NULL,
 PRIMARY KEY (run_id, source_name)
);
CREATE TABLE IF NOT EXISTS alert_versions (
 entity_id VARCHAR NOT NULL, content_hash VARCHAR NOT NULL,
 payload_json VARCHAR NOT NULL, first_observed_at TIMESTAMPTZ NOT NULL,
 PRIMARY KEY (entity_id, content_hash)
);
CREATE TABLE IF NOT EXISTS retailer_versions (
 entity_id VARCHAR NOT NULL, content_hash VARCHAR NOT NULL,
 payload_json VARCHAR NOT NULL, first_observed_at TIMESTAMPTZ NOT NULL,
 PRIMARY KEY (entity_id, content_hash)
);
CREATE TABLE IF NOT EXISTS run_entities (
 run_id VARCHAR NOT NULL, entity_type VARCHAR NOT NULL,
 entity_id VARCHAR NOT NULL, content_hash VARCHAR NOT NULL,
 PRIMARY KEY (run_id, entity_type, entity_id)
);
CREATE TABLE IF NOT EXISTS quality_issues (
 run_id VARCHAR NOT NULL, issue_index INTEGER NOT NULL,
 source VARCHAR NOT NULL, code VARCHAR NOT NULL, message VARCHAR NOT NULL,
 PRIMARY KEY (run_id, issue_index)
);
CREATE TABLE IF NOT EXISTS exposures (
 run_id VARCHAR NOT NULL, retailer_id VARCHAR NOT NULL,
 alert_id VARCHAR NOT NULL, severity VARCHAR NOT NULL,
 match_basis VARCHAR NOT NULL, source_url VARCHAR NOT NULL,
 PRIMARY KEY (run_id, retailer_id, alert_id)
);
CREATE VIEW IF NOT EXISTS run_summary AS
SELECT r.run_id, r.scope_key, r.captured_at, r.as_of,
 (SELECT count(*) FROM exposures e WHERE e.run_id=r.run_id) AS exposure_pairs,
 (SELECT count(DISTINCT retailer_id) FROM exposures e WHERE e.run_id=r.run_id) AS exposed_retailers,
 (SELECT count(*) FROM quality_issues q WHERE q.run_id=r.run_id) AS quality_issue_count
FROM ingestion_runs r;
