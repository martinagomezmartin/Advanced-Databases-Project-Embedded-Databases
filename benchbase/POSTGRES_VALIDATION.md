# PostgreSQL baseline validation, 12 December 2026

This report covers integration tests and timing pilots. The 660-trial standard
campaign was **not run**. All new local evidence is under
`benchmark-data/pg-audit/` and is excluded from Git. The tests used the
working tree based on `1c1b429` on Docker Desktop with WSL. The campaign
manifests record source and dependency fingerprints.

## Acceptance checks

| Check | Observation |
|---|---|
| Python | 21 tests passed with `python3 -m unittest discover -s benchbase/benchmark`, including deterministic plans, restoration, resume, limits and energy processing |
| Java | 11 tests passed via JUnitCore in the Maven build environment across TestCampaignFailures, TestDuckDBIntegration, TestSQLiteCHBenchmark, TestEmbeddedLabels and TestSQLiteDateBoundary |
| Standard dry-run | Two matching plans, 660 distinct schedule indices and 660 unique configuration/repetition pairs. The four engines have identical settings after removing the engine field |
| Reduced check | 20 VERIFIED, zero failed or unsupported |
| Reduced quick | 20 PASS, five per engine. All four separate TPC-H sweeps completed 22 queries |
| Resource limits | Docker cgroup v2 reported cpu.max = 200000 100000, memory.max = 4294967296 and memory.swap.max = 0. Every quick case had positive aggregate CPU and memory measurements |
| Windows EMI | RAPL_Package0_PKG advanced during the probe and all 20 quick trials had interpolated measurement energy. The probe recorded 14.25 W idle and 14.80 W under load. This small difference supports a functional check only. Stress and pilot runs without EMI reported unavailable |
| Analysis | PostgreSQL (baseline) appeared in experiments, transactions, queries, resources, statistics and inclusions CSVs and all 23 quick SVGs. Plot generation also produced PNGs. All four partial stress attempts were retained in analysis |
| Recovery | Stopped the PostgreSQL pilot container during trial 2. Resume retained trial 1, reran trial 2, and ran trial 3. All three passed. The interrupted attempt remains visible and excluded as superseded. All four attempts recorded the same canonical hash and initial 30,000 history rows |

A Docker API outage interrupted an initial build and SF 1 snapshot preparation.
Docker was restarted and a fresh preparation succeeded. The incomplete attempt
was preserved. The Maven test provider download was interrupted, so the five
targeted Java classes were run directly with JUnitCore. The entire upstream
Maven test suite was not run.

## Maximum-scale data

The following totals sum the canonical table row counts. The loader requires
the entire typed SHA-256 to match. Prefixes below identify the evidence.

| Benchmark | Scale | Rows | SHA-256 prefix | Relationships checked | SQLite query comparisons |
|---|---:|---:|---|---:|---|
| TPC-C | 8 | 4,092,640 | 2f712eacbe3d | 10 | Not applicable |
| CH | 8 | 4,102,707 | cbcc702c2263 | 12 | 22/22 matched |
| TPC-H | 1 | 8,661,245 | 1f61ad51c09a | 8 | 22/22 matched |

The initial PostgreSQL imports, transaction audits where applicable and
post-run integrity checks passed. Query equality is tested on sampled
parameters before execution. It does not imply full timed coverage.

## Stress results

| Condition | Warm-up / measured seconds | Successful OLTP | Expected aborts | Concurrency errors | Successful OLAP | Status |
|---|---:|---:|---:|---:|---:|---|
| TPC-C, 8 warehouses, 8 clients | 2 / 8 | 1,503 | 11 | 0 | — | PASS |
| CH, 8 warehouses, 8 + 1 clients | 2 / 8 | 753 | 4 | 0 | 0 | PARTIAL |
| TPC-H, SF 1, 1 client | 2 / 8 | — | — | — | 0 | PARTIAL |
| CH, 8 warehouses, 8 + 1 clients | 15 / 60 | 10,148 | 49 | 2 | 7 | PARTIAL |
| TPC-C, 1 warehouse, 8 clients | 2 / 8 | 1,614 | 10 | 767 | — | PARTIAL |

The two short analytical cases had no measured query completions. The
separate SF 1 sweep completed 22/22. The longer CH trial completed seven
queries across six distinct query types. The two high-contention partial
cases had serialization conflicts, with no measured SQL timeouts or other
terminal errors. A partial result is an observation to report. Repeating
partial cases until a clean run can bias comparisons. Keep original status
counts and disclose any selection of later attempts.

## Timing pilot

Three completed TPC-C repetitions per engine, one warehouse, one client,
seed 42, 15 s warm-up and 60 s measurement. CV is sample standard deviation
divided by the mean. Latency CV uses the three repetition means of successful
operations. These are exploratory stability checks only.

| Engine | Successful operations/s by repetition | Goodput CV | Mean latency CV | Ten-second goodput range |
|---|---|---:|---:|---:|
| SQLite | 276.9, 239.9, 279.5 | 8.36% | 8.83% | 31.9–412.3 |
| PostgreSQL | 113.0, 98.1, 102.3 | 7.35% | 7.06% | 89.4–123.7 |

The SQLite pilot used the pre-integration embedded image while Docker builds
were running. The PostgreSQL pilot used the integrated image and included
a restart between completed repetitions. Ten-second bins use successful
raw samples relative to the first recorded start of each repetition.
Do not rank engines from these pilots. Variation is material for small
performance differences, especially within the SQLite runs. There is no
clear common early-window ramp. This design did not vary warm-up duration
or establish steady state. A 60 s mixed window may yield very sparse query
samples. Retain the configured windows and report coverage, repetition
counts and dispersion alongside rates.

## Local evidence index

All paths below are relative to `benchmark-data/pg-audit/`.

| Evidence | Path |
|---|---|
| Plan and meter probe | `dry-run.log`, `emi-probe.json` |
| SQLite pilot | `pilot/campaigns/20261212T171234Z-9253a979ffb7` |
| Check | `validation/campaigns/20261212T174307Z-e502d700ca33` |
| Quick | `validation/campaigns/20261212T174814Z-9eb6addd4364` |
| Maximum scales | `validation/stress/20261212T175519Z-8abf52afad4e` |
| PostgreSQL pilot | `validation/pg-pilot/20261212T183022Z-b20981bcad0a` |
| Follow-up | `validation/targeted/20261212T183701Z-8e83b69f9a09` |

The individual maximum-scale and follow-up configurations are retained in
`validation/stress.json` and `validation/targeted.json`. Intermediate scales,
all concurrency combinations, the full standard wall time and final storage
footprint remain unverified. No live SQL timeout was deliberately induced.
