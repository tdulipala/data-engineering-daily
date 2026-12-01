# Lifeline Ledger

**A disaster food-access continuity desk: identify which food retailers need a status check, and show the evidence behind every flag.**

Built for a local food-access planner or community organization. The first vertical is SNAP-authorized food retailers, not every essential service. A San Diego County capture was validated locally; new state/county captures can be built with the same pipeline. Generated datasets are not committed to this repository.

> A weather-area match is an **exposure flag**, not a closure, damage assessment, inventory claim, safe route, or operating-status confirmation. All source-derived operating statuses remain **Unverified**. This is a portfolio prototype for planning and review, not an emergency dispatch system.

## The useful workflow

1. Open a geographically scoped official-data snapshot.
2. Filter the verification queue by hazard severity or retailer name/location.
3. Inspect a store's exact evidence: which NWS alert, when it was retrieved, whether the match used the alert polygon or a broader forecast zone, and which source could not be resolved.
4. Record a time-limited verification note on this device, or export the queue to CSV for a staff call/check-in process.
5. Capture again and inspect which source records changed. A record missing from a new snapshot means **not observed**, not automatically canceled or closed.

The browser demonstration reads a captured dataset. It does not refresh by itself. User-entered notes are stored only in that browser, never in the public dataset or shared across a response team.

## Why this is a data engineering project

This is not a map fed by hardcoded counts. The pipeline has:

- **Two official-source connectors:** USDA SNAP retailer locations and NWS active alerts, plus NWS forecast-zone geometry.
- **Verified extraction:** bounded retries/timeouts, pagination, duplicate-business-key checks, expected record counts, and an ArcGIS edit-version check before/after extraction.
- **Immutable raw evidence:** each HTTP response is content-addressed by SHA-256; a manifest records endpoint, retrieval time, byte count, and hash.
- **A versioned DuckDB warehouse:** source provenance, ingestion runs, entity versions, run membership, data quality issues, and exposure observations.
- **Deterministic replay:** the same capture and evaluation time produce the same run; failed or incomplete mandatory captures do not replace the existing dashboard snapshot.
- **Geospatial processing:** Shapely point-in-polygon matching, boundary inclusion, polygon holes, multipolygons, and official zone fallback. Missing spatial coverage stays visible.
- **Explainable analytics:** a reproducible facility-to-alert join, severity ordering, unknown coverage, and field-level change history.
- **An operational output:** searchable map/queue, evidence panels, browser-local notes, and formula-safe CSV export.

No LLM decides whether a store is open. No synthetic records are mixed into the captured public-data view.

## Run the offline demonstration

Python 3.11+ is recommended. From this project directory:

```sh
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements-dev.txt
python -m lifeline demo
python -m lifeline serve --directory demo-dist
```

Open **http://127.0.0.1:8786**. This first view uses explicitly labeled synthetic test data. Use the refresh command below to fetch actual government data and build dist/. Optional basemap tiles require network access; the queue and evidence remain usable without them.

## Fetch new official evidence

```sh
python -m lifeline refresh --state CA --county 'SAN DIEGO'
python -m lifeline serve
```

To cover a whole state, pass `--county ''`. For another county, use its uppercase USDA county name. Captures deliberately use a state-wide NWS alert feed so county-border and forecast-zone alerts are retained; retailers are limited to the selected county.

The fetcher identifies itself with a User-Agent, uses at most three zone requests concurrently, and does not poll. Respect NWS caching and usage guidance; do not repeatedly refresh in a tight loop. If Python on macOS reports a missing CA bundle, install your Python distribution's certificate bundle. Do not disable TLS verification.

```sh
# Capture only, then replay without network:
python -m lifeline capture --state CA --county 'SAN DIEGO'
python -m lifeline build --input data/capture.json --db data/ledger.duckdb --output dist
# Exact replay should not create another run:
python -m lifeline build --input data/capture.json --db data/ledger.duckdb --output dist
```

Raw data, database files, and retrieval manifests are local and ignored by Git. The generated `dist/snapshot.json` and exported queue are shareable results; they are not included in Git. Keep organization contact notes and any sensitive operational records out of published snapshots.

The local validation used a November 30, 2026 public capture. Generate your own capture with the command above; source data may have changed. The included capture manifest documents the validation evidence. `PIPELINE_VERSION` participates in the run identity.

## Offline correctness demonstration

```sh
python -m pytest -q
python -m lifeline demo
python -m lifeline serve --directory demo-dist --port 8766
```

The demo uses clearly labeled synthetic fixtures and a fixed evaluation time. It does not require the source APIs to be available. Tests cover source extraction failures and geospatial/history/transaction invariants; see the test names for exact guarantees.

## Architecture

```mermaid
flowchart LR
  A[USDA SNAP ArcGIS] --> B[Validated capture + SHA-256 raw store]
  C[NWS active alerts] --> B
  D[NWS official zone geometry] --> B
  B --> E[DuckDB immutable versions and run membership]
  E --> F[Shapely spatial matching]
  F --> G[Exposure and data-quality evidence]
  E --> H[Changes since previous same-scope snapshot]
  G --> I[Static review desk + CSV worklist]
  H --> I
```

The warehouse is local and single-writer. The public demo is a static analytical artifact, not a hosted Python service. There are no paid cloud services, hidden API keys, unattended refresh jobs, or external messaging integrations required.

## Data and attribution

- [NWS API documentation](https://www.weather.gov/documentation/services-web-api): official alerts and zone geometries. NWS describes the API data as open and free to use. Alert feed endpoints retain only a limited recent history; captured raw evidence is necessary for reproducibility.
- [USDA SNAP Retailer Locator](https://www.fns.usda.gov/snap/retailer-locator): retailer names, addresses, categories, and coordinates. [Official ArcGIS item](https://www.arcgis.com/home/item.html?id=8b260f9a10b0459aa441ad8588c2251c), [feature layer](https://services1.arcgis.com/RLQu0rK7h4kbsBq5/arcgis/rest/services/snap_retailer_location_data/FeatureServer/0). Registry authorization and a stored coordinate do not establish present opening hours, stock, accessibility, or SNAP transaction availability.
- OpenStreetMap contributors provide the optional basemap. Map display attribution is retained; tiles are not downloaded in bulk.

Source timestamps and endpoint links are visible inside the product. The sources are not affiliated with or endorsing this project.

## Deliberate limits

- Food retail is the first essential-service category. Hospitals, shelter capacity, pharmacies, power restoration, and road routing are not implemented.
- Priority is an explicit ordering by the source's hazard severity, not a probability of damage, measure of human need, or validated emergency prioritization model.
- Forecast-zone matches are broader than hazard polygons. Store coordinates may be wrong or stale. Spatial exposure alone must not determine whether to travel.
- Snapshot differences are observations, not authoritative lifecycle events. An empty complete feed differs from a failed or partial request.
- A missing zone creates incomplete spatial coverage. A store with no match is not certified unaffected.
- Local verification notes are a personal work aid, not a shared case-management system or authenticated official reporting channel.
- This implementation has not been piloted with a response organization. Usefulness is a product hypothesis to test, not a claim of lives saved or deployed emergency operations.

## Next steps that would improve actual usefulness

1. Pilot with one food bank or community organization; observe whether the exported worklist changes their verification workflow.
2. Add a trusted facility-status feed or authenticated shared check-in workflow with provenance and expiration.
3. Add a second essential-service registry with explicit licensing, stable IDs, and quality checks.
4. Add scheduled capture only with a clear freshness target, failure alerting, and an owner responsible for operations.

Read [the product research and design decisions](docs/PRODUCT_RESEARCH.md), [interview and ownership exercises](docs/OWNERSHIP.md), and the SQL schema. This implementation was developed with AI assistance; understanding and extending its tradeoffs is part of making it your portfolio work.
