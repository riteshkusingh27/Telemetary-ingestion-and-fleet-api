 S = 9152
# Assumptions log for refrigerated cart telemetry

The working slice models one reading every 10 seconds per cart. The brief's seed formulas give a five-hour outage, a backlog of 1,800 readings per cart, and 257 modeled wire bytes per reading. The choices below fill gaps left by the brief. Cloud and cost assumptions describe a proposed deployment.

## Gateway and offline storage

| Assumption or choice | Reason and implication |
|---|---|
| The Python simulator represents a cart gateway. The reference outage test uses one cart and an unreachable backend. | This isolates the queue and retry behavior from modem and sensor hardware. The accelerated test verifies recovery of a five-hour-equivalent backlog across a process restart. |
| The SQLite file remains available across a restart, and the gateway begins the design outage with space for at least 1,800 readings. | Store-and-forward depends on surviving local storage. The Docker gateway mounts `/data` on a persistent volume so successive commands can reopen the same queue. |
| The default queue allows 100,000 pending readings and checks for 50 MiB of free disk space before enqueueing. | A row limit bounds pending work, while the free-space check leaves room for SQLite writes. When either check fails, collection stops and existing queued readings are retained. Actual storage sizing uses measured SQLite bytes, including the journal where applicable. |
| Uploads group readings by cart and use up to 200 records per request by default. The server accepts up to 500 by default. | Grouping keeps request ownership clear. Batching reduces HTTP requests during recovery while leaving headroom below the server limit. A 1,800-reading backlog fits into nine full default batches. |
| Network failures and retryable responses leave the records queued. The default request timeout is 5 seconds, and jittered backoff starts with a 1-second ceiling capped at 60 seconds. Permanent record failures go to a local rejection table. | Jitter spreads retry attempts across devices. Retaining the original payload protects it across timeouts, and retaining rejected records gives operators a way to inspect data that could not be accepted. |

[Gateway CLI](gateway/__main__.py) · [SQLite queue](gateway/queue_store.py) · [Uploader](gateway/uploader.py) · [Gateway test evidence](results/m2_gateway_tests_output.txt)

## Protocol and data interpretation

| Assumption or choice | Reason and implication |
|---|---|
| Schema version `1` is the only supported request version. A batch describes one cart, and each reading has a stable ID and a device timestamp. | The version gives future formats an explicit compatibility boundary. Cart-scoped IDs allow devices to assign reading identities independently. |
| An identical `(cartId, recordId)` retry succeeds as a duplicate. A different payload for the same identity gets `409`, and the request's transaction rolls back. | A gateway may retry after the server has committed and the response was lost. Treating changed content as a conflict preserves the original observation and keeps each request atomic. |
| The CSV contains relative device time. The demo anchors `ts_s` at `2026-12-01T00:00:00Z`, keeps cart IDs as strings, and derives record IDs from the source name, cart ID, and row number. | An explicit anchor makes replay repeatable and aligns the readings with the seeded delivery. Row identity preserves distinct observations that share the same cart and timestamp. Replaying a source with a different anchor changes those records' contents and can produce conflicts. |
| The CSV's `cabin_temp` maps to the first cabin sensor. Measurement fields absent from the CSV are `null`, and unusual values within the validation bounds are retained. | Missing sensor data should remain distinguishable from zero or `OFF`. Retaining valid outliers preserves observations that may indicate a real problem. |
| Device timestamps drive reading order and history. Server receive time drives last contact. The prototype accepts historical readings and rejects readings more than 24 hours ahead of the server clock. | Late uploads still belong in the original delivery window. Separate clocks prevent a late reading from replacing a newer status. Readings from a badly skewed device can still be assigned to the wrong window. |

[Ingest service](src/main/java/com/example/demo/ingest/IngestService.java) · [Telemetry fields](src/main/java/com/example/demo/ingest/TelemetryRecord.java) · [CSV mapping](gateway/replay.py)

## Fleet API and workload

| Assumption or choice | Reason and implication |
|---|---|
| One cart is associated with each delivery. The demo uses cart `1` from `02:00` to `04:00` UTC on December 1, 2026. An ongoing delivery has an open end. | A seeded association gives the temperature endpoint a repeatable query against the supplied data. A cart handover during a delivery would require a richer assignment model. |
| Time windows include the start and exclude the end. History uses a cursor over device timestamp and internal row ID, with a default page size of 100 and a maximum of 1,000. | Adjacent windows can share a boundary without counting a reading twice. The row ID breaks timestamp ties, and the page limit bounds work per request. |
| One Spring Boot process writes directly to PostgreSQL in a transaction. | This keeps the ingest path short and tests the required workload with the smallest operational setup. The local measurements characterize that topology. |
| The load generator models 2,000 staggered carts, each sending one live reading every 10 seconds. The reconnect scenario assumes 200 carts each have 1,800 buffered readings. The backlog is offered at five 200-reading requests per second across the fleet while live traffic continues. | Staggering approximates independent device schedules. Choosing a 10% reconnect cohort creates a repeatable overlap of live traffic and backlog recovery. The generator constructs the backlog in memory to measure backend ingestion. The gateway restart test separately verifies SQLite durability. |

[Fleet controller](src/main/java/com/example/demo/fleet/FleetController.java) · [Fleet queries](src/main/java/com/example/demo/fleet/FleetRepository.java) · [Demo delivery](src/main/resources/db/migration/V2__deliveries.sql) · [Steady benchmark](results/load_steady_LSTEADY1.json) · [Reconnect benchmark](results/load_reconnect_LDIAG2.json)

## Proposed deployment and cost model

| Assumption or choice | Reason and implication |
|---|---|
| Model a 30-day online PostgreSQL window and a one-year archive, with 365 days online as a sensitivity case. | A short online window keeps recent data available while limiting database growth. A one-year archive covers the requested availability horizon and would need an archive read or restore path. These retention and retrieval features are deployment assumptions. |
| Use the measured PostgreSQL footprint of 300.5 bytes per row including indexes, assume 20 bytes per archived Parquet row, and provision PostgreSQL storage at 1.5 times the expected footprint subject to minimum sizes. | The online estimate includes the indexes used by the application. The archive compression and capacity margin are planning inputs. The 257-byte seed value represents modeled wire payload, so storage uses its own inputs. |
| Model one app task and a Single-AZ PostgreSQL instance at 100 carts, and two app tasks and a Multi-AZ instance at 2,000 carts. | The small scenario assumes a lower fixed cost. The larger scenario budgets for redundancy in the app and database tiers. Instance and task sizes are costing inputs. |
| Assume 730 compute hours per billing month, a 30-day data month, ₹90 per US dollar, and the model's unit prices. Compare against ₹60 per cart per month at 2,000 carts, excluding SIM. | Fixed time and exchange-rate assumptions make the comparison reproducible. The unit rates and exchange rate are unverified model inputs, so the reported totals are planning estimates. |
| Use one India cloud region as the residency boundary for production telemetry and its copies. Treat GPS and delivery data as access-restricted. | The residency treatment must cover the full data path, including backups, logs, and archives. The local Docker prototype demonstrates the API and persistence behavior. Production access controls and residency depend on deployment configuration. |

[Storage measurements](results/9152_check_output.txt) · [Cost model](9152_cost_model.py) · [30-day cost output](results/9152_cost_model_output.json) · [365-day cost output](results/9152_cost_model_hot365_output.json)
