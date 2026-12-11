# DuckDB / SQLite CH-benCHmark correctness validation

This is the historical Phase 2 audit. The later portable runner addresses shared
input/timestamps, LIKE, Q8's zero denominator, Delivery's float conversion, and the
default retry/concurrency contract. See [BENCHMARK_GUIDE.md](BENCHMARK_GUIDE.md) and
[PORTABILITY_VERIFICATION.md](PORTABILITY_VERIFICATION.md) for the follow-up scope
and actual verification. The original findings and evidence below remain unchanged.

Audit date: 2026-12-01, Europe/Berlin. **Readiness: NOT READY for unqualified controlled performance experiments.**
Schema/loading and execution of all 22 queries are verified. All 22 results match on
the case-aligned controlled fixture and the corrected exact-date-boundary fixture.
Additional identical-input fixtures expose unresolved case-sensitive LIKE behavior
and NULL versus NaN arithmetic. Small concurrency increases produce real errors;
Q15's shared view is unsafe for multiple analytical workers. These are reported,
not hidden by changing filters, suppressing exceptions, or loosening tolerances.

This phase performed correctness checks and five-second functional smoke runs.
No definitive performance experiment, commit, push, or deletion of user databases
was performed. PASS means the stated check was executed successfully; PARTIAL
means limited coverage or confounded equivalence; FAIL means an observed check
failed; NOT TESTED means no supporting execution exists.

## Tested source, environment, and evidence

Base Git revision: `33c00473807ebd49304d114a6d769d2d2b2bbb34`, with uncommitted
integration and audit fixes. A base SHA alone does not identify this checkout.
`source-snapshot/`, `final-integration.diff`, `final-git-status.txt`, and
`source-manifest.json` preserve the final files, tracked diff, and hashes.

Raw evidence is retained in `validation-artifacts/phase2-20261201-run1/` (ignored
generated data, outside Maven's cleanable `target`). Logs/configurations retain
their historical absolute paths under `target/validation-phase2-20261201-run1`;
relocation does not rewrite evidence. Reproduction should use a new audit directory
and newly created databases, not mutate the retained inputs.

Windows 11 Home 10.0.26200; Intel i7-1065G7, 4 cores / 8 logical processors;
8,068,828 KiB visible RAM. Oracle JDK 22.0.1 and Maven wrapper 3.8.4. The POM targets
Java 23; every audit build explicitly overrides source/target to 22 for the
available runtime. Java 23 execution is NOT TESTED. Actual metadata reports SQLite
3.47.1 (`org.xerial:sqlite-jdbc:3.47.1.0`) and DuckDB v1.5.6
(`org.duckdb:duckdb_jdbc:1.5.6.0`). `java-version.txt`, `environment-*.json`, and
`dependency-hashes.json` retain details. Both engines use the same frozen BenchBase
JAR and common runtime directory in each stage, including both JDBC drivers.

Fresh scale-one databases use seed 42, batch size 128, one loader thread, persistent
local files, and equivalent weights. Seeds do not freeze wall-clock timestamps,
floating-point storage, concurrent scheduling, or all static generator state.
The paired native datasets have equal counts but are not byte-identical inputs.
Final corrected native files are copies of this audit's untouched fresh baseline;
only CH tables were recreated/reloaded after the label fix. Before/after SHA-256
digests across all nine TPC-C tables are equal for each engine. No previously
benchmarked database supplied a baseline.

| Frozen artifact | SHA-256 | Purpose |
|---|---|---|
| benchbase-initial.jar | bca28b66194ba9af87284c204bd9f329f5df68d4edc81599bdad3e276f07ed2e | Initial fresh load and initial transaction checks |
| benchbase-metrics.jar | 31fcf92e1c60ca99494119bdb0c8439f7ca30d922f905e816b2a52c77470b781 | Outcome/goodput/CSV/Q15 fixes; historical smoke-final |
| benchbase.jar | 44bc99e6483d4b0699b03601caf061d4b274afc1ac83da978be12a04a6848c84 | Final label/date fixes; release queries, transactions, smoke-release |

Functional processes shared a constrained host with other audit work; cache state
was not controlled. Observed JVM working sets are retained per smoke process, not
an independently measured engine memory budget. No timing here supports a database
performance ranking.

## File-by-file implementation audit

Paths below are relative to the repository. D = DuckDB-specific; B = both embedded
engines; G = general framework. Each row describes the final file and its effect
on semantics/fairness. Tests and audit utilities do not enter benchmark scheduling.

| File | Scope | Change / necessity | Semantics and fairness |
|---|---|---|---|
| pom.xml | D | Adds pinned runtime DuckDB profile and dependency-analysis allowance; retains SQLite profile. | Dependency registration only; native driver/version is an experimental variable. |
| src/main/java/com/oltpbenchmark/types/DatabaseType.java | D | Appends DUCKDB(true,false), preserving existing enum ordinals. | Enables JDBC/catalog/batch paths; does not advertise SELECT FOR UPDATE. |
| src/main/java/com/oltpbenchmark/api/LoaderThread.java | B | TPC-C/CH load stage uses explicit transaction; commits before dependency latch release. | Atomic load and visibility fix for both embedded engines; changes loader transaction granularity and load cost. Other benchmarks/engines unchanged. |
| src/main/java/com/oltpbenchmark/benchmarks/tpcc/TPCCLoader.java | B | SQL/IO load failures propagate instead of silently continuing. | Prevents false successful loads, no generated business rule changed. |
| src/main/java/com/oltpbenchmark/benchmarks/chbenchmark/CHBenCHmarkLoader.java | B | Propagates SQL/IO failures; deletes supplier before nation before region; strips right padding only from region/nation names. | Preserves FK order and intended label equality in both embedded engines; exact stored label bytes change equally. Other engines unchanged. |
| src/main/java/com/oltpbenchmark/api/Worker.java | D/G | Recognizes narrow DuckDB row-update/delete conflict messages despite null SQLState; records terminal outcomes; exhausted retries add terminal ERROR. | DuckDB retries change completed-work behavior relative to SQLite BUSY; policy asymmetry must be disclosed. Accounting fixes do not invent successes or change attempt bound. |
| src/main/java/com/oltpbenchmark/LatencyRecord.java | G | Carries final TransactionStatus with each measured sample; retains old overloads as UNKNOWN. | Output instrumentation only; UNKNOWN is never inferred successful. |
| src/main/java/com/oltpbenchmark/Results.java | G | Goodput counts measured SUCCESS samples, guards empty samples/duration. | Removes warmup/full-histogram contamination; does not alter workload. |
| src/main/java/com/oltpbenchmark/util/ResultWriter.java | G | Locale.ROOT numeric CSV; seventh Transaction Status column; epoch-seconds timestamp header corrected. | Output schema compatibility change for six-column consumers; same overhead and output path for both engines. |
| src/main/java/com/oltpbenchmark/benchmarks/chbenchmark/queries/Q15.java | G | CREATE outside cleanup scope; preserve query failure and suppress secondary DROP failure. | Avoids masking errors or dropping another worker view after failed CREATE; successful SQL unchanged, shared-view concurrency limitation remains. |
| src/main/resources/benchmarks/tpcc/ddl-duckdb.sql | D | PostgreSQL-derived nine-table DDL; retain PK/FK/NOT NULL/unique/customer index; remove cascading actions and DROP CASCADE. | Restrictive FK actions differ from PostgreSQL; no cascades needed by tested transactions. No constraint/index removed. Type enforcement differs from SQLite. |
| src/main/resources/benchmarks/chbenchmark/ddl-duckdb.sql | D | Three CH tables, PKs and nation/region + supplier/nation FKs; dependency-safe drops. | No analytic index advantage added; restrictive references retained. |
| src/main/resources/benchmarks/tpcc/dialect-duckdb.xml | D | Remove unsupported FOR UPDATE in district/stock reads; cast three money-update parameters to DECIMAL(12,2). | OCC replaces row locks. Casts avoid inferred-scale overflow from float-derived BigDecimal; preserve target cent precision, not SQLite binary-real values. |
| src/main/resources/benchmarks/chbenchmark/dialect-sqlite.xml | SQLite | Format fixed date literals with strftime millisecond precision matching JDBC TEXT timestamps. | Correct strict cutoff comparisons; original dates, inequalities, joins and aggregates remain. Other numeric/custom date encodings are unvalidated. |
| config/duckdb/sample_chbenchmark_config.xml | D | mixed example; scale1, seed42, loader1, batch128, terminal1, 60s +10s warmup; paired weights. | DuckDB repeatable-read(snapshot); SQLite serializable + foreign_keys=on + date_class=TEXT. Disabled workload rate selects mode. Audit overrides time to5s/warmup0 and terminals1/2. |
| config/duckdb/chbenchmark_oltp.xml | D | OLTP-only; scale1, seed42, loader1, batch128, terminal1, 60s +10s warmup; paired weights. | DuckDB repeatable-read(snapshot); SQLite serializable + foreign_keys=on + date_class=TEXT. Disabled workload rate selects mode. Audit overrides time to5s/warmup0 and terminals1/2. |
| config/duckdb/chbenchmark_olap.xml | D | OLAP-only; scale1, seed42, loader1, batch128, terminal1, 60s +10s warmup; paired weights. | DuckDB repeatable-read(snapshot); SQLite serializable + foreign_keys=on + date_class=TEXT. Disabled workload rate selects mode. Audit overrides time to5s/warmup0 and terminals1/2. |
| config/duckdb/chbenchmark_mixed.xml | D | mixed; scale1, seed42, loader1, batch128, terminal1, 60s +10s warmup; paired weights. | DuckDB repeatable-read(snapshot); SQLite serializable + foreign_keys=on + date_class=TEXT. Disabled workload rate selects mode. Audit overrides time to5s/warmup0 and terminals1/2. |
| config/sqlite/chbenchmark_oltp.xml | SQLite | OLTP-only; scale1, seed42, loader1, batch128, terminal1, 60s +10s warmup; paired weights. | DuckDB repeatable-read(snapshot); SQLite serializable + foreign_keys=on + date_class=TEXT. Disabled workload rate selects mode. Audit overrides time to5s/warmup0 and terminals1/2. |
| config/sqlite/chbenchmark_olap.xml | SQLite | OLAP-only; scale1, seed42, loader1, batch128, terminal1, 60s +10s warmup; paired weights. | DuckDB repeatable-read(snapshot); SQLite serializable + foreign_keys=on + date_class=TEXT. Disabled workload rate selects mode. Audit overrides time to5s/warmup0 and terminals1/2. |
| config/sqlite/chbenchmark_mixed.xml | SQLite | mixed; scale1, seed42, loader1, batch128, terminal1, 60s +10s warmup; paired weights. | DuckDB repeatable-read(snapshot); SQLite serializable + foreign_keys=on + date_class=TEXT. Disabled workload rate selects mode. Audit overrides time to5s/warmup0 and terminals1/2. |
| scripts/EmbeddedCHBenchmarkCheck.java | B | Earlier lightweight JDBC table/FK/all-query check. | Audit-only, no benchmark SQL/index/tuning changes. Counters reflect documented phase boundaries. |
| scripts/EmbeddedCHAudit.java | B | Full schema/data, query capture, fixtures, transaction/digest, Worker conflict, Q15, label, and post-workload checks; normally compiled in API package. | Audit-only, no benchmark SQL/index/tuning changes. Counters reflect documented phase boundaries. |
| scripts/EmbeddedCHCompare.java | B | Typed value multiset equivalence and explicit ORDER BY validation; NULL remains distinct from NaN/zero. | Audit-only, no benchmark SQL/index/tuning changes. Counters reflect documented phase boundaries. |
| scripts/run-embedded-smoke.ps1 | B | Isolates each case on a fresh baseline copy; freezes binary hash; captures actual process exit, stdout/stderr and observed JVM working set. | Audit-only, no benchmark SQL/index/tuning changes. Counters reflect documented phase boundaries. |
| scripts/summarize-embedded-smoke.ps1 | B | Separates full-run histograms and measured CSV outcomes; checks seven columns and recomputes goodput. | Audit-only, no benchmark SQL/index/tuning changes. Counters reflect documented phase boundaries. |
| src/test/java/com/oltpbenchmark/api/TestDuckDBIntegration.java | D | Real DuckDB DDL, JDBC, rollback/conflict/decimal tests; opt-in full load and loaded-database abort checks. | Verification only; opt-in/native availability skips explicitly reported. |
| src/test/java/com/oltpbenchmark/api/TestSQLiteCHBenchmark.java | B/G | Real SQLite schema, all empty queries, TEXT bindings, failed load-stage rollback. | Verification only; opt-in/native availability skips explicitly reported. |
| src/test/java/com/oltpbenchmark/api/TestMeasuredOutcomes.java | B/G | Measured success goodput, German locale CSV, outcomes and retry exhaustion with real HSQL rollback. | Verification only; opt-in/native availability skips explicitly reported. |
| src/test/java/com/oltpbenchmark/api/TestQ15Cleanup.java | B/G | Primary/cleanup exception and failed-create ownership regression checks using JDBC proxies. | Verification only; opt-in/native availability skips explicitly reported. |
| src/test/java/com/oltpbenchmark/api/TestEmbeddedLabels.java | B/G | Real loader verifies Europe/Germany exact equality and 10,000 suppliers for both engines. | Verification only; opt-in/native availability skips explicitly reported. |
| src/test/java/com/oltpbenchmark/api/TestSQLiteDateBoundary.java | B/G | Actual SQLite bound timestamps at .000 and .001 verify strict cutoff behavior. | Verification only; opt-in/native availability skips explicitly reported. |
| DUCKDB_INTEGRATION.md | B | Integration instructions and historical Phase1 findings; points to current audit and output schema. | Documentation only. |
| VALIDATION_REPORT.md | B | This audit, evidence, limitations and readiness decision. | Documentation only. |
| validation-artifacts/.gitignore | B | Keeps large generated evidence out of Git while preserving it locally outside target. | No runtime effect; archive separately when sharing. |

No query filter, join, date range, logical index, PK or FK was removed for speed.
DuckDB DDL removes unsupported referential CASCADE actions; tested operations do
not delete referenced parents. A general-purpose parent-delete cascade is NOT
TESTED and is not equivalent to PostgreSQL. Removing DROP CASCADE is conservative
DDL adaptation; no claim that every removed token was independently proven
unsupported. Invalid-key/uniqueness behavior is covered by real-driver tests;
metadata and orphan checks verify the resulting schema and data, rather than
assuming identical enforcement from matching SQL type declarations.

The source resources contain fixed-width padded labels. PostgreSQL CHAR equality
ignores trailing padding; see [PostgreSQL character-type documentation](https://www.postgresql.org/docs/current/datatype-character.html).
Both embedded engines retain those spaces as significant strings. The observed
pre-fix Europe/Germany exact matches were zero despite one rtrim match each;
post-fix exact matches are one each. `release/labels-before.json` and `labels.json`
retain proof. Normalization is limited to right padding on these two fields;
other strings, comments and internal spaces are preserved.

## Schema and initial data

**PASS:** separate create, TPC-C load and CH load commands exited zero on both fresh
native files. Final corrected CH-only create/load also exited zero. All 12 tables
have expected counts, zero unexpected NULL rows, zero duplicate primary keys,
and zero orphans across all 12 declared FK relationships. History intentionally
has no PK; history coverage/one-row-per-customer checks validate its initial data
instead of claiming PK enforcement. SQLite foreign_keys=1 and foreign_key_check
returns no rows. Full column, constraint, index, setting and check SQL captures
are in each engine's `release/schema-data.json` and `native-invariants.json`.

| Table | Expected | SQLite | DuckDB | Relevant constraints | Status |
|---|---|---|---|---|---|
| warehouse | 1 | 1 | 1 | PK w_id | PASS |
| district | 10 | 10 | 10 | PK (warehouse,district); warehouse FK | PASS |
| item | 100000 | 100000 | 100000 | PK item | PASS |
| stock | 100000 | 100000 | 100000 | PK (warehouse,item); warehouse + item FKs | PASS |
| customer | 30000 | 30000 | 30000 | PK (warehouse,district,customer); district FK; name index | PASS |
| history | 30000 | 30000 | 30000 | No PK by design; customer + district FKs | PASS |
| oorder | 30000 | 30000 | 30000 | PK (warehouse,district,order); customer FK; extra UNIQUE | PASS |
| new_order | 9000 | 9000 | 9000 | PK (warehouse,district,order); order FK | PASS |
| order_line | 300040 | 300040 | 300040 | PK (warehouse,district,order,line); order + stock FKs | PASS |
| region | 5 | 5 | 5 | PK region | PASS |
| nation | 62 | 62 | 62 | PK nation; region FK | PASS |
| supplier | 10000 | 10000 | 10000 | PK supplier; nation FK | PASS |

`order_line` expectation is SUM(o_ol_cnt), independently bounded by 5..15 lines per
initial order (150,000..450,000 overall); both generated 300,040. There are 9,000
allowed NULL carriers and 90,171 allowed NULL delivery dates. Seventeen additional
checks verify identifier domains, initial quantity/amounts, carrier/delivery NULL
patterns, exact per-order line counts/numbering, and history coverage: all PASS.

One early audit-tool assertion wrongly assumed region IDs 0..4; inspection of the
actual resource established 1..5. Its original failure is preserved in
`native-invariants-initial-assumption.json`; the corrected check passes on both
engines. This was an audit assumption error, not a missing database row. The
history coverage check was rewritten from an expensive unindexed NOT EXISTS scan
to equivalent EXCEPT solely in the audit utility; benchmark SQL/indexes did not change.

## All 22 analytical queries

Both native query captures precede any transactional modification of their
baseline. Final native captures use corrected labels. Every query is fully
consumed, not just prepared. Q15 creates/queries/drops its real view. Exact SQL
and typed cell results are retained as `release/native-Q*.sql/json` and analogous
fixture files.

The 146-row controlled fixture uses the full constrained schema: warehouse1,
district1, item24, stock24, customer6, history1, oorder15, new_order2, order_line45,
region1, nation2, supplier24. It includes varied dates (2008/2011), quantities,
amounts, NULLs, joins and anti-joins. It is an analytical fixture, not a TPC-C scale
dataset (three lines per order); transaction validation uses full native data.
All 12 table exports match semantically across engines. It deliberately aligns
pattern case (including uppercase PRb), and therefore does not prove general
case-insensitive equivalence.

Comparison checks typed values as multisets, separately validates declared ORDER
BY keys, normalizes equivalent timestamp/numeric/year representations, and uses
numeric tolerance `1e-6 + 1e-12 * max(abs(a),abs(b))`. NULL is never made equal to
NaN or zero. It checks row widths/counts and retains difference samples. Passing
native rows do not establish native input identity; failed native comparisons
below are PARTIAL for cross-engine semantics because their inputs are confounded.

| Query | SQLite exec / rows | DuckDB exec / rows | Native equivalence | Controlled rows S/D; equivalence | Exact-cutoff rows S/D; equivalence | Observed difference |
|---|---|---|---|---|---|---|
| Q1 | PASS / 15 | PASS / 15 | PASS | 3/3; PASS | 3/3; PASS | None observed within stated tolerance. |
| Q2 | PASS / 1352 | PASS / 1352 | PASS | 12/12; PASS | 12/12; PASS | None observed within stated tolerance. |
| Q3 | PASS / 365 | PASS / 365 | PARTIAL (raw comparison FAIL) | 1/1; PASS | 0/0; PASS | Different load timestamps and binary-real/decimal sums. |
| Q4 | PASS / 11 | PASS / 11 | PASS | 1/1; PASS | 1/1; PASS | None observed within stated tolerance. |
| Q5 | PASS / 5 | PASS / 5 | PARTIAL (raw comparison FAIL) | 2/2; PASS | 2/2; PASS | Binary-real/decimal sums differ. |
| Q6 | PASS / 1 | PASS / 1 | PASS | 1/1; PASS | 1/1; PASS | None observed within stated tolerance. |
| Q7 | PASS / 1 | PASS / 1 | PARTIAL (raw comparison FAIL) | 4/4; PASS | 5/5; PASS | Binary-real/decimal sum differs. |
| Q8 | PASS / 1 | PASS / 1 | PASS | 2/2; PASS | 3/3; PASS | None observed within stated tolerance. |
| Q9 | PASS / 56 | PASS / 56 | PARTIAL (raw comparison FAIL) | 2/2; PASS | 3/3; PASS | Binary-real/decimal sums differ. |
| Q10 | PASS / 21000 | PASS / 21000 | PASS | 5/5; PASS | 5/5; PASS | None observed within stated tolerance. |
| Q11 | PASS / 0 | PASS / 0 | PASS | 12/12; PASS | 12/12; PASS | None observed within stated tolerance. |
| Q12 | PASS / 0 | PASS / 0 | PASS | 1/1; PASS | 1/1; PASS | None observed within stated tolerance. |
| Q13 | PASS / 7 | PASS / 7 | PASS | 2/2; PASS | 2/2; PASS | None observed within stated tolerance. |
| Q14 | PASS / 1 | PASS / 1 | PASS | 1/1; PASS | 1/1; PASS | None observed within stated tolerance. |
| Q15 | PASS / 9999 | PASS / 9999 | PASS | 12/12; PASS | 12/12; PASS | None observed within stated tolerance. |
| Q16 | PASS / 99512 | PASS / 99512 | PASS | 17/17; PASS | 17/17; PASS | None observed within stated tolerance. |
| Q17 | PASS / 1 | PASS / 1 | PASS | 1/1; PASS | 1/1; PASS | None observed within stated tolerance. |
| Q18 | PASS / 9000 | PASS / 9000 | PARTIAL (raw comparison FAIL) | 5/5; PASS | 5/5; PASS | Different load timestamps and sums. |
| Q19 | PASS / 1 | PASS / 1 | PARTIAL (raw comparison FAIL) | 1/1; PASS | 1/1; PASS | 51601938.42014933 versus 51601938.43. |
| Q20 | PASS / 1 | PASS / 1 | PASS | 2/2; PASS | 1/1; PASS | None observed within stated tolerance. |
| Q21 | PASS / 180 | PASS / 180 | PARTIAL (raw comparison FAIL) | 8/8; PASS | 8/8; PASS | Counts differ; late-delivery predicates depend on nonidentical clock-generated timestamps (confounded; exact attribution not proven). |
| Q22 | PASS / 0 | PASS / 0 | PASS | 1/1; PASS | 1/1; PASS | None observed within stated tolerance. |

**PASS:** 22/22 executions per engine, 22/22 case-aligned fixture comparisons,
22/22 corrected exact-cutoff comparisons and declared ordering checks. **PARTIAL:**
native equivalence, with 15 matching and seven failing strict comparisons after
the padding fix makes additional queries nonempty. The earlier uncorrected native
capture had 18 matches; it is retained, not used as final selectivity evidence.
Examples: Q9 SQLite 20198.710418701172 versus DuckDB 20198.71; Q3/Q18 return actual
different loader timestamps. We did not enlarge tolerances to relabel these PASS.

Before the timestamp fix, identical exact-boundary inputs failed Q1/Q3/Q20:
SQLite stored `.000` but compared against a shorter seconds-only literal, making
equal timestamps appear greater lexicographically. Final strftime literals match
the configured TEXT encoding; `boundary-release-comparison.json` verifies all 22
after the fix. The real-driver .000/.001 regression test also passes.

Additional identical-input adversarial fixtures preserve unresolved discrepancies:

| Fixture | Status | Actual disagreement | Interpretation |
|---|---|---|---|
| Mixed case | FAIL, 7/22 | Q2,Q8,Q9,Q16,Q17,Q19,Q20; e.g. Q2 12 vs8 rows, Q16 17 vs19 | SQLite's default ASCII LIKE folds case; DuckDB LIKE distinguishes case. No collation/SQL rewrite applied. |
| Lowercase item data | FAIL, 1/22 | Q14 25.227812055054578 vs0 | Original uppercase PR% literal matches lowercase native-generator-domain strings only in SQLite. |
| Zero order-line amounts | FAIL, 1/22 | Q8 SQLite NULL vs DuckDB NaN | Zero-denominator arithmetic differs. NULL is not coerced away. |

Each fixture has matching exports across all 12 input tables. Other queries pass
in those variants. These captures predate only the label/date fix; their names
were already unpadded and dates were away from cutoffs, so the identified pattern
and arithmetic differences remain applicable. Broader domains, Unicode collations,
all numeric boundaries, and all NULL combinations are NOT TESTED. Fixed original
date bounds (2007/2010/2020) leave some native queries empty; nonempty controlled
fixtures supply coverage, but future performance data needs a documented date protocol.

## Transaction effects, rollback, and accounting

The initial real public TPC-C procedure runs on separate full-native copies verify
all five operations, full-table/all-column SHA-256 equality after explicit
rollback, committed count/aggregate changes, and persistence through another
connection. A forced production invalid-item NewOrder abort leaves the entire
database digest unchanged on both engines. These tests bypass random workload
selection to ensure every operation executes. A strict final-binary rerun is
retained separately in `transactions-release/` (results below); initial v1 used
one-cent tolerance for customer-balance checks, so it is not proof of exact
decimal equivalence.

| Operation | Verified effects in initial full-native run | Initial status |
|---|---|---|
| NewOrder | +1 header, +1 pending order, +8 lines; district next ID +1; stock order count +8, quantity -40, YTD +40; header/line invariant | PASS both |
| Payment | +1 history/payment count; warehouse/district/history increments agree; customer balance opposite within stated cent tolerance | PASS both; monetary representation PARTIAL |
| OrderStatus | Executes procedure, full digest unchanged on rollback and committed read-only call | PASS both for read/no-write behavior |
| Delivery | Deletes ten oldest pending orders (2101, one/district), updates 106 delivery dates and ten customer counters/balances | PASS both within initial cent tolerance |
| StockLevel | Executes procedure; full digest unchanged for read-only call | PASS both for read/no-write behavior |

Read-only returned business fields are not all independently rederived by this
audit: complete correctness of their private result handling remains PARTIAL.
Actual initial SQLite Payment amount is 3416.439941406 rather than DuckDB 3416.44;
SQLite Delivery balance increment is 548945.457031250 rather than DuckDB 548945.46.
This follows existing float bindings and SQLite numeric affinity versus DuckDB
fixed decimals. The audit does not claim exact cross-engine money identity.

| Engine | Final-binary operation | Strict check | Rollback digest | Failure |
|---|---|---|---|---|
| sqlite | NewOrder | PASS | True | None |
| sqlite | Payment | PASS | True | None |
| sqlite | OrderStatus | PASS | True | None |
| sqlite | Delivery | FAIL | Not established for failed case | java.lang.AssertionError: delivery balance |
| sqlite | StockLevel | PASS | True | None |
| duckdb | NewOrder | PASS | True | None |
| duckdb | Payment | PASS | True | None |
| duckdb | OrderStatus | PASS | True | None |
| duckdb | Delivery | PASS | True | None |
| duckdb | StockLevel | PASS | True | None |

The final helper tightens customer-balance checks to 1e-6. Any strict failure above
is retained as FAIL, even if the earlier cent-level test passed. The helper catches
failures to finish remaining operations; consult per-case JSON rather than process
exit alone. Its connection closes/rolls back a failed uncommitted case. This is
representation-sensitive validation, not an excuse to round or rewrite the workload.

Real Worker probes separately verify success, injected nonretryable SQL failure
after an UPDATE, user abort, actual two-connection write conflict, and exhaustion
of three injected serialization-failure attempts. Both engines' five probe checks
PASS: failures/aborts leave value0, success leaves value1, and no failed operation
is counted successful. DuckDB's real null-SQLState row conflict is recognized,
rolled back and retried once, then succeeds. SQLite's real SQLITE_BUSY (code5,
null SQLState) rolls back and ends ERROR without a framework retry. Exhaustion
produces attempts3/retryable-failures3/terminal-ERROR1/SUCCESS0, not three successes.
`final-workers/worker-accounting.json` preserves attempts and terminal statuses.

Retry counters count failed retryable attempts, not the exact number of subsequent
re-executions: with three failed attempts there are only two re-executions. The
configured maxRetries=3 currently bounds attempts. No retry/backoff policy was
changed to erase an architectural difference or produce nicer results.

**PASS:** measured goodput is now measured SUCCESS / measured duration, verified
against raw output in each final smoke case and by a regression with a deliberately
large full-run/warmup histogram. Failed/aborted samples retain their status.
Throughput and aggregate latency still describe all sampled outcomes; successful
latencies require filtering raw CSV by SUCCESS. CSV numbers use Locale.ROOT even
under German locale. Raw CSV has seven columns and its start time is epoch seconds,
as the corrected header states. Legacy Java sampling overloads remain UNKNOWN.

Q15 forced two-connection tests reproduce real SQLite BUSY and DuckDB catalog
write-write contention; the owning view remains intact and the primary exception
survives cleanup. **PARTIAL:** shared `revenue0` still prevents reliable concurrent
analytical execution. Cleanup correctness is fixed; changing view naming or query
shape would require a separately reviewed benchmark change and was not done here.

## Short functional workload matrix

Each case uses a separate copy of the corrected pristine native baseline, the
final frozen binary, 5-second measurement / zero warmup, scale1/seed42, unlimited
rate, and the same weights. Client count is **per workload**: mixed c1 has two
active clients total; mixed c2 has four. Disabled workload workers may still exist
but do not issue that workload's transactions. Long operations can finish outside
the measured window, so measured N can be zero while full-run success is nonzero.
These are functional checks, not throughput comparisons.

S/E/A/R below are full-run completed successes / terminal SQL errors / user aborts /
failed retryable attempts. M is measured samples only. SQLException-line counts
are diagnostic log occurrences, not necessarily distinct failed transactions;
the raw stdout/stderr retain messages, causes and suppressed exceptions.

| Engine | Mode | Clients/workload | Exit | M | S | E | A | R | SQL exception lines | Status |
|---|---|---|---|---|---|---|---|---|---|---|
| sqlite | oltp | 1 | 0 | 276 | 354 | 0 | 1 | 0 | 0 | PASS |
| sqlite | olap | 1 | 0 | 0 | 3 | 0 | 0 | 0 | 0 | PARTIAL (no measured coverage) |
| sqlite | mixed | 1 | 0 | 2 | 5 | 3 | 0 | 0 | 3 | PARTIAL |
| sqlite | oltp | 2 | 0 | 328 | 362 | 14 | 3 | 0 | 14 | PARTIAL |
| sqlite | olap | 2 | 0 | 0 | 1 | 1 | 0 | 0 | 1 | PARTIAL |
| sqlite | mixed | 2 | 0 | 1 | 4 | 6 | 0 | 0 | 6 | PARTIAL |
| duckdb | oltp | 1 | 0 | 35 | 43 | 0 | 0 | 0 | 0 | PASS |
| duckdb | olap | 1 | 0 | 66 | 74 | 0 | 0 | 0 | 0 | PASS |
| duckdb | mixed | 1 | 0 | 104 | 122 | 0 | 0 | 0 | 0 | PASS |
| duckdb | oltp | 2 | 0 | 115 | 125 | 7 | 2 | 21 | 0 | PARTIAL |
| duckdb | olap | 2 | 0 | 177 | 206 | 3 | 0 | 0 | 3 | PARTIAL |
| duckdb | mixed | 2 | 0 | 164 | 198 | 5 | 0 | 14 | 1 | PARTIAL |

`smoke-release-summary.json` also retains measured SUCCESS/ERROR/USER_ABORTED/etc
counts, malformed-row count, independently checked goodput, observed peak JVM
working set and wall time. Every case retains config.xml, stdout.log, stderr.log,
and BenchBase result CSV/JSON under `<engine>/smoke-release/<mode>-cN/results/`.
Exit0 alone does not mean SQL-error-free or complete measured coverage. Historical
`smoke/` has invalid process telemetry from an Oracle launcher shim (null exit/
unrepresentative memory); `smoke-final/` corrects telemetry but predates label/date
fixes. Neither is silently substituted for this final matrix.

Final SQLite warning stacks identify SQLITE_BUSY/code5. Final DuckDB analytical
warning stacks identify catalog write-write conflicts on revenue0; row-conflict
retries are normally DEBUG-level and may have no warning stack. Consequently an
SQL-exception-line count of zero does not establish zero SQL exceptions: retry
histograms, terminal outcomes and the real-conflict probe supply additional
evidence. The final matrix has no UNKNOWN or residual RETRY terminal samples.

| Engine | Post-workload case | Checks | Violations | Status |
|---|---|---|---|---|
| sqlite | mixed-c1 | 15 | 0 | PASS |
| sqlite | mixed-c2 | 15 | 0 | PASS |
| sqlite | olap-c1 | 15 | 0 | PASS |
| sqlite | olap-c2 | 15 | 0 | PASS |
| sqlite | oltp-c1 | 15 | 0 | PASS |
| sqlite | oltp-c2 | 15 | 0 | PASS |
| duckdb | mixed-c1 | 15 | 0 | PASS |
| duckdb | mixed-c2 | 15 | 0 | PASS |
| duckdb | olap-c1 | 15 | 0 | PASS |
| duckdb | olap-c2 | 15 | 0 | PASS |
| duckdb | oltp-c1 | 15 | 0 | PASS |
| duckdb | oltp-c2 | 15 | 0 | PASS |

Post-workload checks cover all 12 FK relationships plus per-order line count and
numbering, district next-order ID versus max header ID, and pending-order NULL
carrier consistency. Exact check SQL is retained per case. They are consistency
checks, not a full serializability proof or exhaustive TPC-C consistency suite.

## Fairness and threats to experimental validity

| Item | Observed configuration / distinction | Classification and implication |
|---|---|---|
| Source/runtime/input scale | Same paired frozen JAR, Java22, common dependencies, scale1, seed42, batch128, loader1 | PASS for paired setup; native clock-generated data identity PARTIAL. Freeze exact source + data before performance. |
| Isolation | SQLite SERIALIZABLE with read_uncommitted0; DuckDB REPEATABLE_READ snapshot | Inherent model difference; JDBC names do not prove identical anomaly guarantees. Full serializability/litmus suite NOT TESTED. |
| Locking/concurrency | SQLite rollback journal and single writer; DuckDB OCC update conflicts | Inherent difference. DuckDB SELECT FOR UPDATE removal is necessary adaptation; real conflicts tested. One JVM/process per file. Multiprocess writers NOT TESTED. |
| Retry policy | DuckDB narrow row-conflict retry added; SQLite BUSY not retried; same bounded attempt count | Integration-introduced asymmetry, PARTIAL fairness. Must choose/document the experiment's transaction completion/retry contract, not silently equate attempt throughput. |
| Constraints | 11PKs, history deliberately none; 12FKs, OORDER unique, NOT NULL; foreign_keys=on SQLite | PASS for metadata/content checks; restrictive DuckDB actions differ from PostgreSQL CASCADE. No weakening for speed. |
| Indexes | Same declared logical PK/unique/name index and CH PKs; engine internal structures differ | Logical declarations PASS; physical ART/B-tree/index use inherently differs. No performance index tuning. |
| Internal threads | DuckDB threads8; SQLite ordinary query execution differs | Inherent execution strategy with defaults, not equal total CPU parallelism. Explicit experiment policy needed; don't call client1 single-core. |
| Client threads | Terminal1 then2 per workload, same workload weights/rates | PASS configuration parity; mixed has twice as many active clients as a single-workload case. |
| Numeric/text semantics | DuckDB fixed decimals/variable strings; SQLite numeric affinity/binary-real + default LIKE folding | Inherent behavior plus existing Java float bindings. Exact native data equality FAIL; controlled canonical fixtures PASS in stated domain only. |
| Labels/timestamps | Both embedded label padding normalized; SQLite TEXT dates + millisecond literals | Integration corrections applied transparently; custom date formats/numeric date storage NOT TESTED. |
| Memory | DuckDB default memory_limit6.2GiB; SQLite cache_size -2000 (KiB convention); Java WS captured | Different defaults, not normalized resource budgets. PARTIAL fairness; WS is not complete engine/cache memory or a hard limit. |
| Persistence | SQLite journal_mode=delete, synchronous2, page_size4096, busy_timeout3000ms; DuckDB checkpoint_threshold16MiB, persistent file | Normal close/reopen persistence PASS; power-loss/crash durability and fsync equivalence NOT TESTED. Busy timeout affects latency independently of framework retries. |
| Caches/storage | Same host and local OneDrive-backed workspace; no OS cache flush or randomized run order | PARTIAL, unsuitable for performance conclusions. Background syncing/AV/host load and cache warming unmeasured. |
| Query domains | Original hardcoded dates and strings retained; some native result sets empty | Controlled fixtures cover nonempty outputs; representative future performance selectivity needs a documented fixed data/date protocol. |
| Q15 | Shared persistent revenue0 view; concurrent creation fails in both engines | Existing benchmark limitation. Multiple analytical workers PARTIAL; use a declared supported configuration or separately validate a semantic-preserving concurrency fix. |
| Output | Measured goodput/outcomes and locale fixed equally | PASS final CSV/goodput checks. Seven-column schema requires downstream updates; latency aggregates still mix outcomes. |
| Scale/platform | One warehouse, Windows/JDK22, short checks | Larger scale, Linux, Java23, long-run stability, recovery and certification NOT TESTED. |

## Regression verification and commands

Full suite after accounting/Q15 fixes: **261 tests, 0 failures, 0 errors, 7 skipped**,
BUILD SUCCESS (`regression.log`, `regression/surefire-reports`). This predates the
last label/date fixes. Final targeted package after those fixes: **17 tests,
0 failures, 0 errors, 2 skipped**, BUILD SUCCESS (`build-datafix.log`, reports under
`build-datafix/surefire-reports`). Both native drivers were enabled. Skipped opt-in
tests are not claimed as executed; the separate audit performs full native loads
and actual transactions. No claim of a final full 264-test suite run is made.

Commands use repository working directory. Maven and Java needed execution outside
the restricted filesystem sandbox to resolve the existing Java dependencies; this
did not authorize Git publication or alter test scope. Build commands actually run:

```powershell
$env:JAVA_HOME = 'C:\Program Files\Java\jdk-22'
.\mvnw.cmd -B test -P duckdb,sqlite '-Dmaven.compiler.source=22' '-Dmaven.compiler.target=22' '-DbuildDirectory=target/validation-phase2-20261201-run1/regression'
.\mvnw.cmd -B package -P duckdb,sqlite '-Dmaven.compiler.source=22' '-Dmaven.compiler.target=22' '-DbuildDirectory=target/validation-phase2-20261201-run1/build-datafix' '-Dtest=TestEmbeddedLabels,TestSQLiteDateBoundary,TestMeasuredOutcomes,TestQ15Cleanup,TestSQLiteCHBenchmark,TestDuckDBIntegration'
```

Exact fully expanded initial create/load commands are retained in each engine's
`commands.txt`; exact fully expanded smoke Java invocations are in
`commands-smoke.txt` (all stages, in execution order). Configurations specify full
database URLs and parameters. The final-stage invocations use this pattern (R is
the historical absolute audit directory, e is sqlite/duckdb, and URL comes from
that case's retained config.xml):

```powershell
$R = Join-Path (Get-Location) 'target/validation-phase2-20261201-run1'
$cp = "$R/classes-release;$R/bin/benchbase.jar;$R/runtime/*"
javac -proc:none -cp "$R/bin/benchbase.jar;$R/runtime/*" -d "$R/classes-release" scripts/EmbeddedCHAudit.java scripts/EmbeddedCHCompare.java
# Separate initial commands: -b tpcc,chbenchmark --create=true;
# then -b tpcc --load=true; then -b chbenchmark --load=true.
# On new native-fixed copies only, rebuild the three CH tables with final loader:
java '-Duser.language=en' '-Duser.country=US' -cp $cp com.oltpbenchmark.DBWorkload -b chbenchmark -c "$R/$e/release/config.xml" --create=true
java '-Duser.language=en' '-Duser.country=US' -cp $cp com.oltpbenchmark.DBWorkload -b chbenchmark -c "$R/$e/release/config.xml" --load=true
java '-Duser.language=en' '-Duser.country=US' -cp $cp com.oltpbenchmark.api.EmbeddedCHAudit validate $e $url "$R/$e/release"
java '-Duser.language=en' '-Duser.country=US' -cp $cp com.oltpbenchmark.api.EmbeddedCHAudit invariants $e $url "$R/$e/release"
java '-Duser.language=en' '-Duser.country=US' -cp $cp com.oltpbenchmark.api.EmbeddedCHAudit queries $e $url "$R/$e/release" native
java -cp $cp EmbeddedCHCompare "$R/sqlite/release" "$R/duckdb/release" native "$R/native-release-comparison.json"
powershell.exe -NoProfile -ExecutionPolicy Bypass -File scripts/run-embedded-smoke.ps1 -AuditRoot $R -RepositoryRoot (Get-Location).Path -RunPrefix smoke-release -NativeStem native-fixed -JavaExecutable 'C:\Program Files\Java\jdk-22\bin\java.exe'
powershell.exe -NoProfile -ExecutionPolicy Bypass -File scripts/summarize-embedded-smoke.ps1 -AuditRoot $R -RunPrefix smoke-release
```

Other audit modes actually executed are `fixture`, `fixture-case`, `fixture-lower`,
`fixture-zero`, `fixture-boundary`, `export`, `labels`, `fingerprint`, `transactions`,
`workers`, `q15`, and `post`. Compile the helper normally (not Java source-file
launching) to keep it in the same classloader/package as protected BenchBase APIs.
Final transaction/post checks use `classes-post`; earlier stage compiled classes
are retained too. Fixtures/cases are created at new URLs, then query captures and
the comparator are invoked with their corresponding prefixes. `generate-report.py`
assembles this report from raw JSON and retains its inputs; manifests identify
final source. Reproduction must not overwrite archived case directories: the smoke
runner deliberately refuses reuse. For a fresh audit, replace R, regenerate configs
with the new URLs, and independently create/load both databases before any workload.

## Fixes and readiness decision

Applied correctness fixes: measured-only success goodput; terminal outcome CSV;
locale-independent CSV and correct timestamp units; explicit terminal failure on
retry exhaustion; Q15 exception/ownership-safe cleanup; embedded label padding;
SQLite strict date-cutoff literals. Existing DuckDB conflict/loader/decimal fixes
were audited and exercised. No speculative performance optimization was applied.

**NOT READY for unqualified controlled performance experiments.** Before running
them, establish the common data/date and result-semantics contract (especially
Q14 LIKE and Q8 NULL/NaN), decide how numeric representation differences will be
reported, explicitly document the asymmetric retry contract, and choose a supported
analytical concurrency configuration or validate a Q15 concurrency correction.
Then fix a reproducible snapshot and resource/cache/durability protocol and rerun
the affected correctness checks. The present integration is usable for the stated
single-process functional validation; successful execution alone is not evidence
of universal equivalence or fair performance. Raw failures and partial results
remain available for review.
