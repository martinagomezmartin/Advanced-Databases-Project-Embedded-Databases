# Embedded database experiment guide

## Run the campaign from the repository root

Use Bash, Python 3, Git, and Docker with Compose v2 on the local measurement host. The benchmark and analysis images contain their own Java and Python dependencies. Use local disk for the host output directory.

```sh
./run.sh dry-run
./run.sh check
./run.sh quick
./run.sh standard
```

`./run.sh` is equivalent to `./run.sh standard`. Edit the settings at the top of [run.sh](../run.sh) for engines, benchmarks, CH modes, scales, terminals, rates, weights, repetitions, warm-up, duration, seed, resources, and output. The script generates a suite for `benchmark/run.py` from these settings. The default standard campaign has 660 cases and 13 hours 45 minutes of configured warm-up and measurement. Preparation, validation, JVM startup, query drain, complete TPC-H sweeps, and analysis add wall time. OLTP and mixed workloads use 1, 2, 4, and 8 OLTP clients. Analytical-only workloads run once per engine, scale, and repetition with one OLAP client.

| Command | Scope |
|---|---|
| `./run.sh dry-run` | Print the ordered standard plan and unsupported combinations locally, without Docker or writes to the output directory |
| `./run.sh check` | Probe drivers and storage, prepare quick-scale snapshots, verify queries and transactions, and write validation evidence without timed trials |
| `./run.sh quick` | Run one short repetition at the quick scale of every enabled combination and generate plots |
| `./run.sh tpcc`, `./run.sh tpch`, `./run.sh ch` | Run the selected benchmark with the standard settings |
| `./run.sh resume` | Resume the latest measurement campaign in its original order, retaining matching PASS cases |
| `./run.sh analysis` | Rebuild consolidated CSVs from the latest measurement campaign and render plots again |

`OUTPUT_DIR=/absolute/path ./run.sh quick` selects a different host storage root. Reuse that setting for resume and analysis. Set `BUILD_IMAGES=0` to reuse existing local images and `GENERATE_PLOTS=0` to defer plotting. Resume reuses the existing image by default. It requires the same source/helper/dependency and extension hashes, host identity, and resource limits.

### Workloads and storage

| Configuration | Standalone TPC-C | Standalone TPC-H | CH OLTP / OLAP / mixed |
|---|---|---|---|
| SQLite | SQLite JDBC | SQLite JDBC | SQLite JDBC |
| DuckDB | DuckDB JDBC | DuckDB JDBC | DuckDB JDBC |
| DuckDB over SQLite | SQLite extension, writable attachment | SQLite extension, read-only attachment | Writable / read-only / both connections use the SQLite extension |
| PostgreSQL (baseline) | JDBC over loopback | JDBC, read-only | Same database for both workloads |
| Dual | Unsupported | Unsupported | Unsupported on the pinned in-process drivers |

Adding `dual` to `ENGINES` records the optional configuration as `UNSUPPORTED`. An overlapping TPC-C/CH smoke using both SQLite libraries in one JVM ended in a native SQLite JDBC SIGBUS under WAL. Separate-process scheduling and result coordination would be needed to evaluate this option. SQLite serializes writers. The extension preflight exercises direct reads, rollback, and commit visibility across two connections. An unavailable extension or failed capability probe is recorded before the corresponding cases. Query or transaction validation errors fail the affected case, with raw evidence retained. Other cases continue. The build obtains the signed SQLite extension for DuckDB 1.5.6, records its platform binary hash, and disables external networking during execution. [DuckDB SQLite extension documentation](https://duckdb.org/docs/1.5/core_extensions/sqlite)

Standalone TPC-C runs only the TPC-C plugin and tables. TPC-H uses its own generator, schema, scale factor, and Q1–Q22 procedures. Its quick scale is SF 0.01 and the default standard scales are SF 0.01, 0.1, and 1. The upstream generator can produce duplicate supplier keys at smaller scales, so the runner requires at least SF 0.01. TPC-C and CH use integer warehouse counts. Each TPC-H repetition runs a fixed-duration serial workload, followed by a separate BenchBase serial sweep that attempts Q1–Q22 in order and records its results under `tpch-sweep/`. The sweep uses BenchBase’s cold/hot query pairs. It does not contribute to the fixed-window throughput or latency. The consolidated CSV reports both missing timed queries and the sweep completion count. TPC-H and CH Q15 use statement-scoped CTEs on all campaign engines. This lets analytical clients share a database and lets extension readers open it read-only.
CH Q21 compares each line to the maximum delivery date of its order, retaining ties. All four configurations use the same equivalent formulation to avoid a large correlated self-join on attached storage. SQLite stores its TPC-C timestamps as ISO text, which the extension can write.

### Correctness and repeatability

- Data loads once through SQLite per benchmark, scale, and seed. The typed logical digest must match after offline import into native DuckDB. Attachment cases also check the digest through DuckDB's SQLite type mapping. Each embedded repetition restores and hashes a fresh copy.
- Preflight checks overlapping read/write isolation, rollback, and commit visibility. Native writer probes also check conflicting updates. On a disposable snapshot copy, the TPC-C audit checks all five procedures, commits, rollbacks, expected invalid-item aborts, and transaction invariants.
- The query gate fully consumes all 22 queries on the actual SQL path for each enabled analytical engine. TPC-H uses deterministic parameter samples from the configured seed. Results are compared to native SQLite as typed row multisets, with absolute tolerance `1e-6` plus relative tolerance `1e-12` for numerics. The check covers sampled parameters and result contents. Timed runs can sample different parameters, and live schedules vary with the engine.
- All cases share the configured container limits and JVM heap. SQLite-backed snapshots use WAL journaling. SQLite JDBC uses FULL synchronous, foreign keys, case-sensitive ASCII LIKE, and a 3000 ms busy timeout. DuckDB's native checkpoint, cache, threading and isolation behavior and the SQLite extension's storage behavior are part of the configurations being compared. WAL lets read-only attachments open the same file during a native SQLite commit. Snapshots are closed and checked for nonempty WAL or journal files before copying. Snapshot copying and validation warm host caches. The protocol checks normal-close persistence.
- A short case may have no successful analytical operation inside the measurement window, or a busy/conflict error during overlap. It remains `PARTIAL` and is eligible for retry. The full campaign needs validation on the measurement host at the selected scales and concurrency.

Results persist under `OUTPUT_DIR/campaigns/<campaign-id>/`. The manifest records ordered cases, configuration, environment, statuses, and attempts. Attempts retain available XML, raw outputs, logs and integrity reports. Embedded trials retain database copies. PostgreSQL clones are disposable. Snapshot and preflight evidence remain under the same output root. Five consolidated CSVs appear under `results/`, with PNG/SVG plots, statistics and inclusion records under `plots/`. Failed, partial, unsupported, interrupted, and superseded attempts remain visible in the CSVs. A newer measured attempt replaces the prior attempt for plotting that case. Exit status 2 means at least one requested case could not complete successfully.

### Four-configuration experimental protocol

See the [validation report](POSTGRES_VALIDATION.md) for measured coverage, conflicts and pilot variability.

The primary configurations are SQLite, DuckDB and DuckDB over SQLite. PostgreSQL
(baseline) supplies a client-server reference. This is a comparative BenchBase
experiment, with no claim of audited TPC results.

| Workload | Scale | Active clients | Trials per configuration | Total |
|---|---|---|---:|---:|
| TPC-C | 1, 2, 4, 8 warehouses | 1, 2, 4, 8 | 48 | 192 |
| TPC-H | 0.01, 0.1, 1 | 1 | 9 | 36 |
| CH OLTP | 1, 2, 4, 8 warehouses | 1, 2, 4, 8 | 48 | 192 |
| CH OLAP | 1, 2, 4, 8 warehouses | 1 | 12 | 48 |
| CH mixed | 1, 2, 4, 8 warehouses | 1, 2, 4, 8 plus 1 analytical | 48 | 192 |
| Total | | | 165 | 660 |

The runner shuffles each of three repetition blocks deterministically with
seed 42 and executes trials sequentially. Every trial uses a 15 s warm-up and
a 60 s measurement, unlimited rates and one attempt per operation. TPC-C
weights are 45/43/4/4/4. CH Q1–Q4 use 3/2/3/2 and Q5–Q22 use 5 each.
TPC-H uses equal weights and serial execution. Check and quick select the
smallest scales and one client per active workload, giving 20 cases each.
Quick uses 1 s warm-up and 3 s measurement. These cases test execution and
coverage and should be excluded from standard performance estimates.

#### TPC-H physical design

For managed TPC-H runs, all configurations use BenchBase's generic DDL.
The standalone PostgreSQL profile retains its original DDL. The original
PostgreSQL-specific file was present at source integration (62f66d8).
The four generic indexes were added in 683b3da for correlated subqueries.
The managed import now requests that same generic resource explicitly.
Use a fresh campaign and rebuilt image. Do not pool TPC-H observations
from before and after the change.

| Configuration | Previous PK / FK / explicit / PK-backed indexes | Current PK / FK / explicit / PK-backed indexes |
|---|---|---|
| SQLite | 0 / 0 / 4 / 0 | 0 / 0 / 4 / 0 |
| DuckDB | 0 / 0 / 4 / 0 | 0 / 0 / 4 / 0 |
| DuckDB over SQLite | 0 / 0 / 4 / 0 | 0 / 0 / 4 / 0 |
| PostgreSQL | 8 / 8 / 23 / 8 | 0 / 0 / 4 / 0 |

PostgreSQL's former 23 explicit indexes included seven unique indexes
duplicating primary-key order, a reverse unique PartSupp index, and extra
join and date indexes. Its foreign keys did not automatically index the
referencing columns. Counts refer to user tables and exclude internal
structures. The four common nonunique indexes cover LineItem(order),
LineItem(part, supplier), Orders(customer) and PartSupp(part).
The integrity reports retain catalog definitions and verify the four names.
The attachment uses the SQLite file's indexes. Its execution plan may
use different access paths. Engine-specific compression, index structures,
statistics, optimizer choices and PostgreSQL ANALYZE remain in effect.

This policy applies only to prepared, read-only TPC-H data. Keep NOT NULL
on logical keys and validate all eight key sets for duplicates and all
eight relationships for orphans before and after execution. Compare the
typed SHA-256 after conversion and compare Q1–Q22 with SQLite on sampled
parameters. This verifies the data in use but does not enforce PK/FK
constraints on arbitrary future writes. TPC-C and CH schemas are unchanged.

#### Measured outcomes and CH comparisons

For each active component, divide each outcome count by all terminal
operations in the actual measurement window and multiply by 100.
The denominator includes unknown outcomes. Success, expected user abort
(OLTP only), terminal error, concurrency error, SQL timeout and other error
rates are in percent. The last three subdivide terminal errors. An empty
denominator gives a blank rate. An active window with zero successes has
zero goodput and zero analytical coverage where applicable. Successful
latency stays blank without a success. The same rate definitions apply to
individual procedure rows. Timed coverage equals 100 times the number of
distinct successful query types divided by 22. TPC-H sweep completion
and coverage are separate from timed outcomes.

The outcome heatmaps report unweighted means of available trial percentages,
with sample SD and valid repetition count in statistics.csv. T and A denote
active transactional and analytical clients. Grey cells lack observations.
The CH goodput and latency heatmaps use interference.csv, one row per mixed
condition and component or query. Missing ratios retain the underlying
means and valid repetition counts. All plots use non-superseded measured
PASS and PARTIAL attempts. Review retries and partial statuses for bias.

Match CH by campaign, engine, environment, protocol, logical digest, scale,
configured warm-up and measurement duration, seed, rates, weights, retry
policy and relevant client count. The OLAP-only baseline can serve multiple
transactional concurrency levels. Actual elapsed seconds may differ slightly.
Each repetition uses its own observed duration for successful operations/s.
Average valid repetitions independently for each side, including zero
goodput. For both components compute 100 × (1 − mixed mean / isolated mean).
For each query average successful latency within each repetition, then take
the arithmetic mean of those means in milliseconds. Inflation equals
100 × (mixed mean / isolated mean − 1). Require at least one successful
observation on each side for latency and a positive isolated denominator
for every ratio. Positive percentages indicate degradation and negative
percentages indicate improvement. Sparse matches are exploratory. Use the
reported counts alongside query coverage. No paired-trial inference is implied.

#### Server and dataset lifecycle

The pinned PostgreSQL 16.10 image supplies the server and command-line tools.
The runner creates a private UTF-8 cluster with C locale and UTC timestamps.
Trust authentication is limited to this disposable, isolated container with
`network_mode: none`, private socket directory and TCP on 127.0.0.1 only.
Never publish its port or use this configuration for a shared service.
`pg_ctl -w`, `pg_isready`, SQL and a JDBC probe verify startup. The server
stops between PostgreSQL cases so embedded trials have no idle server.

PostgreSQL uses its JDBC dialect and the PostgreSQL DDL for TPC-C and CH. Managed TPC-H uses the shared generic DDL. Fixed-width
character columns become equal-length varchar columns before loading to
preserve unpadded canonical strings. The loader imports canonical SQLite
rows using the same typed conversion as DuckDB. Batch rewriting applies only
to import. It checks ordered logical SHA-256, row counts, key relationships
and order invariants. Each template is analyzed once and closed to connections.
The runner creates disposable databases with `CREATE DATABASE ... TEMPLATE`
for validation and each trial. Both mixed workloads connect to the same clone.
Server initialization, cloning, integrity checks and cleanup occur outside
timed phases. A new invocation rebuilds templates from verified snapshots.
The private cluster resides on the output filesystem and is removed on normal
exit. A hard kill may leave a hidden `.bench-pg-*` directory. Resume creates a
fresh cluster and does not adopt an abandoned one.

Workers use PostgreSQL REPEATABLE READ, DuckDB REPEATABLE READ and SQLite
SERIALIZABLE through JDBC. Isolation and write contention differ between
implementations. PostgreSQL requires fsync, synchronous_commit and
full_page_writes enabled. The runner records WAL level, autovacuum, buffer,
parallelism and work memory settings in the integrity reports. Server defaults
remain in effect. The inspection connection reports the server default READ
COMMITTED. BenchBase sets REPEATABLE READ on each workload connection as
recorded in configuration.xml and execute.stdout.log. PostgreSQL uses the same statement-scoped Q15, CH Q21
formulation and decimal payment arithmetic as the embedded configurations.
Successful query comparison covers the fixed validation parameters only.

#### Measurement and operation

Docker applies a single 2 CPU quota, 4 GiB memory ceiling and zero additional
swap to the complete client, runner and server. PostgreSQL preflight checks
`cpu.max`, `memory.max`, `memory.swap.max` and the resource counters. See
`manifest.json` and `preflight/*/capabilities.json`. This is a shared quota,
without CPU affinity or separate server allocations. Use Docker with cgroup v2.
Loopback includes JDBC serialization and local TCP overhead. It does not model
a remote host. Snapshot preparation and validation can warm OS caches.

The main resource plots use cgroup CPU usage and memory.current, including
page cache, sampled every 0.5 s over the execution process including startup,
warm-up and drain. JVM-only CPU and RSS remain diagnostic columns. Do not
add them to the cgroup totals. PostgreSQL storage uses pg_database_size after
execution and excludes cluster-wide WAL, other databases and templates.
Package energy includes both processes and unrelated host activity. Missing
EMI data is reported as unavailable. See the Windows section below.

Measured raw rows retain SUCCESS, USER_ABORTED, ERROR and UNKNOWN. Failure
Category distinguishes recognized concurrency conflicts, SQL timeouts and
other errors. Unrecognized errors remain in other_errors. Process timeouts
are recorded separately in timed_out. Goodput counts successes only. Failed
and unsupported cases remain in experiments.csv and inclusions.csv. PARTIAL
measurements contribute where the metric is available. Inspect error counts,
missing queries, valid repetitions and superseded attempts before comparing.

For a new campaign, run from the repository root. Start a fresh output root
when changing the image or protocol. Export the same OUTPUT_DIR and EMI settings
in each terminal. Keep the validation runs separate from the main campaign.

```bash
OUTPUT_DIR="$PWD/benchmark-data/smoke" ./run.sh check
OUTPUT_DIR="$PWD/benchmark-data/smoke" ./run.sh quick
export OUTPUT_DIR="$PWD/benchmark-data/four-engine"
mkdir -p "$OUTPUT_DIR"
set -o pipefail
./run.sh standard 2>&1 | tee -a "$OUTPUT_DIR/standard.log"
# Monitor in a second terminal
tail -f "$OUTPUT_DIR/standard.log"
# After an interruption
./run.sh resume 2>&1 | tee -a "$OUTPUT_DIR/standard.log"
./run.sh analysis
```

Budget at least 250 GiB of free local output space plus image space. Initial
embedded trial copies alone are approximately 143 GiB by interpolation from
existing readiness snapshots. Allow for snapshots, transient templates,
database growth, WAL, logs, plots and retries. Check `du -sh "$OUTPUT_DIR"`
and `df -h "$OUTPUT_DIR"`. The 13 h 45 min phase budget excludes all setup,
checks, sweeps, drain, retries and plotting. For planning, 10–40 seconds
of extra work per trial and 4–9 hours for one-time loading, engine verification
and sweeps imply roughly 20–30 hours on a similar host. The SF 1 PostgreSQL
import alone took about 17 minutes. These figures are estimates, not bounds.
Repeated resume attempts can add substantial verification time.

## Direct BenchBase / Compose reference

The commands below run from `benchbase/` and retain the legacy native CH suites in
[benchmark/suites.json](benchmark/suites.json). The direct interface is also useful
for single benchmark debugging. The repository root has a separate legacy Python
and C-generator Compose environment.

## 1. New-machine prerequisites and build

BenchBase is included in the group repository as a regular source directory.
No submodules, subtree tooling, fork, or second clone is required. The original
repository, commit, retained license and modifications are recorded in
[UPSTREAM.md](UPSTREAM.md). The former nested Git metadata/history and working
files were backed up and verified before conversion. Large local validation
artifacts are deliberately ignored and are not needed to build or run.

Install Git and Docker Engine with Compose v2 (or Docker Desktop in Linux-container
mode). Java, Maven, SQLite, DuckDB and Python need no host installation. Prefer
native Linux Docker for final measurements. For campaign disk planning see the four-configuration protocol above. Do not run competing benchmark
containers or unrelated heavy tasks on the measurement host.

Use the repository revision containing the four-engine runner.

```sh
git clone https://github.com/martinagomezmartin/Advanced-Databases-Project-Embedded-Databases.git
cd Advanced-Databases-Project-Embedded-Databases/benchbase
export SOURCE_REVISION="$(git rev-parse HEAD)"
docker compose build benchmark analysis
docker compose run --rm benchmark --check
```

On PowerShell, use
`$env:SOURCE_REVISION = git rev-parse HEAD` instead of `export`. The build records
the group repository revision plus a source SHA-256 manifest covering
the actual integration files, even for a dirty checkout. With no build argument,
the revision explicitly says `unrecorded`; the source/binary hashes still identify
the image. Archive the resulting image ID/digest with the study. Rebuild whenever
source/configuration defaults change; source is copied into the image, not mounted.

Pinned components: Temurin Java **23.0.2+7** (official multi-platform image digest
in Dockerfile), Maven wrapper **3.8.4**, SQLite JDBC **3.47.1.0**, DuckDB JDBC
**1.5.6.0** and PostgreSQL JDBC **42.7.4**. All three profiles build one
shared JAR. Python **3.12.12** runs the benchmark and analysis scripts.
Embedded engines execute inside the JVM. PostgreSQL runs separately in the
same container. All external downloads take place at build time.

## 2. Run an individual experiment

```sh
docker compose run --rm benchmark \
  --engine duckdb --workload olap --scale 1 \
  --duration 120 --warmup 30 --repetitions 3
```

Use `--engine sqlite` for SQLite, and `--workload oltp`, `olap`, or `mixed`.
All three modes use the same schema and snapshot protocol. Mixed has two active
clients by default: one OLTP and one OLAP. Pure modes disable the other workload.

```sh
docker compose run --rm benchmark --engine sqlite --workload mixed \
  --oltp-clients 2 --olap-clients 1 --rate 20 --seed 42 \
  --output /benchmark-data/results/my-study
docker compose run --rm benchmark --help
```

| Option | Default | Meaning |
|---|---|---|
| `--engine` | `duckdb` | `sqlite` or `duckdb` |
| `--workload` | `mixed` | `oltp`, `olap`, `mixed` |
| `--scale` | `1` | Positive integer warehouses; item100k, customers30k/warehouse |
| `--duration` | `60` | Measurement seconds, positive integer |
| `--warmup` | `10` | Warmup seconds, nonnegative integer |
| `--repetitions` | `1` | Each restores a pristine database copy |
| `--oltp-clients` | `1` | Active TPC-C clients in OLTP/mixed |
| `--olap-clients` | `1` | Active analytical clients, default 1 |
| `--rate` | `unlimited` | Positive integer operations/s **per active workload**, or `unlimited` |
| `--seed` | `42` | Integer0..2147483647; same seed/snapshot per comparison |
| `--retry-attempts` | `1` | Maximum attempts, not additional retries; see policy below |
| `--tpcc-weights` | `45,43,4,4,4` | NewOrder, Payment, OrderStatus, Delivery, StockLevel; five nonnegative numbers summing100 |
| `--query-weights` | `3,2,3,2`, then eighteen `5`s | Q1..Q22, 22 nonnegative numbers summing100 |
| `--data-dir` | `/benchmark-data` | Snapshot/cache root; normally leave on the named volume |
| `--output` | `DATA/results` | Results root; choose a persistent mounted path |
| `--dry-run` | off | Validate and print plan/estimate without database work |
| `--check` | off | Probe both JDBC drivers, versions, and LIKE behavior without loading |
| `--consolidate` | off | Regenerate CSVs from retained experiment metadata/raw summaries |

Weights select workload composition. There is no single mixed-workload OLTP/OLAP
percentage: each active workload has its own clients/rate and weighted operations.
Changing only a client's count also changes offered load; record it as a different
configuration. Analytical queries are randomly sampled with those weights, not a
guaranteed round-robin traversal. A short run may not observe every query.

Each experiment prints PASS/PARTIAL/FAIL and its unique ID. Exit0 means every run
passed; exit2 means invalid input, errors, or incomplete measured coverage;
exit130 means interruption. PARTIAL retains valid measurements alongside terminal
errors or zero successful coverage in an active workload. A Java process exiting0
does not imply error-free transactions. Failed runs, logs and databases are retained.

## 3. Quick and standard suites

Check the plan on the destination machine first:

```sh
docker compose run --rm benchmark --suite quick --dry-run
docker compose run --rm benchmark --suite quick
docker compose run --rm benchmark --suite standard --dry-run
docker compose run --rm benchmark --suite standard
```

`quick`: both engines ×3 modes ×scale1 ×one repetition, 30s measurement/5s warmup.
This is an environment check; slow first queries may finish after its measured
window and produce PARTIAL coverage. `standard`: both engines ×3 modes ×scales1,2
×three repetitions, 60s/15s; 36 cases, 45 minutes configured phase time **plus**
preparation, validation, copies, JVM startup and query drain. These are starting
definitions, not a recommended universal statistical sample size.

Definitions live in `benchmark/suites.json`. Edit its defaults/matrix and rebuild,
or mount an external JSON definition read-only (no source changes/rebuild needed):

```sh
docker compose run --rm -v "${PWD}/benchmark/suites.json:/settings/suites.json:ro" \
  benchmark --suite standard --suite-file /settings/suites.json
docker compose run --rm benchmark --suite quick --duration 45 --warmup 10
```

All ordinary CLI options override suite defaults **and matrix fields**; duplicate
configurations after override are deduplicated. A definition has `defaults`, a
`matrix` of nonempty arrays, and `order_seed`. For example add
`"oltp_clients": [1,2]` to its matrix. Validate any increased concurrency on the measurement host. For multiple weight
mixes, use an array of five/22-element arrays. Unknown parameters and invalid
weights fail before loading. Execution order is a seeded shuffle of cases within
each repetition, fully recorded in `plan-*.json`. Experiments execute sequentially.
The estimate is configured phase time, not an upper bound or a load-speed estimate.

## 4. CPU, memory, storage, and Docker effects

Both engines inherit the same Compose settings and the same named volume:

```sh
BENCHMARK_CPUS=4 BENCHMARK_MEMORY=8g docker compose run --rm benchmark --suite quick
```

In PowerShell set `$env:BENCHMARK_CPUS="4"` and `$env:BENCHMARK_MEMORY="8g"` first.
Defaults are2 CPUs and4GiB; memory+swap limit equals memory (no extra swap budget).
Java uses the same fixed128MiB initial/512MiB maximum heap for all configurations.
Container limits include the JVM, native engines, PostgreSQL and runner together. Native engine
allocators/caches and DuckDB internal query threads remain architectural defaults,
not artificially equalized; actual settings and cgroup limits are recorded. An
engine can exceed available resources and fail; preserve the failure, then choose
an adequately sized, documented resource budget for all configurations.

Database files, logs, results, preparation inputs and plots default to the
`benchmark_data` named volume under `/benchmark-data`. They are not written into
the Git checkout, OneDrive, Dropbox, or source-code bind mounts. Keep Docker's own
data root on a local nonsynchronized disk too. Native Linux avoids Docker Desktop's
additional VM, host filesystem sharing and memory-scheduling effects. Docker
limits improve repeatability but do not standardize hardware or guarantee equal
fsync/recovery behavior. Record host CPU/storage, virtualization and Docker version
with the report; do not compare a native-Linux run against a Desktop-VM run as if
the environments were equivalent. These choices follow Docker's documented
[resource settings](https://docs.docker.com/reference/compose-file/services/) and
[named volumes](https://docs.docker.com/reference/compose-file/volumes/).

The suite uses fresh processes but does **not** flush Linux/host page caches.
Snapshot copying and validation warm caches before every run. Describe this as
a restored, cache-warmed protocol, not a cold-cache experiment. Random ordering
reduces order bias without eliminating it. A repetition has normal warmup and
measurement phases; long queries already in flight can extend total wall time.
After measurement the runner allows up to600s for drain/startup; timeout kills
the process and preserves a FAIL with logs, not a successful short measurement.

## 5. Initial data, semantics, and retry policy

For each source-binary/helper version, scale and seed, the runner creates one fresh
SQLite dataset using the existing BenchBase loaders (separate create, TPC-C load,
CH load), then prepares **both** engine snapshots from those same logical rows.
The offline DuckDB copy uses the pinned driver's bulk appender; measured workloads
still use the existing BenchBase procedures/JDBC path. No import timing is used
as a DuckDB-versus-SQLite performance result.
This avoids independently generated clocks and data drift:

- Decimal inputs are rounded to each declared DuckDB schema scale, HALF_UP.
  SQLite numeric affinity can still store binary-real representations; the logical
  snapshot digest compares declared-scale values, not identical file bytes.
  FLOAT columns retain their declared floating-point values; hashes compare typed
  values rather than engine-specific display strings.
- Initial customer/history timestamps are2011-01-01. Initial order time is that
  date plus `(warehouse-1)` days, `(district-1)` hours and `order_id` seconds.
  Non-NULL initial delivery times are the order timestamp plus one day; original
  NULL patterns, amounts, keys and other generated fields are retained. The
  historical analytic date windows remain unchanged. At unusually large scale,
  verify the date distribution still fits those windows.
- SQLite uses JDBC TEXT timestamps with matching millisecond literals and
  `case_sensitive_like=true`, matching DuckDB/PostgreSQL case-sensitive LIKE for
  this ASCII generator domain. A real predicate assertion checks the setting.
- Q8 uses `NULLIF(sum(ol_amount),0)` in both dialects: undefined market share is
  NULL rather than DuckDB NaN. Nonzero-denominator results are unchanged.
- Delivery now keeps SUM and the customer increment as BigDecimal rather than
  round-tripping through Java float. The earlier discrepancy was reproduced at
  high amounts by a focused test, then eliminated in the actual procedure helper
  path for all configurations. No order-selection/commit logic was changed.

Both physical snapshots are fully loaded, logical-digest matched, closed and
checkpointed before being copied. Relevant nonempty WAL/journal files cause a
refusal; a live database is never copied. Before each repetition the runner checks
snapshot hashes, copies the closed file to a new result directory, verifies the
copy's exact file hash, and checks table counts,12 references, order-line/header
totals and next-order consistency. SQLite also runs quick_check/FK checks.
After execution it repeats basic integrity checks without assuming unchanged
transactional row counts. The original snapshot hash is rechecked. Snapshot
preparation/load/import times are retained, but **are not an engine load-speed
comparison**, since data generation is shared through SQLite.

Snapshot identity includes source JAR/helper hashes, data protocol, scale and seed.
Only completed matching snapshots are reused. Incomplete/corrupt snapshots are
preserved and reported, never silently replaced. To start a separate cache use
`--data-dir /benchmark-data/another-cache`. A volume-wide lock prevents overlapping
runs; after a crash, inspect for a live container before removing a stale
`.runner-lock`. Do not run parallel containers against other data roots on the
same host during a controlled study.

Default **retry policy is one attempt for both engines**, with no application
re-execution/backoff. SQLite's existing3000ms busy timeout is retained and recorded;
it is waiting inside an attempt. DuckDB's recognized optimistic row conflict and
SQLite's BUSY terminate as failed operations. The framework calls DuckDB's first
failed conflict a `RETRY` in its attempt histogram, but its final outcome is ERROR;
with one attempt the actual number of re-executions is0. Optional
`--retry-attempts 3` enables the existing asymmetric policy (DuckDB recognized row
conflicts retry, SQLite BUSY does not); do not compare it as equal completion
policy. Retry counters mean failed retryable attempts, including the final one,
not actual subsequent re-executions. Exact measured SQL-attempt counts with
retries enabled are unavailable and exported as missing, not guessed.
Retryable-failure counts and terminal errors can refer to the same operation;
do not sum them as disjoint outcomes. SQL attempts here mean transaction/query
procedure attempts, not the number of SQL statements inside each operation.

## 6. Results and interpretation

```text
/benchmark-data/
  snapshots/<compatibility-key>/
    sqlite.db, duckdb.db, snapshot.json, integrity.json, logs/
  results/
    plan-<unique-id>.json
    <unique-id>-<engine>-<mode>-sN-rN/
      metadata.json          # status, parameters, versions/settings, environment
      configuration.xml
      database.db            # this repetition only; never the baseline
      integrity-before.json, integrity-after.json
      summary.json
      metrics.csv
      raw/                   # all original BenchBase CSV/JSON outputs
      logs/                  # stdout/stderr, exact argv, process exits/resources
    experiments.csv
    transactions.csv
    queries.csv
    resources.csv
    interference.csv
  plots/<unique-id>/          # PNG, SVG, statistics.csv, inclusions.csv
```

`experiments.csv` contains one row per attempted experiment, including FAIL/RUNNING.
OLTP and OLAP have separate throughput/goodput/latency columns. `transactions.csv`
and `queries.csv` contain one row per operation type, including unobserved Q1..Q22
with observed count0 and empty latency fields. `resources.csv` has timestamped
process samples. Regenerate derived CSVs without rerunning workloads with:

```sh
docker compose run --rm benchmark --consolidate
```

Goodput = measured successful operations / actual measured seconds. Operation
throughput includes successful/error/user-aborted measured terminal operations.
With one attempt this is also measured SQL-operation-attempt throughput; with
multiple attempts it is not. Latency mean/median/p95/p99 use **successful raw
samples only**, microseconds converted to milliseconds. P95 requires at least20
successes and p99 at least100; missing values are empty CSV cells/JSON null.
Expected NewOrder invalid-item user aborts are separate from terminal SQL errors.
Full-run histograms include warmup/drain, so they must not be used as measured
success/second. Raw CSV includes each measured final Transaction Status.

Query latency is elapsed time of the real procedure including result consumption. Warmup query counts are not mixed into measured query
latencies. No claim is made that every query executes once in a random short run.
For a single-query study set exactly one query weight to100 and the others to0.

Additional JVM-only sampling uses Linux `/proc/<java-pid>/stat` every0.5s, recording cumulative
CPU seconds and RSS bytes. CPU percent is relative to one core (two fully busy
cores can report200%); mean RSS/peak RSS are observed samples, not a guaranteed
instantaneous peak, allocator size or Java-only heap. The scope includes startup,
warmup, measurement and drain. On unsupported platforms these values are missing,
not0. Database and associated WAL/journal byte sizes are sampled and recorded
after process exit. Do not infer power-loss durability from normal reopen checks.

All experiment identifiers are unique; no repetition overwrites another.
Consolidated CSVs are derived files deliberately regenerated from retained
experiment metadata. Analysis invocations create unique output directories too.
Embedded trial databases persist. PostgreSQL clones are dropped after use. Plan disk capacity
accordingly. Never use `docker compose down -v` on evidence you want to retain:
it explicitly deletes the named volume.

## 7. Generate and export plots

```sh
docker compose run --rm analysis
```

For a custom result root:

```sh
docker compose run --rm analysis \
  --input /benchmark-data/results/my-study --output /benchmark-data/plots/my-study
```

The script exports PNG/SVG goodput, successful latency, per-query time, analytical
time across sizes, mixed OLTP/OLAP completions, terminal error fractions, full-run
retryable conflicts, SQLite BUSY occurrences, CPU, sampled memory, and database
size. Settings and environment keys keep incompatible configurations apart.
Variability is sample SD across available repetition-level metrics, with valid
repetition counts in `statistics.csv` (and n labels on comparison bars). It does
not pool percentiles or compute a percentile of aggregated percentiles.
With one repetition SD is missing and no error bar is drawn; it is not zero variability.

PASS and PARTIAL runs with completed measurements are included; terminal errors
are visible in their own plots. FAIL/RUNNING cases are excluded from performance
averages with explicit reasons in `inclusions.csv`, never silently hidden or
assigned0. Missing observations have no latency bar. Cross-size aggregate query
means depend on the sampled query mix; use matched individual-query plots/weights
for a strong per-query scaling conclusion. These are exploratory report plots,
not confidence-interval significance tests.

Copy results out **after** measurement (destination may be any report directory):

```sh
docker compose run --rm --entrypoint tar benchmark \
  -C /benchmark-data -czf /benchmark-data/study-results.tgz results plots
docker compose create benchmark
docker compose cp benchmark:/benchmark-data/study-results.tgz ./study-results.tgz
docker compose rm -f benchmark
```

This export includes run databases and can be large. Keep the volume until the
archive is checked. For small CSV-only exports use `docker compose cp` on individual
paths after `docker compose create benchmark`. Exporting must not run concurrently
with a performance measurement.

## 8. Troubleshooting and acceptable limits

- **Wrong Compose service/config:** work from `benchbase/`; parent service
  `benchmarks` is the older Python environment. Use `docker compose config` to
  inspect resolved limits/volume mounts without executing experiments.
- **Image build/download failure:** check internet access and free Docker disk;
  the initial build needs Maven Central, apt and PyPI. Java23 is pinned and no
  host JDK is used. Linux amd64 is the primary target; other native JDBC platforms
  require their own functional check. Do not use emulation for final measurements.
- **PARTIAL or SQL errors:** inspect `metadata.json`, terminal outcomes and logs.
  SQLite BUSY in mixed/write concurrency and DuckDB OCC conflicts are expected
  architecture observations, not successful transactions. Do not discard them.
- **No measured OLAP requests:** a slow query may span the short quick window;
  increase duration on the destination machine and check query coverage. It is
  not a zero-millisecond query or missing raw data filled with0.
- **Q15 concurrency:** embedded analytical queries use statement-scoped Q15. Check coverage
  and contention at your configured client count.
- **Incomplete snapshot:** inspect its attempt directory. Resume can create a new attempt
  while preserving failed data. Hash mismatch and nonempty sidecars reject published snapshots.
- **Interrupted run:** the managed Linux campaign lock is released when the process exits.
  The legacy direct runner's `.runner-lock` file can survive a hard kill. Check
  `docker compose ps -a` before recovering a stale legacy lock.
- **OOM/disk full:** failures retain logs; allocate an equal adequate budget for
  both engines. Repeated run databases and per-query raw results use real space.
- **Numeric differences after transactions:** initial declared-scale inputs match,
  Delivery and embedded Payment avoid float balance updates, while other upstream procedures still use float
  parameters and SQLite affinity versus DuckDB fixed decimals can differ slightly.
  Do not claim exact post-workload money identity or certification. Likewise,
  snapshot timestamps are reproducible; live transaction timestamps and concurrent
  schedules are not fixed replay traces.
- **Original pattern domains:** the loader's mostly lowercase strings can make
  uppercase patterns such as Q14's `PR%` return a zero promotional share under the
  shared case-sensitive contract. That is a result value, not evidence that the
  query did not execute; filters are retained rather than tuning the data for it.
- **Architecture parity:** isolation, locking/OCC, physical indexes, cache
  allocators, internal parallelism and durability implementations remain different.
  Both receive the same external resources/storage protocol; those architectural
  differences are the study's subject, not variables to conceal.

Before final experiments on another machine, build/probe, run quick, inspect all
statuses/coverage and generated plots, then select and record a fixed standard
definition/resource budget. This repository does not automatically launch the
standard suite during build or verification.

## Optional Windows CPU package energy

Install the pinned CodeCarbon release in a Windows Python environment from
PowerShell.

```powershell
py -3.12 -m venv "$env:USERPROFILE\benchmark-emi"
$emiPython = "$env:USERPROFILE\benchmark-emi\Scripts\python.exe"
& $emiPython -m pip install codecarbon==3.3.3
```

From the repository root in WSL, set the path to the Windows interpreter and
run the probe before starting a campaign.

```bash
export BENCHMARK_EMI_PYTHON=/mnt/c/Users/YOUR_USER/benchmark-emi/Scripts/python.exe
"$BENCHMARK_EMI_PYTHON" "$(wslpath -w "$PWD/benchbase/benchmark/emi_host.py")" probe
./run.sh quick
# Use ./run.sh standard for a new full campaign or ./run.sh resume to resume it.
```

The probe reports idle and loaded power and the smallest positive increment
observed at 20 ms polling. That increment is an upper bound on the counter's
quantization, since energy accumulates between reads.

For optional emissions estimates supply all four environment variables
before starting the EMI-enabled run. There is no default factor.

| Variable | Required content |
|---|---|
| `BENCHMARK_GRID_GCO2E_KWH` | Verified nonnegative numeric factor in gCO2e/kWh |
| `BENCHMARK_GRID_SOURCE` | Publisher, dataset URL, field, averaging method and retrieval date |
| `BENCHMARK_GRID_REGION` | Geographic boundary, e.g. Belgium (BE) for Brussels |
| `BENCHMARK_GRID_PERIOD` | Exact reference dates and timezone |

For Brussels, prefer the consumption field in [Elia ODS192](https://opendata.elia.be/explore/dataset/ods192/).
This hourly series accounts for imports and exports. For a common historical
factor, choose and archive a complete representative period in advance,
check missing intervals, and document how the average was computed.
An average weighted by electricity consumed differs from a time average.
The [EEA annual generation indicator](https://www.eea.europa.eu/en/analysis/indicators/greenhouse-gas-emission-intensity-of-1-1794221895/greenhouse-gas-emission-intensity-1/)
is a production-based alternative with a different geographical accounting
boundary. Do not mix the two definitions.

The current estimator applies one documented factor throughout a campaign.
A time-specific analysis would instead align UTC energy intervals with the
corresponding Belgian hours, split boundary-crossing intervals and sum
energy × intensity / 3,600,000. That analysis is outside the current runner.
A constant factor keeps the emissions ranking proportional to energy while
hourly factors also depend on the execution schedule.

The estimate in gCO2e equals measured CPU-package joules / 3,600,000 times
the factor. It covers the monitored package including background activity.
It excludes unmonitored electricity use and embodied emissions. Missing
energy or intensity leaves emissions blank. The collector rejects incomplete
metadata with a supplied factor and explicitly labelled fixtures. Rebuilding
CSVs suppresses emissions from legacy records without the required metadata.
The operator must verify the source and value independently. Preserve the
same settings and output directory for resume.

One Windows process samples the CPU package's cumulative EMI counter at
approximately 1 Hz. Session logs are under `benchmark-data/energy/`. Each
attempt stores an `energy.json` with its trial ID, UTC phase boundaries,
interpolated energy, power, and status. Startup, warm-up, measurement and drain
(including export and exit observation) have distinct windows. TPC-H sweep
energy covers its separate JVM invocation including cold and hot queries.
Review the raw session samples using the recorded file and byte offset.

`experiments.csv` uses measurement-window energy for joules per successful
transaction or query. Mixed trials retain package energy with both completion
counts. Zero completions leave the applicable ratio blank. Sweep energy has
its own columns and chart. The collector requires an advancing package
counter at startup. Gaps, missing boundaries and counter resets leave the
affected metrics blank.

The reported timing uncertainty is the sum of the energy increments that
bracket both window boundaries. It bounds interpolation error on an aligned
clock, and excludes Windows/WSL clock offset and hardware measurement error.
The launch handshake estimates the Windows/WSL clock offset and records half
the round-trip time as the initial alignment bound.
Short windows have proportionally
larger uncertainty. Package energy includes background package activity and
excludes other system power rails, battery charging and power supply losses.
Keep the same power profile and comparable background activity across trials.
