# BenchBase provenance and university-project modifications

This directory is an ordinary source directory in the existing university group
repository, not a Git submodule, subtree, or separate fork.

- Group repository: https://github.com/martinagomezmartin/Advanced-Databases-Project-Embedded-Databases
- Original BenchBase repository: https://github.com/cmu-db/benchbase/
- Original snapshot commit: `33c00473807ebd49304d114a6d769d2d2b2bbb34`
- Upstream commit link: https://github.com/cmu-db/benchbase/commit/33c00473807ebd49304d114a6d769d2d2b2bbb34
- Original branch: `main`.
- Converted to regular parent-repository source: 2026-12-02.

## Attribution and retained source

The upstream [LICENSE](LICENSE), [CONTRIBUTORS.md](CONTRIBUTORS.md), original source
copyright notices, original documentation, sample data and Maven wrapper are
retained. BenchBase was formerly known as OLTPBench and is developed by the
OLTPBenchmark/BenchBase contributors; see the upstream project and contributor
list for attribution. This integration does not claim authorship of the upstream
implementation or alter the licensing of the other group-project directories.

Before removing nested repository metadata, the full Git metadata, a history bundle,
and the modified/source working tree were independently backed up and verified
locally. The original metadata was relocated into that backup, not deleted.
Those backups and generated validation databases/logs are deliberately not published.

## Our modifications

- Embedded DuckDB JDBC registration, pinned dependency/profile, TPC-C/CH schema
  definitions, dialect adjustments, loader transactions/error handling, and
  recognition of optimistic update conflicts; corresponding SQLite configurations.
- Correctness fixes for monetary parameter handling and Delivery's float conversion,
  padded region/nation labels, SQLite timestamp boundaries, LIKE configuration,
  Q8's undefined denominator, and Q15 exception/cleanup handling.
- Explicit measured outcomes, measured-success goodput, locale-independent CSV,
  terminal retry-exhaustion errors and documented retry/concurrency policies.
- A shared Docker image for both JDBC engines, canonical initial data and snapshots,
  automatic configuration/restoration, sequential experiment suites, provenance and
  resource records, separate OLTP/OLAP CSVs and PNG/SVG analysis plots.
- Paired experimental configurations, focused tests/audit utilities, and practical
  [benchmark instructions](BENCHMARK_GUIDE.md), [historical validation](VALIDATION_REPORT.md)
  and [portability verification](PORTABILITY_VERIFICATION.md).

No database server was introduced. This is a university comparison of embedded
architectures, not TPC-C certification or a production-compatibility claim.
Upstream workflows under `.github/` are retained as source references; because
they are nested here, they are not group-repository root GitHub Actions workflows.
