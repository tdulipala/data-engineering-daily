# Validation record

Validated December 1, 2026. This records software checks, not field deployment or emergency effectiveness.

- 28 Python tests passed locally on Python 3.11: source contracts/pagination, digest verification, invalid data, spatial boundaries/holes/multipolygons, zone gaps, event eligibility, immutable versions, replay, scope-specific history, rollback, and formula-safe CSV cells.
- Real official capture: November 30, 2026, 11:25 PM America/New_York. 2,288 SNAP retailers, 26 source alerts, 114 resolved zone geometries; 25 alerts eligible at the capture's evaluation time; 6,054 spatial pairs; no unresolved alert geometry.
- All 2,288 retailers matched the broad Flood Watch geography. This does not mean all stores were disrupted. The result is a verification worklist.
- One suspicious numeric city field is surfaced for source review; source spelling is not guessed. Capitalization and whitespace are normalized for filtering.
- The included real capture can be replayed offline. A second identical run returns the same committed output. Synthetic fixtures remain separately labeled.
- JavaScript syntax passed `node --check`.
- Browser checks passed: snapshot load, map, city filtering, retailer search, evidence drawer, source/freshness view, baseline history, note save/persistence/delete, and filtered CSV download. Downloaded CSV had the correct row count and Unverified operating status. No browser console errors were observed.
- Hosted demonstration is a static saved snapshot. No automatic refresh, field pilot, authenticated team notes, delivery routing, or closure-status integration is claimed.

GitHub Actions configuration runs tests, a synthetic demo/replay, and JavaScript syntax checks on Python 3.11 and 3.12. The workflow result is visible in the repository's Actions tab.
