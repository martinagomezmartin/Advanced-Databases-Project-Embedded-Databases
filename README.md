# Advanced-Databases-Project-Embedded-Databases

## Embedded database experiments

From the repository root, `./run.sh check` validates the enabled configurations,
`./run.sh quick` runs the smoke suite, and `./run.sh` runs the configured campaign.
See the [benchmark guide](benchbase/BENCHMARK_GUIDE.md) for settings, resume, and plots.

## CH-benCHmark quick start (SQLite and DuckDB)

The automated BenchBase environment is in `benchbase/`, separate from the older
Python environment below. Requires Docker with Compose v2; host Java/Maven are unnecessary.

BenchBase is included as regular source files; no submodule initialization or
separate BenchBase clone is needed. See [upstream provenance](benchbase/UPSTREAM.md)
for the original commit, license and modifications. Until the integration branch
is merged into `main`, clone it explicitly:

```sh
git clone --branch integrate-benchbase-duckdb https://github.com/martinagomezmartin/Advanced-Databases-Project-Embedded-Databases.git
cd Advanced-Databases-Project-Embedded-Databases
```

```sh
cd benchbase
export SOURCE_REVISION="$(git rev-parse HEAD)"
docker compose build benchmark analysis
docker compose run --rm benchmark --check
docker compose run --rm benchmark --suite quick
docker compose run --rm analysis
```

See [BENCHMARK_GUIDE.md](benchbase/BENCHMARK_GUIDE.md) for individual experiments,
standard suites, settings, persistent results, CSVs and report plots. Definitive
measurements belong on the destination machine, preferably native Linux Docker.

## Reproducible benchmark environment

Docker Compose is the recommended setup: it pins the DuckDB and SQLite Python
libraries and keeps their database files and benchmark data in a persistent
Docker volume. A Python virtual environment alone cannot standardize the host's
SQLite library.

The setup uses:

- DuckDB Python: `1.5.0`
- SQLite through APSW: `3.51.0`

### Start and verify

Requires Docker Desktop (or Docker Engine with the Compose plugin).

```sh
docker compose run --build --rm benchmarks
```

This builds the pinned Python environment and checks the DuckDB and SQLite
versions.

Run a benchmark script inside the same environment with:

```sh
docker compose run --rm benchmarks python path/to/benchmark.py
```

The TPC-C CSV generator is compiled into the image from
`tpcd-c/generate_data/tpcc_load.c`. Generate data with:

```sh
docker compose run --build --rm --no-deps benchmarks \
  /usr/local/bin/tpcc_load 1 12345 /benchmark-data/csv/tpcc_data
```

Replace `1` with the warehouse count and `12345` with the seed. The generated
CSV files go into the persistent `benchmark_data` Docker volume, so they remain
available to later containers even after this command's container is removed.
Run `./teardown.sh` to stop and remove Compose containers and networks; it keeps
the benchmark data and database files.
`docker compose down --volumes` deletes the persistent benchmark data.

Containers started with `docker compose run --rm` are removed automatically
when their command finishes. Use the teardown script to clean up containers
started with `docker compose up` or any leftover Compose containers.

Store DuckDB/SQLite database files and benchmark output under
`/benchmark-data` inside the container. This named Docker volume avoids timing
the macOS host-to-container bind mount used for source code, and gives embedded
database files persistent storage between runs.

For local development without Docker:

```sh
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
python scripts/check_environment.py
```

## Experiments

### Experiment A — Analytical workloads

Expected DuckDB advantage (Oliver - Samira). Use TPC-H queries.

### Experiment B — Transactional workloads

Expected SQLite advantage (Sofía - Martina).
