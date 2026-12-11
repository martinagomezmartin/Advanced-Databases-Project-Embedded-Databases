# Advanced-Databases-Project-Embedded-Databases

## Embedded database experiments

The campaign runs through BenchBase in `benchbase/`. From the repository root,
use the branch that contains `run.sh` (`integrate-benchbase-duckdb` until it is
merged into `main`). Start Docker and make sure Docker Compose v2 and Python 3
are available. The Docker images provide Java and Maven.

### Start a campaign

```sh
./run.sh dry-run   # Show the plan without starting experiments
./run.sh check     # Validate the setup without timed trials
./run.sh standard  # Start a new campaign, equivalent to ./run.sh
```

The standard campaign includes 495 trials and over 10 hours of warm-up and
measurement, plus preparation, validation and analysis. Keep the computer awake
while it runs. Use `./run.sh quick` for a short smoke test.

### Resume after shutting down or restarting

Start Docker, open a terminal in the same repository and run:

```sh
./run.sh resume
```

Resume keeps matching completed trials and retries pending or interrupted ones.
Keep the same output directory, Docker image and resource limits. If you set a
custom `OUTPUT_DIR` at launch, use the same value when resuming. Use `standard`
when you want a new campaign.

By default, manifests, raw logs, consolidated CSVs and plots are saved under
`benchmark-data/campaigns/` on the host. This directory is excluded from Git.
Run `./run.sh analysis` to regenerate the CSVs and plots for the latest campaign.

See the [benchmark guide](benchbase/BENCHMARK_GUIDE.md) for settings, storage
requirements and result interpretation.

## Python environment and CSV generator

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

The default `./run.sh standard` campaign compares native SQLite, native DuckDB,
and DuckDB querying SQLite storage through its SQLite extension. Each row below
runs on all three configurations with three repetitions per combination.

| Benchmark | Mode | Data scale | OLTP clients | OLAP clients | Trials |
| --- | --- | --- | --- | --- | ---: |
| TPC-C | OLTP | 1, 2, 4, 8 warehouses | 1, 2, 4, 8 | — | 144 |
| TPC-H | OLAP | SF 0.01, 0.1, 1 | — | 1 | 27 |
| CH-benCHmark | OLTP only | 1, 2, 4, 8 warehouses | 1, 2, 4, 8 | — | 144 |
| CH-benCHmark | OLAP only | 1, 2, 4, 8 warehouses | — | 1 | 36 |
| CH-benCHmark | Mixed OLTP/OLAP | 1, 2, 4, 8 warehouses | 1, 2, 4, 8 | 1 | 144 |
| **Total** | | | | | **495** |

Each trial uses 2 CPUs, 4 GiB RAM, seed 42, a 15-second warm-up, and a
60-second measurement window. TPC-H also records a separate complete sweep of
Q1–Q22. See the [benchmark guide](benchbase/BENCHMARK_GUIDE.md) for the
measurement protocol.
