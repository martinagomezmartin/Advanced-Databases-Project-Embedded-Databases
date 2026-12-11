# DuckDB CH-benCHmark integration

For the automated Docker runner, shared snapshots, current semantic/retry contract
and destination-machine commands, use [BENCHMARK_GUIDE.md](BENCHMARK_GUIDE.md).

Phase 2 audit results and current readiness are in [VALIDATION_REPORT.md](VALIDATION_REPORT.md).
The execution results below describe the earlier integration stage. Phase 2 fixed
measured goodput accounting, added terminal outcomes to raw CSV, made CSV formatting
locale independent, corrected the timestamp header units, preserved Q15's original
exception during cleanup, normalized embedded region/nation label padding, and
aligned SQLite date literals with JDBC text timestamps. Raw CSV now has seven
columns, including `Transaction Status`; older six-column consumers need updating.
Earlier warnings below about missing outcome instrumentation and unfixed goodput
describe the historical binary, not the audited final binary. General cross-engine
semantic equivalence and concurrent analytical execution still have limitations.

## Scope and architecture

This integration targets `tpcc,chbenchmark` in a **single JVM**, with a persistent
local database. It does not claim support for other BenchBase benchmarks or
official TPC-C certification. Existing user additions to `pom.xml` and
`DatabaseType.java` were retained and completed. No commits or pushes were made.

BenchBase registers engine flags in `DatabaseType`. Maven profiles select the
JDBC runtime dependency and distribution classifier. `BenchmarkModule` opens
connections through `DriverManager`, chooses `ddl-<engine>.sql` before the generic
DDL, creates schemas, discovers catalogs through JDBC metadata, and runs loaders.
`StatementDialects` loads `dialect-<engine>.xml`; statements without overrides
retain the Java procedure SQL. Each worker owns a connection, disables autocommit,
sets the configured isolation level, commits successful work, and rolls back
aborts/errors before applying the existing bounded retry policy.

CH-benCHmark does **not** create/load TPC-C automatically. Invoke both plugins in
the order `tpcc,chbenchmark`. TPC-C contributes nine tables and five transaction
types; CH adds region, nation, supplier and Q1–Q22. Loader and worker concurrency
are separate. The sample has one loader thread and one terminal **per workload**
(two terminals in a mixed run).

## Driver and implementation decisions

* Pin: `org.duckdb:duckdb_jdbc:1.5.6.0`, official JDBC driver, successfully resolved
  from Maven Central. Runtime scope and the dependency analyzer allowance preserve
  profile isolation. The existing assembly automatically includes the driver.
* `DUCKDB(true,false)` enables metadata-provided identifier quoting without forcing
  column lists. Sequence adjustment and monitoring prefixes remain disabled.
  The enum entry is appended to preserve existing engine ordinal identifiers.
* `jdbc:duckdb:chbenchmark.duckdb` opens a persistent file relative to the process
  working directory. No unsupported connection properties, credentials, server,
  in-memory mode, Appender shortcut, or engine-specific query tuning are used.
* The pinned driver reports JDBC `TRANSACTION_REPEATABLE_READ` (snapshot isolation)
  and rejects `TRANSACTION_SERIALIZABLE`. The DuckDB configuration uses the
  supported value; SQLite uses its supported serializable setting. This is a
  material isolation difference, not equivalent guarantees.
* Both DuckDB DDL files derive from PostgreSQL, keeping column order, types,
  decimals, nullability, defaults, primary/unique/foreign keys and the explicit
  customer-name index. Identifiers are supplied by the existing loaders; no
  generated identity or sequence is needed. Children are dropped before parents.
* DuckDB does not support the PostgreSQL cascading foreign key actions used here.
  Only `ON DELETE CASCADE` and drop `CASCADE` are removed. Foreign keys remain
  enforced with restrictive parent deletion. The five TPC-C transactions do not
  delete parent warehouse/item/stock/district/customer/order rows. Cascading
  maintenance operations and arbitrary `--clear` operations are outside the
  validated scope. Recreate schemas for a fresh load.
* DuckDB treats CHAR/VARCHAR as variable length strings rather than PostgreSQL's
  padded/fixed-width CHAR semantics. Existing generated strings are preserved.
  Decimal precision is retained; SQLite's numeric affinity is not fixed decimal.
* For TPC-C/CH only, both embedded engines load each loader stage in an explicit
  transaction. Item and warehouse stages, and region/nation/supplier stages,
  commit before dependent loaders are released. This avoids per-row autocommit
  and gives both engines the same stage-level loading atomicity; measured worker
  transactions are unchanged. Other engines/benchmarks retain their lifecycle.
* Both embedded loaders throw rather than merely log failures. BenchBase's
  existing loader executor then exits unsuccessfully; earlier completed stages
  can remain, so inspect cardinalities and recreate before retrying.
* The CH loader deletes embedded supplier/nation/region in dependency order.
* JDBC conflict testing observed SQLState `null`, error code `0`, message
  `TransactionContext Error: Conflict on update!`. Worker retry classification
  recognizes this and the corresponding tuple-deletion conflict only for DuckDB.
  Existing rollback, retry limits, and error/abort accounting remain in place.
  Constraint failures are not reclassified as successful or retryable work.

Official references: [JDBC client](https://duckdb.org/docs/stable/clients/java),
[concurrency](https://duckdb.org/docs/1.5/connect/concurrency),
[driver source](https://github.com/duckdb/duckdb-java),
[SQLite JDBC configuration](https://github.com/xerial/sqlite-jdbc/blob/3.47.1.0/src/main/java/org/sqlite/SQLiteConfig.java).
The actual pinned binary was inspected and tested; the moving stable documentation
can describe a newer driver.

## SQL compatibility audit

All analytical queries use the original Java SQL on DuckDB. No CH dialect file is
needed: EXTRACT, SUBSTRING, ASCII, MOD, timestamp comparisons, aggregates, CASE,
correlated subqueries, EXISTS, IN and outer joins are accepted. No joins, filters,
limits or arithmetic have been removed or optimized.

| Query | Features inspected; DuckDB handling |
| --- | --- |
| Q1 | Timestamp filter, SUM/AVG/COUNT, grouping; unchanged |
| Q2 | Derived minimum-stock relation, joins, MOD, LIKE; unchanged |
| Q3 | Joins, timestamp comparison, grouping/order; unchanged |
| Q4 | Correlated EXISTS, timestamp range; unchanged |
| Q5 | ASCII/SUBSTRING nation mapping, MOD, joins; unchanged |
| Q6 | Timestamp range, BETWEEN, SUM; unchanged |
| Q7 | EXTRACT YEAR, substring, aliases in GROUP BY; unchanged |
| Q8 | CASE market-share ratio, EXTRACT, joins; unchanged |
| Q9 | EXTRACT, aggregation, LIKE; unchanged |
| Q10 | Timestamp comparison, nation mapping, grouped revenue; unchanged |
| Q11 | HAVING with aggregate scalar subquery; unchanged |
| Q12 | CASE counts and delivery timestamp range; unchanged |
| Q13 | LEFT OUTER JOIN, nested grouping; unchanged |
| Q14 | Conditional aggregate ratio and timestamp range; unchanged |
| Q15 | Create revenue0 view, query maximum, drop view; unchanged |
| Q16 | SUBSTRING, COUNT DISTINCT MOD, NOT IN; unchanged |
| Q17 | Derived average quantity and aggregate; unchanged |
| Q18 | Grouped order totals and aggregate subquery; unchanged |
| Q19 | Three OR branches and original price/quantity filters; unchanged |
| Q20 | IN subquery, joined aggregation/HAVING; unchanged |
| Q21 | Correlated NOT EXISTS comparing delivery times; unchanged |
| Q22 | SUBSTRING, scalar average, NOT EXISTS; unchanged |

| Transaction | DuckDB handling |
| --- | --- |
| NewOrder | Override only district and stock reads to omit unsupported FOR UPDATE; keep all predicates, bindings and columns. Optimistic update conflicts abort/retry rather than lock rows. |
| Payment | Original reads, numeric/text updates and history insert. |
| OrderStatus | Original customer lookup, latest-order and line reads. |
| Delivery | Original oldest-new-order lookup/delete and order/line/customer updates. |
| StockLevel | Original next-order lookup and COUNT DISTINCT stock join. |

Payment's warehouse/district additions and Delivery's customer balance addition
cast their parameter to `DECIMAL(12,2)` in the DuckDB dialect. The Java procedures
bind `BigDecimal.valueOf(float)`, which can carry 13–14 decimal places. Sustained
testing exposed DuckDB inferring `DECIMAL(18,13)` for arithmetic and then failing
to cast the existing warehouse balance into that narrow integral range. Casting
the operand to the column's cent scale avoids this inference failure. For a
balance already stored in cents, rounding the operand before addition preserves
the final cent-rounded result. No predicate, column precision or update is removed.
Regression coverage repeats the problematic Payment addition 100 times and
checks Delivery's exact cent result.

The fixed Q15 view name limits analytical concurrency: keep one analytical
terminal. Multiple analytical workers/processes can collide on `revenue0`.
Snapshot isolation also does not replace serializable semantics for arbitrary
concurrent transactions. Higher client counts require separate correctness tests.

## Build and tests

Use the repository's Maven wrapper and a JDK matching the POM (Java 23):

```powershell
.\mvnw.cmd -B clean package -P duckdb
tar -xf target/benchbase-duckdb.tgz -C target
```

In this environment only Oracle JDK 22.0.1 was installed and JAVA_HOME was unset.
Validation therefore used explicit **command-line-only** source/target overrides;
the repository Java requirement was not changed:

```powershell
$env:JAVA_HOME = 'C:\Program Files\Java\jdk-22'
.\mvnw.cmd -B test -P duckdb '-Dmaven.compiler.source=22' '-Dmaven.compiler.target=22'
.\mvnw.cmd -B package -P duckdb '-Dmaven.compiler.source=22' '-Dmaven.compiler.target=22' '-Dtest=TestDuckDBIntegration,TestSQLStmt,TestProcedure,TestTPCCBenchmark,TestTPCCLoader,TestTPCCWorker'
.\mvnw.cmd -B package -P sqlite '-Dmaven.compiler.source=22' '-Dmaven.compiler.target=22' '-Dtest=TestSQLiteCHBenchmark,TestSQLStmt,TestProcedure,TestTPCCBenchmark,TestTPCCLoader,TestTPCCWorker'
```

The opt-in test uses the production loaders at the smallest real TPC-C
scale (one warehouse; a fractional scale does not shrink item/customer counts):

```powershell
.\mvnw.cmd -B test -P duckdb '-Dtest=TestDuckDBIntegration' '-Dduckdb.fullTest=true'
```

Add the same Java 22 overrides if necessary. Temporary databases are deleted by
default. `-Dduckdb.testDatabase=target/validation.duckdb` retains that explicitly
named test database; the opt-in test recreates its benchmark tables.

## Reproduce creation, loading, verification and execution

Run the following inside the extracted `target/benchbase-duckdb` distribution.
`--create` destroys existing benchmark tables, so use a dedicated test database.
Loading into a populated file is not supported. Each stage is deliberately
separate; inspect its logs and database before proceeding.

```powershell
java '-Duser.language=en' '-Duser.country=US' -jar benchbase.jar --help
java '-Duser.language=en' '-Duser.country=US' -jar benchbase.jar -b tpcc,chbenchmark -c config/duckdb/sample_chbenchmark_config.xml --create=true
java '-Duser.language=en' '-Duser.country=US' -jar benchbase.jar -b tpcc -c config/duckdb/sample_chbenchmark_config.xml --load=true
java '-Duser.language=en' '-Duser.country=US' -jar benchbase.jar -b chbenchmark -c config/duckdb/sample_chbenchmark_config.xml --load=true
java '-Duser.language=en' '-Duser.country=US' -cp 'benchbase.jar;lib/*' scripts/EmbeddedCHBenchmarkCheck.java DUCKDB jdbc:duckdb:chbenchmark.duckdb 1 initial
java '-Duser.language=en' '-Duser.country=US' -jar benchbase.jar -b tpcc,chbenchmark -c config/duckdb/chbenchmark_oltp.xml --execute=true -d results/duckdb-oltp
java '-Duser.language=en' '-Duser.country=US' -jar benchbase.jar -b tpcc,chbenchmark -c config/duckdb/chbenchmark_olap.xml --execute=true -d results/duckdb-olap
java '-Duser.language=en' '-Duser.country=US' -jar benchbase.jar -b tpcc,chbenchmark -c config/duckdb/chbenchmark_mixed.xml --execute=true -d results/duckdb-mixed
```

For Linux/macOS, replace the Java classpath separator `;` with `:` and use
`./mvnw` for builds. Paths and file URLs are relative to the working directory.
Close every process using the database before copying, reopening or recreating it.
DuckDB embedded concurrent readers/writers must live in the same process, as the
combined plugin invocation does.

Build/extract SQLite separately (`target/benchbase-sqlite.tgz`). Inside that
distribution, use `config/sqlite/chbenchmark_mixed.xml` for all three create/load
commands above, then verify with:

```powershell
java '-Duser.language=en' '-Duser.country=US' -cp 'benchbase.jar;lib/*' scripts/EmbeddedCHBenchmarkCheck.java SQLITE 'jdbc:sqlite:chbenchmark.sqlite?foreign_keys=on&date_class=TEXT' 1 initial
java '-Duser.language=en' '-Duser.country=US' -jar benchbase.jar -b tpcc,chbenchmark -c config/sqlite/chbenchmark_oltp.xml --execute=true -d results/sqlite-oltp
java '-Duser.language=en' '-Duser.country=US' -jar benchbase.jar -b tpcc,chbenchmark -c config/sqlite/chbenchmark_olap.xml --execute=true -d results/sqlite-olap
java '-Duser.language=en' '-Duser.country=US' -jar benchbase.jar -b tpcc,chbenchmark -c config/sqlite/chbenchmark_mixed.xml --execute=true -d results/sqlite-mixed
```

The verification helper checks nonempty tables, exact initial cardinalities,
order-line totals against order headers, SQLite foreign key enforcement/integrity,
and executes/consumes every analytical query using its actual engine dialect.
Omit `initial` after transactional execution because table counts have changed.
Expected one-warehouse initial counts: warehouse 1, district 10, item 100000,
stock 100000, customer/history/oorder 30000 each, new_order 9000, region 5,
nation 62, supplier 10000. Order lines must equal SUM(o_ol_cnt), between 150000
and 450000, rather than an invented constant.

## Experimental protocol and validity

Both engines' A/B/C configs use scale 1, batch size 128, one loader, one terminal
per workload, randomSeed 42, 10 seconds warmup and 60 seconds measurement.
TPC-C weights are 45/43/4/4/4; Q1–Q22 weights are
3/2/3/2/5/5/5/5/5/5/5/5/5/5/5/5/5/5/5/5/5/5.
A disables CH with a workload-specific `rate=disabled`; B disables TPC-C;
C enables both. Active rates are `unlimited` (closed client loops).
Weights select operation probabilities **within** a workload. They are not CPU
shares, time shares, or an HTAP percentage. Mixed runs have one OLTP and one OLAP
client; report the achieved operation rates and latencies separately.

For independent measurements, recreate/reload before **each** mode and repetition,
or copy a fully closed pristine database. The commands in sequence demonstrate
functionality; they do not produce independent comparative samples. Run engines
sequentially on the same machine, rotate run order, repeat trials, retain raw
latencies/configs/logs, report uncertainty and abort/error/retry rates. Do not mix
these functional smoke results into performance conclusions.

SQLite experimental URLs explicitly enable foreign keys and `date_class=TEXT`.
Without text storage the driver's default numeric timestamps do not match the
existing analytical dialect's datetime/strftime predicates. These options apply
to loader and worker connections alike. Original SQLite samples are unchanged.
SQLite defaults (journal mode, busy timeout, cache, synchronization) and DuckDB
defaults are retained; record their effective settings. SQLite's single-writer
locking may affect mixed runs; no asymmetric WAL or relaxed durability tuning
was introduced. DuckDB can parallelize a query internally; one client is not a
one-core budget. Record CPU use or impose the same external CPU budget on both.

In the validated SQLite mixed run, 17 operations failed with `SQLITE_BUSY`
(14 NewOrder, one Payment, two Delivery). BenchBase's existing SQLite path does
not retry code 5/null SQLState. They were recorded as errors, not successful
transactions, but the CLI still returned exit code 0. Check error histograms and
logs, not just process exit. This is a limitation of the current mixed comparison;
no asymmetric journal tuning, error suppression or globally changed retry policy
was introduced to conceal it.

Remaining validity limits include: wall-clock timestamps differ across loads;
random seeds do not make clock-dependent data identical; many original query
filters end in 2020 and can be unselective/empty with newly generated data;
floating-point versus fixed-decimal results require numeric tolerances; CHAR and
length enforcement differ; native indexes, caches, durability and isolation differ.
Identical inputs and a complete cross-engine result-value comparison are required
before drawing scientific equivalence conclusions. The fixture test checks a
known Q1 result; executing all queries alone is not proof of all result values.

Two inherited measurement issues were observed during validation. With this
machine's Spanish JVM locale, raw CSV start timestamps use a decimal comma,
creating an extra CSV field. All reproduction commands above explicitly select
the same English/US JVM locale for both engines. Confirm that each raw row has
the same field count as its header before analysis. This does not change SQL or
data generation.

Also, `Results.requestsPerSecondGoodput()` divides success histogram counts by
measurement duration, while Worker histograms include warmup work and latency
records only cover measurement. A SQLite validation run had 507 measured requests
but 711 successful operations in its full-run histogram. Its reported goodput
therefore exceeded throughput. Do not treat native goodput or the histogram totals
as measurement-only success rates. Raw latency records also lack outcome status;
measurement-only success/abort/error rates need a separately reviewed upstream
instrumentation fix before publication. This integration preserves existing
metrics behavior and records the limitation instead of claiming corrected values.

## Changed files

* `pom.xml`: complete the existing DuckDB runtime profile/dependency allowance.
* `types/DatabaseType.java`: retain DuckDB flags and preserve prior ordinals.
* `api/Worker.java`: narrowly recognize DuckDB optimistic update/delete conflicts.
* `api/LoaderThread.java`: matching load-stage transactions for embedded TPC-C/CH.
* `benchmarks/tpcc/TPCCLoader.java`, `benchmarks/chbenchmark/CHBenCHmarkLoader.java`:
  propagate embedded load failures; dependency-ordered CH truncation.
* `resources/benchmarks/{tpcc,chbenchmark}/ddl-duckdb.sql`: constrained schemas.
* `resources/benchmarks/tpcc/dialect-duckdb.xml`: two NewOrder locking overrides
  and three explicit monetary-operand casts for Payment/Delivery.
* `config/duckdb/sample_chbenchmark_config.xml`, `config/{duckdb,sqlite}/chbenchmark_{oltp,olap,mixed}.xml`:
  minimal sample and matched experiments.
* `scripts/EmbeddedCHBenchmarkCheck.java`: independent content/query verification.
* `src/test/java/com/oltpbenchmark/api/TestDuckDBIntegration.java`,
  `TestSQLiteCHBenchmark.java`: real-driver tests, conditional on the active profile.
* This document.

## Actual validation results

Validation date: 2026-12-01, Windows x64, Oracle JDK 22.0.1, wrapper Maven 3.8.4.
The initial sandbox run hit Git ownership checking; a process-local safe-directory
exception was used. Java then encountered sandbox `AccessDeniedException` resolving
generated classpaths. Approved execution outside that sandbox resolved this.
These are environment failures, not benchmark successes.

* Full existing suite plus the initial DuckDB tests: **250 tests, zero failures,
  zero errors, six skipped**, BUILD SUCCESS, 6m30s. The full data-load test was
  intentionally opt-in and skipped in this run.
* The initial JDBC tests passed schema recreation, all 12 table metadata,
  Q1–Q22 on empty tables, persistence after reopen, batch inserts, rollback and
  concurrent update conflict detection.
* Full one-warehouse DuckDB test with stage transactions: **21 relevant tests,
  zero failures/errors/skips**, BUILD SUCCESS. The four DuckDB tests (including
  production loading, all 22 queries and all five transaction types) took
  811.868 seconds; the full package command including regression tests took
  16m41s. All initial counts matched. Initial order lines totaled 300040; after
  the five transaction checks the file contained 30001 orders, 30001 history
  rows, 8991 new orders and 300048 order lines, with header/line totals matching.
* The independent standalone checker passed all table/integrity checks and all
  22 queries on both populated files. SQLite's initial order-line count was
  also 300040. DuckDB's checker ran after the five transaction checks; its input
  was therefore slightly different and these query outputs are not a paired
  result-equivalence experiment.
* Final DuckDB monetary/rollback package: **11 tests, zero failures/errors,
  one skipped** (the expensive full reload), BUILD SUCCESS. This includes the
  repeated cent-precision regression, deliberately failed loader-stage rollback,
  and forced production NewOrder invalid-item rollback against loaded data.
* Final SQLite package/regression run: **18 tests, zero failures/errors/skips**,
  BUILD SUCCESS. Tests cover its schema/dialects, foreign keys, text timestamp
  comparisons and failed loader-stage rollback, plus existing TPC-C tests.
* Packaged CLI schema creation succeeded for both engines. Separate SQLite
  CLI TPC-C and CH loads completed, followed by exact cardinality/integrity
  checks; the TPC-C load took 25.28s and CH load 0.54s in this functional run.
  These load times are not controlled performance comparisons.
* SQLite OLTP-only: all five types completed, four NewOrder user aborts, zero
  unexpected SQL errors; 507 measured requests. OLAP-only: completed with zero
  unexpected SQL errors (three measured queries in that run). Mixed: 74 measured
  requests and 17 reported SQLITE_BUSY errors, despite exit code 0. Histograms
  include warmup as described above; exact measured success rates are unavailable.
* The corrected JVM locale produced six CSV columns in the header and every
  row, with zero malformed rows in the SQLite 10s/2s-warmup locale check.
* Earlier full-load attempts were discarded after shared-classpath interference
  and replacement by transactional stage loading. Earlier sustained DuckDB runs
  exposed the Payment decimal inference error (414 Payment errors in OLTP and
  232 in mixed); those failed runs are excluded and motivated the dialect fix.

Final sustained DuckDB runs after the monetary fix used separate copies of the
loaded test database, 10s warmup and 60s configured measurement, with English/US
JVM locale. Every mode exited 0 and reported zero unexpected SQL errors:

| Mode | Measured requests / raw CSV rows | Full-run NewOrder user aborts | Malformed CSV rows |
| --- | ---: | ---: | ---: |
| OLTP | 1270 / 1270 | 7 | 0 |
| OLAP | 1562 / 1562 | 0 | 0 |
| Mixed | 2386 / 2386 | 3 | 0 |

All five transaction types completed during the final OLTP run. Analytical
coverage of every query is established by the independent Q1–Q22 checker, rather
than assumed from random weighted selection. Post-workload integrity checks
passed: DuckDB OLTP had 30639 orders and 306346 lines; DuckDB mixed had 30640
orders and 306394 lines, each matching SUM(o_ol_cnt). SQLite mixed had 30039
orders and 300431 lines with no `PRAGMA foreign_key_check` violations. Failed
SQLite operations therefore did not leave orphan rows in the checked database.

The exact retained-file rollback/monetary validation command was:

```powershell
.\mvnw.cmd -B package -P duckdb '-Dmaven.compiler.source=22' '-Dmaven.compiler.target=22' '-Dtest=TestDuckDBIntegration,TestProcedure,TestSQLStmt' '-Dduckdb.loadedDatabase=target/validation-atomic.duckdb'
```

Create that dedicated input using the opt-in full test with
`-Dduckdb.testDatabase=target/validation-atomic.duckdb`. Counts above refer to
incremental test snapshots; the final class includes additional regression tests
added after the earlier full-suite/full-load runs.

Validation evidence is retained locally in `build-validated.log`,
`package-duckdb-final.log`, `package-duckdb-delivery.log`,
`rollback-duckdb-final.log`, `package-sqlite-delivery.log`,
`target/benchbase-duckdb/` and
`target/sqlite-validation/benchbase-sqlite/` (workload logs, summaries, raw CSV,
per-operation results and saved configurations). Generated files remain ignored
by Git. Functional runs overlapped builds/other validation activity; their timing
must not be used to rank the databases.

## Remaining limitations

* No native JDK 23 build was available here; Java 22 builds used explicit overrides.
  The pinned driver has Java 8 bytecode (class major version 52), compatible with
  the project's Java level, but that is not a substitute for testing the full
  project on JDK 23.
* SQLite mixed execution can report unretried lock failures. Engine comparison
  must account for these failures and the different isolation/concurrency models.
* Native goodput/warmup accounting and raw outcome instrumentation need upstream
  work before measurement-only success/error rates can be reported accurately.
* Full cross-engine result-value equivalence, repeated controlled trials and
  higher concurrency have not been established by these functional checks.
* Cascading maintenance/clear operations and multiple concurrent Q15 workers are
  outside the supported validation scope. Recreate and reload a dedicated file.
