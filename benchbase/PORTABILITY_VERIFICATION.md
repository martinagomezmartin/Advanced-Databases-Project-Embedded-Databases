# Portable runner: preparation and verification

2026-12-01, Europe/Berlin. This follows the historical
[validation audit](VALIDATION_REPORT.md), reusing its evidence instead of repeating
the full campaign. The current computer was used only for development and short
functional checks. **No definitive performance experiments, commits or pushes.**

## Delivered environment

The standalone environment is under `benchbase/`: `Dockerfile`,
`docker-compose.yml`, `.dockerignore`, `benchmark/run.py`, `PortableData.java`,
`suites.json`, `analysis.py`, pinned analysis requirements, focused tests and
[BENCHMARK_GUIDE.md](BENCHMARK_GUIDE.md). Both main READMEs link to the guide.
The parent Python/C-generator environment is preserved separately.

The Dockerfile builds one BenchBase JAR with both JDBC profiles using the existing
Maven wrapper. Temurin23.0.2+7 and Python3.12.12 image digests were resolved against
the official Docker Hub API and pinned. SQLite JDBC3.47.1.0 and DuckDB JDBC1.5.6.0
remain pinned in the POM. Wrapper CRLF endings are normalized during image build.
The image includes the plugin registry required by BenchBase outside its source
checkout. Docker volumes hold databases, results and logs outside synchronized
source directories. Both engines have identical external CPU/memory/storage limits;
native internal execution/cache/isolation differences remain visible.

## Minimal correctness decisions

| Item | Preparation | Verification / limits |
|---|---|---|
| Shared logical inputs | Generate once through SQLite's existing loaders, canonicalize declared decimals and initial clocks, import identical typed rows into DuckDB | PASS: both full scale-one snapshots have matching typed logical SHA-256; basic counts and12 reference checks pass. Different physical representations are retained. |
| Initial timestamps | Fixed2011 epoch plus warehouse/district/order offsets; delivered initial rows +1day; preserve NULL patterns | PASS: included in shared-data digest; live transactional clocks and scheduling are intentionally not deterministic replay. |
| LIKE | Runner configures SQLite case_sensitive_like=true, aligning the existing ASCII pattern contract with DuckDB/PostgreSQL | PASS: real driver assertions and formerly failing mixed/lowercase fixtures now match. Other collations/Unicode domains are not claimed. |
| Q8 zero denominator | Both SQL definitions use NULLIF(sum,0), returning NULL for undefined share | PASS: formerly failing zero-total fixture now matches. Nonzero expression/filter/join structure is retained. |
| Delivery precision | Keep SQL SUM and customer increment as BigDecimal, remove Java float round-trip | PASS: actual procedure helper methods reproduce former float loss at69999.93 and preserve the corrected balance/count within1e-8 in both drivers. Other upstream float usage and SQLite numeric affinity remain documented limitations. |
| Retries | Default1 attempt for both engines; existing SQLite3000ms busy wait remains | PASS: generated XML and actual metadata record it. Prior Worker rollback/error-accounting tests reused; optional >1 attempts has explicitly asymmetric native behavior. |
| Q15 | Exactly one analytic client; reject larger values before initialization | PASS: CLI validation and short workloads. Mixed SQLite writes can still contend with Q15's DDL; that is reported, not suppressed. |
| Failure reporting | Per-sample final status; measured-only success goodput; preserve full-run counters separately | PASS: focused framework tests, parser regression and actual raw-output crosschecks. Retryable-attempt counters are not summed with terminal failures as disjoint outcomes. |

The full canonical-v2 logical digest was:

```text
bdb5ea8b1e38975ee77b92a621750ea4e0ad1c21c242eeec45bfea32fdc5b6c3
```

It normalizes declared decimal scales, FLOAT values, timestamps and NULLs; it is
not a claim of byte-identical engine files or exact post-workload money identity.
Counts for both engines: warehouse1, district10, item100000, stock100000,
customer30000, history30000, oorder30000, new_order9000, order_line300040,
region5, nation62, supplier10000. Order-line expectation is SUM(o_ol_cnt).

Offline import uses DuckDB's pinned bulk appender and retains the original schema
constraints. Full typed digests and integrity checks gate snapshot publication.
Preparation/load/import times are recorded but are **not a load-speed comparison**.
The measured workload procedures are not switched to an appender or otherwise optimized.

## What actually ran

Local runtime: Windows11, Oracle Java22.0.1 (available host JDK), Python3.12.10 for
the lifecycle/plots. The Docker image targets Java23; the local Maven build used
explicit source/target22 overrides, without changing the project's Java23 POM.
Plot dependencies were installed into an isolated verification directory, including
Matplotlib3.10.0 and NumPy2.2.6. No global Python environment was changed.

| Check | Status | Evidence |
|---|---|---|
| Focused Maven package | PASS | 13 tests,0 failures,0 errors,2 opt-in skips; package succeeded. Not another full regression campaign. |
| Python runner/analysis regressions | PASS | 12 tests: validation, seeded ordering, XML, locking, independent copy/hash restoration, WAL/corruption refusal, failure retention, successful-only latency, Linux proc field positions, missing SD for n1, protocol/control grouping. |
| Both pinned JDBC engines accessible | PASS | SQLite3.47.1 and DuckDBv1.5.6 probe; both report case-sensitive test result0. DuckDB's generic JDBC getDriverVersion says1.0; the actual artifact version is in the recorded filename/hash. |
| Previously failing tiny fixtures | PASS | Mixed-case, lowercase and zero-total fixtures:22/22 actual result/order comparisons each,66 paired comparisons total; all query executions succeeded. Copies were used; archived Phase2 inputs were not modified. |
| Fresh full shared data preparation | PASS | Independent create / TPC-C load / CH load, full paired import, logical digest, counts/references, checkpoint/close and no nonempty WAL/journal at copy. |
| Six short mode cases | PASS/PARTIAL | Both engines ×OLTP/OLAP/mixed,3s measurement/1s warmup, one client per active workload:4PASS,2PARTIAL,0 initialization failures. Short SQLite OLAP/mixed coverage was incomplete; full-run contention remains visible. |
| Final typed bulk helper and repetitions | PASS | Fresh canonical-v2 snapshots and two2s DuckDB OLTP repetitions. Second run reused the compatible baseline; each restored a new copy. |
| Final metadata/CSV path | PASS | One1s OLTP case per engine using the final provenance/grouping fields; paired configuration/environment keys match and source manifests are recorded. |
| Baseline restoration / post-run integrity | PASS | All10 completed runs recorded verified pristine-copy hashes;10 post-workload integrity JSON files report PASS. Original snapshots retained and hash checked. |
| CSV consolidation | PASS |12 selected attempts retained:8PASS,2PARTIAL,2FAIL from the earlier bulk-conversion trial. Separate experiment/transaction/query/resource CSVs; missing data remains missing. |
| PNG/SVG plots | PASS |16PNG +16SVG generated from real functional outputs;12 inclusion records explicitly exclude the2 failed initializations from performance averages. Two representative figures visually inspected; n1 has no SD/error bar. |
| Linux CPU/RSS sampling | PARTIAL | Parser field positions tested; this Windows host has no Linux /proc, so real CPU/RSS readings stay null/empty. Actual Linux/container sampling must be checked on the destination. |
| Docker build / Compose execution | NOT TESTED | Docker CLI unavailable on PATH and at the standard Docker Desktop location. Image tag/digest existence and files checked; no claim that a container was built or executed here. |
| Standard suite / larger scales / definitive performance | NOT TESTED | Standard plan only:36 sequential cases,45min configured phases plus initialization/drain. No standard or definitive experiment executed. |
| Full22-query native result rerun after preparation changes | NOT TESTED | Intentionally reused prior native execution evidence plus shared-input hashes and focused tiny fixtures; no new exhaustive campaign. |

The combined functional output includes two genuine failed initializations before
the appender's FLOAT handling was corrected. They remain FAIL, with logs and
inclusion reasons; they are not recast as successful experiments. Earlier packaging
failure attempts are retained in a separate `data/results` test root. A temporary
disk-full failure was resolved by removing only stale temporary native-library
copies whose complete hash matched the pinned driver, after checking no Java
process was active. No database or audit evidence was deleted.

All local timings and sample plots are **development verification only**. They
must not be used as experimental results or a database performance ranking.
Resource limits/cache state were not controlled as a final experiment here.

## Evidence and exact execution records

Preserved outside cloud-synchronized directories at:

```text
%LOCALAPPDATA%/BenchBaseValidation/portable-20261201-602ab3fd5e/
  verification-summary.json
  development-build/              # Maven/Python checks and build evidence
  final-source-sha256.txt
  source-snapshot/
  check-final.log
  semantic-checks-final/          # three controlled fixture copies/results
  data-final/results/             #12 selected attempts, raw outputs and CSVs
  data-ready/snapshots/           # final canonical-v2 pristine snapshots
  plots-verified/                 # final reviewed PNG/SVG/statistics/inclusions
```

Per-stage `logs/*.command.json` contains exact Java argv/cwd/timeouts;
`*.process.json` contains exits/wall time/resource samples. Metadata retains the
base Git revision33c00473807ebd49304d114a6d769d2d2b2bbb34, actual JAR/helper/dependency
hashes, versions/settings, configuration, clients, seed, durations and repetition.
The final paired runs also record the complete source-manifest fingerprint and
explicit protocol/control identities. The source remains uncommitted.
Raw configurations/logs retain historical absolute paths from the original
`%TEMP%/benchbase-portable-602ab3fd5e` verification location. Relocation preserves
their content; do not rerun archived configurations against those old URLs.

The focused build command was:

```powershell
$env:JAVA_HOME = 'C:/Program Files/Java/jdk-22'
.\mvnw.cmd -B package -P duckdb,sqlite '-Dmaven.compiler.source=22' '-Dmaven.compiler.target=22' '-DbuildDirectory=target/portable-verification/build' '-Dtest=TestPortableSemantics,TestMeasuredOutcomes,TestDuckDBIntegration,TestSQLiteCHBenchmark' '-Dassembly.skipAssembly=true'
python -m unittest discover -s benchmark -p 'test_*.py' -v
```

Local standalone lifecycle invocations used the same `benchmark/run.py` entry point
with an isolated app directory. Mode checks override quick to3s/1s; the repeated
check uses DuckDB OLTP2s/0s/repetitions2; final metadata checks override quick to
OLTP1s/0s/repetitions1 (two engine cases after deduplication). These are not the
default destination quick suite, which is30s/5s. Failed intermediate roots and
both early and final plot versions are retained with distinct names.

## Destination-machine verification and readiness

Publication-layout update, 2026-12-02: BenchBase has been converted into ordinary
source files in the existing group repository. The complete nested Git metadata,
history bundle and working files were backed up and verified before the original
metadata was relocated outside the project. No submodule, subtree or separate fork
is used. The integration is prepared on `integrate-benchbase-duckdb`; committing
and pushing require user approval. See UPSTREAM.md for provenance and the guide
for the group-repository clone command.

The portable setup is prepared for the destination machine. **Its Docker build,
Java23/Linux execution, actual cgroup/resource sampling, volume behavior and
destination performance remain unverified here.** Run the following from the
team's integrated `benchbase/` checkout on that machine:

```sh
export SOURCE_REVISION="$(git rev-parse HEAD)"
docker compose config
docker compose build benchmark analysis
docker compose run --rm benchmark --check
docker compose run --rm benchmark --suite quick --dry-run
docker compose run --rm benchmark --suite quick
docker compose run --rm analysis
```

Inspect statuses, failed/partial coverage, logical input digests, snapshot reuse,
raw outcome counts, CPU/RSS availability, all four CSVs and plots before choosing
the final study definition/resources. Then, on the destination only:

```sh
docker compose run --rm benchmark --suite standard --dry-run
docker compose run --rm benchmark --suite standard
```

Acceptable limits: one analytical client, native isolation/locking/index/cache
differences, normal-close rather than power-loss durability checks, upstream float
parameters outside the corrected Delivery path, nondeterministic live schedules,
random query coverage, and the original fixed analytical date/pattern domains.
These are documented study boundaries, not reasons to build production-grade
cross-engine compatibility or suppress observed architectural differences.
