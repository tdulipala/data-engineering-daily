# Make the implementation your own

This was developed with AI assistance. Before using it in an interview, reproduce the output and understand its decisions.

## A concrete 90-second demonstration

1. Open the captured San Diego snapshot and point out its timestamp, scope, and unverified operating status.
2. Select an exposed store; show the NWS source and whether the geometry is an alert polygon or forecast zone.
3. Filter the verification queue and export it. Explain why no match is not an all-clear.
4. Open provenance and change history. Demonstrate an exact replay and a failed capture test.
5. Explain the warehouse schema and the difference between source event time, retrieval time, and evaluation time.

## Questions you should be able to answer

- Why are some alerts missing polygons? How does zone fallback change the meaning of a match?
- Why use `covers` instead of `contains` for points on polygon boundaries?
- How do you detect partial ArcGIS pagination and a changing source during extraction?
- Which data changes produce a new entity version? Which create a new run but reuse entity versions?
- Why isn't an alert disappearing from the active endpoint equivalent to an explicit cancellation?
- What happens when a zone fails to load? What happens when a mandatory feed fails?
- What does idempotency guarantee, and what does it not guarantee across multiple source services?
- Why use a local analytical warehouse here? What workload would justify moving to PostGIS, a cloud warehouse, or orchestration infrastructure?
- Why are browser notes not a shared operational status system?

## Choose one extension to implement yourself

- Add a second registry of essential services, with a data contract and its own quality tests.
- Add authenticated collaborative verification records with provenance, expiry, and an audit trail.
- Add a capture diff report that distinguishes new source IDs from superseded alert references.
- Add operational failure telemetry and a documented freshness target before scheduling refreshes.

Write an architecture decision record explaining your change. Add a test that would fail without the change. Record a short walkthrough in your own words. Resume claims should describe implemented, reproducible capabilities; do not claim nonprofit deployment, emergency impact, cloud scale, or personal mastery that you cannot defend.
