# Why this product, and why this scope

Research date: November 30, 2026 (America/New_York).

The user's chosen problem was disaster response and essential-service access. We considered a grocery affordability product, food recalls, and disaster access. Data availability and honest operational meaning drove the choice.

## Existing products and what they establish

| Organization | What exists | Consequence for this project |
| --- | --- | --- |
| [Esri Disaster Response Program](https://www.esri.com/en-us/disaster-response/overview) | Situational awareness, impact analysis, and incident-specific geospatial support. | A disaster map is not itself a novel product. Build a small, auditable verification workflow rather than claim to replace enterprise GIS. |
| [One Concern](https://www.oneconcern.com/en/products/) | Enterprise climate/resilience risk intelligence and infrastructure dependencies. | Do not claim predictive business interruption or a digital twin. Use direct official observations with an explainable match. |
| [Crisis Cleanup](https://crisiscleanup.zendesk.com/hc/en-us/articles/200603097-Crisis-Cleanup-Introduction) | Coordination among disaster-recovery organizations. | Coordination is a real workflow; a local note is not equivalent to their shared case management or field operations. |
| [DoorDash Project DASH](https://about.doordash.com/en-us/impact/project-dash) | Delivery on behalf of food banks, pantries, and community partners to reduce access barriers. | Food access is a concrete essential-service vertical. This project supports evidence gathering, not delivery dispatch or demand prediction. |

These sources establish relevant workflows and existing alternatives. They do not prove demand for Lifeline Ledger. A pilot is necessary before claiming adoption or impact.

## The distinctive portfolio angle

The differentiator is not that nobody has ever combined weather and store locations. It is the visible handling of uncertainty and data history: capture provenance; reject incomplete extraction; resolve null alert geometries using official zones; distinguish exact-polygon and broad-zone matches; preserve entity versions; compare snapshots; and export a human verification queue.

A reviewer can trace a UI row back to the source URL, retrieval time, geographic basis, and warehouse observation. They can also inspect failure cases through tests. That provides more engineering evidence than adding Kafka, Spark, or cloud logos without a demonstrated need.

## Rejected directions

- A live price-comparison or surplus marketplace would require timely retailer inventory, commercial integrations, or reliable local contributions unavailable to this project.
- A public recall-alert application based only on [openFDA enforcement reports](https://open.fda.gov/apis/food/enforcement/) would be misleading: the source explicitly cautions against using those reports for public alerts or recall lifecycle tracking.
- Safe evacuation routing would require reliable current road closures, capacity and operational validation. This project makes no routing claim.

## Scope and engineering choices

- **San Diego demonstration:** the official California alert feed contained relevant weather alerts at capture time. This is a testable example, not an inferred user location.
- **Python + DuckDB + Shapely:** suited to a bounded, reproducible geospatial batch pipeline and inspectable SQL. A distributed streaming platform would add operations without improving this MVP's source cadence.
- **Static UI:** a shareable analytical snapshot that remains inspectable when an upstream API is down. Its age is shown and it can load a fresh exported snapshot.
- **Human verification:** no exposure-to-closure inference, no automated messages to stores or responders, no recipient personal data.
- **No unsolicited schedule:** repeated capture is an explicit CLI action. A production freshness SLA and alerting must be designed with an operator.

## What to measure in a pilot

Record time to assemble a verified store-contact list; fraction of exposed-store flags requiring correction; unresolved geographic coverage; successful capture/replay rate; source age at use; and how often verified notes expire before re-checking. Do not convert exposure counts into people helped or stores closed.
