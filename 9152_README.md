Seed S = 9152

# Refrigerated cart telemetry: ingestion and fleet API (Option A)

Gateway simulator (Python, SQLite queue) -> Spring Boot service -> PostgreSQL. Direct transactional writes, no Kafka, no frontend, no live cloud deployment.

## Requirements

| Tool | Version used | Note |
|---|---|---|
| JDK | 27 installed, `java.version` 25 in the pom | any JDK 25 or newer works |
| Maven | via `mvnw` / `mvnw.cmd` (downloads 3.10.2) | needs internet on first run |
| Python | 3.13 | standard library only, no pip install |
| Docker + Compose | 29.10 / v2 | PostgreSQL 17 and the Testcontainers tests |

All commands run from the project root. Windows PowerShell shown; on Linux or macOS use `./mvnw` and `python3`.

## 1. Start PostgreSQL and the backend

```powershell
docker compose up -d postgres
.\mvnw.cmd -B package -DskipTests
java -jar target\demo-0.0.1-SNAPSHOT.jar
```

Flyway applies `V1__telemetry.sql` and `V2__deliveries.sql` on start (the second seeds demo delivery `DLV-DEMO-001`).
OpenAPI JSON: http://localhost:8080/v3/api-docs  Swagger UI: http://localhost:8080/swagger-ui.html

Everything in containers instead (backend image copies the built jar, so run `package` first):

```powershell
docker compose --profile app up -d --build
```

Configuration (environment variables): `DB_URL`, `DB_USER`, `DB_PASSWORD`, `DB_POOL_SIZE` (20), `TOMCAT_THREADS` (100), `MAX_BATCH_SIZE` (500).

## 2. Tests

```powershell
.\mvnw.cmd -B test
```

16 Java tests (ingestion 10, fleet API 6) run against a real PostgreSQL 17 container started by Testcontainers. Docker must be running. They do not need the backend to be started.

Gateway tests need the backend (step 1) and Compose PostgreSQL running:

```powershell
python -m unittest gateway.tests.test_gateway -v
```

They cover: restart on the same SQLite file and drain 1,800 records, lost acknowledgement after a successful commit (through a fault-injecting proxy), permanent rejection quarantine, queue capacity limit, SQLite disk-full behaviour, CSV replay ID stability.

## 3. Milestone 1 proof: one cart, one batch, three cases

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File scripts\m1_proof.ps1
```

Prints the HTTP responses and the PostgreSQL rows for: valid batch, identical replay (row count unchanged), mixed batch with one new record and one conflicting stored ID (HTTP 409, original row unchanged, new row rolled back). Saved output: `results/m1_proof_output.txt`.

## 4. CSV replay

The dataset in this checkout is `data/telemetry_9152.csv`. The assignment package uses the name `9152_telemetry.csv`. SHA-256 of the unchanged file: `C58456644DEA47F7235D6E21BEA5EDFFBA2A5DBE9DE6CD88CD20020811AABBE4`. 173,514 rows, 40 carts.

```powershell
python -m gateway replay data\telemetry_9152.csv --start 2026-12-01T00:00:00Z --db queue.sqlite --url http://localhost:8080
```

- `ts_s` is relative device time. `recordedAt = --start + ts_s seconds`. `--start` is required and must carry an offset.
- Demo delivery `DLV-DEMO-001` (cart `1`, 2026-12-01T02:00:00Z to 04:00:00Z) lines up with `--start 2026-12-01T00:00:00Z`.
- Record ID rule: `csv9152-{cart_id}-{row:07d}` where `row` is the 1-based data row number in the file. Same file, same IDs, so a second replay inserts nothing. The 714 rows that repeat a `(cart_id, ts_s)` pair get different row numbers and stay separate records. Use `--source <name>` to namespace a different file. Changing `--start` for the same source and file produces a 409 conflict (same ID, different data) instead of silent overwrite.
- Cart IDs are sent verbatim as strings `"1"` to `"40"`.
- `--limit N` replays only the first N rows. Without it the whole file is replayed in batches of 200 records (`--batch-size`).

Other gateway commands:

```powershell
python -m gateway simulate --cart cart-0042 --count 1800 --interval 0.002 --db q.sqlite --url http://localhost:8080
python -m gateway drain --db q.sqlite --url http://localhost:8080
python -m gateway status --db q.sqlite
```

`simulate --offline` only collects. `--interval` is seconds of real time between readings (the device interval is 10 s, so `0.002` compresses time by 5,000). Exit code 3 means the queue refused data because it is full or storage failed; queued readings are kept.

In Docker with the queue on a volume:

```powershell
docker compose --profile app --profile gateway run --rm gateway replay /csv/telemetry_9152.csv --start 2026-12-01T00:00:00Z
```

## 5. Fleet API examples

```powershell
curl.exe http://localhost:8080/api/v1/carts/1/status
curl.exe "http://localhost:8080/api/v1/carts/1/telemetry?from=2026-12-01T02:00:00Z&to=2026-12-01T02:10:00Z&limit=5"
curl.exe "http://localhost:8080/api/v1/deliveries/DLV-DEMO-001/temperatures?limit=5"
curl.exe -i "http://localhost:8080/api/v1/carts/nope/status"
```

Time ranges are half open: `from <= recordedAt < to`. See the report for field semantics and error bodies.

## 6. Independent check calculation

```powershell
python 9152_check_calculation.py --measure --postgres
```

Prints the worked model (B = 257, D = 5, 1,800 records, 462,600 bytes, 200 records/s, 133.23 GB per month) and the measured JSON, SQLite and PostgreSQL sizes. Saved output: `results/9152_check_output.txt`.

```powershell
python 9152_cost_model.py --pg-bytes-per-row 300.5
```

Cost model. All unit prices are unverified estimates. Output: `results/9152_cost_model_output.json`.

## 7. Load test (local benchmark)

Start the backend as in step 1 with the same settings as the recorded runs (defaults). Then:

```powershell
python loadtest\load_test.py --scenario steady --carts 2000 --warmup 30 --duration 300 --run-id LSTEADY1
python loadtest\load_test.py --scenario reconnect --carts 2000 --warmup 20 --reconnect-carts 200 --backlog 1800 --backlog-batch 200 --backlog-batches-per-sec 5 --run-id LRECON1
```

Use a fresh `--run-id` each time (record IDs include it). Results go to `results/load_<scenario>_<run-id>.json` and `_requests.csv` (one row per request). The recorded reconnect run used `--run-id LDIAG2`. The load generator verifies the committed row count with `docker compose exec postgres psql`, so run it from the project root with Compose PostgreSQL up.

A 25 second smoke run (not the 2,000 cart benchmark): `python loadtest\load_test.py --scenario steady --carts 2000 --warmup 5 --duration 20 --run-id LSMOKE`.

## Layout

| Path | Purpose |
|---|---|
| `src/main/java/com/example/demo/ingest` | batch endpoint, validation, idempotent insert, conflict policy |
| `src/main/java/com/example/demo/fleet` | status, telemetry, delivery temperature endpoints |
| `src/main/resources/db/migration` | Flyway migrations |
| `gateway/` | SQLite queue, uploader with backoff, CSV replay, CLI, tests, Dockerfile |
| `loadtest/load_test.py` | 2,000 cart load generator |
| `scripts/m1_proof.ps1` | milestone 1 proof |
| `results/` | raw outputs of everything quoted in the report |
| `9152_*` | report, AI use log, check calculation, cost model, this README |

## Packaging notes for review before submission

- `pom.xml`, `mvnw`, `mvnw.cmd`, `.mvn/`, Java class files and `application.properties` keep their tool-required names, so they cannot start with 9152. The seed appears as the first comment line of every file that allows comments.
- JSON results and the CSV dataset cannot carry a comment. Result JSON files have `"seed": 9152` as a field. The CSV is unchanged.
- `HELP.md` is the unedited Spring Initializr file and is left as generated.
- The reconnect run id is `LDIAG2` because the first attempt (`LRECON1`) was aborted; see the report, section on load results.
