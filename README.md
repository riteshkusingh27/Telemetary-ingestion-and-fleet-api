Seed S = 9152

# Refrigerated cart telemetry and fleet API

This project collects telemetry from refrigerated delivery carts. A Python gateway saves readings locally during an LTE outage and uploads them when the backend is reachable. The fleet API exposes the latest cart reading, telemetry history, and the temperature record for a delivery.

| What was demonstrated | Recorded result |
| --- | --- |
| Offline recovery | **1,800 readings** survived a gateway restart, representing a five-hour outage at one reading every 10 seconds |
| Full CSV replay | **173,514 readings** across **40 carts**. An identical replay added **zero rows** |
| Steady load | **200 readings/sec** from 2,000 simulated carts, with **4.31 ms p95** request latency |
| Reconnect load | **360,000 backlog readings** drained in **363.4 seconds** while live traffic continued |

## Architecture

```text
                  Simulated cart or CSV
                            |
                            v
                     Python gateway <----> SQLite queue
                            |
                            | HTTP POST (one cart per batch)
                            v
                    Spring Boot API <----> PostgreSQL 17
                            ^
                            | HTTP GET (status, history, temperatures)
                            |
                       Fleet API client
```

- **Gateway:** Python 3.13 persists readings in SQLite before sending them. It uploads up to **200 readings per cart per batch**, retries temporary failures with backoff and jitter, and retains permanently rejected readings in a separate SQLite table.
- **Ingestion:** Spring Boot validates schema version `1` and writes each batch in one PostgreSQL transaction. An identical `(cartId, recordId)` retry counts as a duplicate. A reused ID with changed data returns `409 Conflict` and rolls back the batch.
- **Fleet queries:** Device time drives reading order and delivery windows. Server receive time tracks last contact. A late reading can update last contact while leaving the latest sensor reading in place.
- **Containers:** Docker Compose connects the gateway, backend, and database. Named volumes persist PostgreSQL and SQLite across container recreation.

## Prerequisites

These instructions use **Windows PowerShell**. Run the project commands from the repository root.

| Prerequisite | What you need |
| --- | --- |
| Docker Desktop with Compose v2 | Start Docker Desktop and wait for its Linux container engine. PostgreSQL runs in Docker, and the Java tests use Testcontainers. |
| JDK 25 or newer | Put the JDK on `PATH`. The Maven Wrapper downloads Maven **3.10.2** on first use. |
| Python 3.13 | Required on the host for gateway tests, benchmarks, and calculations. The scripts use the standard library. |
| Git | Required if cloning GitHub. If using the source ZIP, extract it and open PowerShell in its project root. |
| Network and local ports | The first run needs access to Maven dependencies and Docker images. Keep host ports `18081` and `5432` free. |

Check the installed tools and confirm the Docker engine is running:

```powershell
java -version
python --version
docker compose version
docker info
```

## 1. Get the source and start the stack

For a fresh GitHub checkout:

```powershell
git clone https://github.com/riteshkusingh27/Telemetary-ingestion-and-fleet-api.git
Set-Location Telemetary-ingestion-and-fleet-api
```

Build the JAR, build the Docker images, and start PostgreSQL and the backend:

```powershell
.\mvnw.cmd -B package -DskipTests
$env:BACKEND_PORT = '18081'
docker compose --profile app --profile gateway build backend gateway
docker compose --profile app up -d --wait postgres backend
curl.exe --retry 15 --retry-delay 2 --retry-connrefused -f http://localhost:18081/v3/api-docs
```

Maven builds the executable JAR that the backend Dockerfile copies into its image. Flyway creates the tables and seeds demo delivery `DLV-DEMO-001`. Open [Swagger UI](http://localhost:18081/swagger-ui.html) or the [OpenAPI specification](http://localhost:18081/v3/api-docs).

Your browser connects to host port **18081**. Spring Boot listens on port **8080** inside Docker, and the gateway connects to `http://backend:8080` over the Compose network.

## 2. Replay the dataset and verify it

The GitHub checkout contains `data/telemetry_9152.csv`. The commands also accept `data/9152_telemetry.csv` if that is the name in the source ZIP.

```powershell
$csv = if (Test-Path 'data/telemetry_9152.csv') { 'telemetry_9152.csv' } elseif (Test-Path 'data/9152_telemetry.csv') { '9152_telemetry.csv' } else { throw 'Seed 9152 CSV is missing from data/.' }
docker compose run --rm gateway replay "/csv/$csv" --start 2026-12-01T00:00:00Z
docker compose run --rm gateway replay "/csv/$csv" --start 2026-12-01T00:00:00Z
docker compose exec -T postgres psql -U telemetry -d telemetry -c "SELECT count(*) AS readings, count(DISTINCT cart_id) AS carts FROM telemetry WHERE record_id LIKE 'csv9152-%';"
```

The gateway runs this job in a container and exits when it finishes. Add `--limit 100` for a quick smoke run. Use the full file to populate the demo delivery.

- On a fresh database, the full replay should show `inserted_by_server: 173514` and an empty queue.
- Run the same command again with the same start time. It should show zero inserts and **173,514 duplicates**. Record IDs come from the source name, cart ID, and CSV row number.
- The gateway adds the relative CSV timestamp `ts_s` to the replay start time. The demo delivery uses cart `1` from **02:00 to 04:00 UTC on 1 December 2026**.

See the [container replay result](results/csv_replay_container_run.json), [database check](results/csv_replay_container_db_check.txt), and [duplicate replay result](results/csv_replay_full_run2.json).

## 3. Query the fleet API

| Method and path | What it returns |
| --- | --- |
| `POST /api/v1/telemetry/batches` | Inserted and duplicate counts for a batch from one cart |
| `GET /api/v1/carts/{cartId}/status` | Latest sensor reading and last server contact |
| `GET /api/v1/carts/{cartId}/telemetry` | Readings in a required `from` and `to` time window |
| `GET /api/v1/deliveries/{deliveryId}/temperatures` | Cabin temperatures during the delivery |

```powershell
curl.exe "http://localhost:18081/api/v1/carts/1/status"
curl.exe "http://localhost:18081/api/v1/carts/1/telemetry?from=2026-12-01T02:00:00Z&to=2026-12-01T02:10:00Z&limit=5"
curl.exe "http://localhost:18081/api/v1/deliveries/DLV-DEMO-001/temperatures?limit=5"
```

History queries include the start time and exclude the end time. Pass `nextCursor` back as `cursor` for the next page.

## 4. Reproduce the storage and cost calculations

Run the storage check after the CSV replay and before the offline demo, ingestion proof, or benchmarks if you want a CSV-only measurement. Its PostgreSQL measurement includes all rows currently stored in `telemetry`. The cost commands use the report's recorded input of **300.5 PostgreSQL bytes per row**, including indexes.

```powershell
python 9152_check_calculation.py --measure --postgres
python 9152_cost_model.py --pg-bytes-per-row 300.5
python 9152_cost_model.py --pg-bytes-per-row 300.5 --hot-days 365
```

The outage model gives **462,600 wire bytes per cart**. The 30-day database model estimates **₹105.27/cart/month at 100 carts** and **₹21.48/cart/month at 2,000 carts**. The 365-day model estimates **₹59.23/cart/month at 2,000 carts**. Unit rates are unverified. India deployment, archive retrieval, and production authorization are proposed work.

## 5. Demonstrate the offline queue

```powershell
docker compose run --rm gateway simulate --cart demo-offline --count 1800 --interval 0 --offline --db /data/demo-offline.sqlite
docker compose run --rm gateway status --db /data/demo-offline.sqlite
docker compose run --rm gateway drain --db /data/demo-offline.sqlite
docker compose run --rm gateway status --db /data/demo-offline.sqlite
```

On a fresh queue, the first status shows **1,800 pending readings**. After nine batches of 200, the second status should show **0**. Each command runs in a separate container and reopens the same SQLite file on the gateway volume. The timestamps are 10 seconds apart to represent five hours of readings.

## 6. Run the integration tests and ingestion proof

The ingestion proof sends a new batch, replays it, and submits a conflicting batch. The last request should return HTTP `409` and leave the stored rows unchanged.

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\m1_proof.ps1 -BaseUrl http://localhost:18081
```

Run the Java and gateway suites:

```powershell
.\mvnw.cmd -B test
$env:BACKEND_URL = 'http://localhost:18081'
python -m unittest gateway.tests.test_gateway -v
```

- The **16 Java integration tests** use PostgreSQL through Testcontainers. Docker must be running.
- The **7 Python gateway tests** use the running Compose backend and database. They cover restart recovery, a lost acknowledgement after commit, rejected readings, storage limits, and stable replay IDs. See the [saved gateway test output](results/m2_gateway_tests_output.txt).

To run only the lost-acknowledgement test with the same `BACKEND_URL`:

```powershell
python -m unittest gateway.tests.test_gateway.GatewayTests.test_lost_acknowledgement_after_commit_leaves_no_missing_or_duplicate_records -v
```

## 7. Reproduce the load tests

Run the commands with the backend and database running. The generator sends synthetic telemetry directly to the API and checks committed counts in PostgreSQL. It writes a summary JSON and per-request CSV to `results/`. It generates a run ID by default. Supply a fresh value if you use `--run-id`.

```powershell
python loadtest/load_test.py --scenario steady --carts 2000 --warmup 30 --duration 300 --url http://localhost:18081
python loadtest/load_test.py --scenario reconnect --carts 2000 --warmup 20 --reconnect-carts 200 --backlog 1800 --backlog-batch 200 --backlog-batches-per-sec 5 --url http://localhost:18081
```

| Recorded scenario | Acknowledged throughput | p95 request latency | Committed / expected |
| --- | ---: | --- | ---: |
| [Steady](results/load_steady_LSTEADY1.json) | 200.0 readings/sec | 4.31 ms live | 66,000 / 66,000 |
| [Reconnect](results/load_reconnect_LDIAG2.json) | 1,189.8 readings/sec combined | 10.69 ms live and 100.28 ms per backlog batch | 436,670 / 436,670 |

Both runs had **zero missing rows, duplicate rows, request errors, or retries**. Database totals include warm-up. The generator, backend, and database shared one machine. The separate gateway tests exercise SQLite durability.

## 8. Stop the stack

```powershell
docker compose --profile app --profile gateway down
```

The named volumes keep data for the next run.

## Repository guide

| Path | Purpose |
| --- | --- |
| [src/](src/) | Spring Boot API, Flyway migrations, and PostgreSQL integration tests |
| [gateway/](gateway/) | SQLite queue, uploader, simulation, CSV replay, and tests |
| [loadtest/](loadtest/) | Steady and reconnect load generator and capacity probe |
| [data/](data/) | Seed-specific telemetry CSV |
| [results/](results/) | Saved proof output, replay checks, and benchmark results |
| [9152_assumptions_log.md](9152_assumptions_log.md) | Design choices and why they were made |
| [9152_Report.docx](9152_Report.docx) | Main Option A report |
| [9152_Data_Residency_Design.docx](9152_Data_Residency_Design.docx) | Proposed India storage, access controls, and one-year retrieval |
| [9152_README.md](9152_README.md) | Seed-prefixed assignment reference |
