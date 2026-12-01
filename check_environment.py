#!/usr/bin/env python3
"""Check the Python database drivers and database connections for the TPC-C project."""

from __future__ import annotations

import os
import sys
from pathlib import Path


EXPECTED_DUCKDB = "1.5.0"
EXPECTED_SQLITE = "3.51.0"


def status(label: str, message: str) -> None:
    print(f"[OK]   {label}: {message}")


def warning(label: str, message: str) -> None:
    print(f"[WARN] {label}: {message}")


def failure(label: str, message: str) -> None:
    print(f"[FAIL] {label}: {message}")


def ensure_parent(path_value: str, label: str) -> Path:
    path = Path(path_value).expanduser()
    path.parent.mkdir(parents=True, exist_ok=True)
    status(label, f"database directory ready: {path.parent}")
    return path


def check_duckdb() -> bool:
    try:
        import duckdb
    except ImportError as exc:
        failure("DuckDB Python package", f"cannot import duckdb ({exc})")
        return False

    version = duckdb.__version__
    if version != EXPECTED_DUCKDB:
        warning("DuckDB Python version", f"found {version}; expected {EXPECTED_DUCKDB}")
    else:
        status("DuckDB Python version", version)

    db_path = os.getenv("DUCKDB_PATH", "/benchmark-data/duckdb/tpcc.duckdb")
    try:
        path = ensure_parent(db_path, "DuckDB")
        connection = duckdb.connect(str(path))
        connection.execute("CREATE TABLE IF NOT EXISTS _environment_check (id INTEGER)")
        connection.execute("INSERT INTO _environment_check VALUES (1)")
        result = connection.execute(
            "SELECT COUNT(*) FROM _environment_check"
        ).fetchone()[0]
        connection.execute("DROP TABLE _environment_check")
        connection.close()
        status("DuckDB connection", f"read/write test passed ({result} row inserted)")
        return True
    except Exception as exc:
        failure("DuckDB connection", str(exc))
        return False


def check_apsw() -> bool:
    try:
        import apsw
    except ImportError as exc:
        failure("APSW package", f"cannot import apsw ({exc})")
        return False

    apsw_version = apsw.apswversion()
    sqlite_version = apsw.sqlitelibversion()

    status("APSW version", apsw_version)
    if sqlite_version != EXPECTED_SQLITE:
        warning("SQLite engine version", f"found {sqlite_version}; expected {EXPECTED_SQLITE}")
    else:
        status("SQLite engine version", sqlite_version)

    db_path = os.getenv("SQLITE_PATH", "/benchmark-data/sqlite/tpcc.db")
    try:
        path = ensure_parent(db_path, "SQLite")
        connection = apsw.Connection(str(path))
        connection.execute(
            "CREATE TABLE IF NOT EXISTS _environment_check (id INTEGER)"
        )
        connection.execute("INSERT INTO _environment_check VALUES (1)")
        result = list(
            connection.execute("SELECT COUNT(*) FROM _environment_check")
        )[0][0]
        connection.execute("DROP TABLE _environment_check")
        connection.close()
        status("SQLite/APSW connection", f"read/write test passed ({result} row inserted)")
        return True
    except Exception as exc:
        failure("SQLite/APSW connection", str(exc))
        return False


def main() -> int:
    print("TPC-C database environment check")
    print("--------------------------------")

    results = {
        "DuckDB": check_duckdb(),
        "SQLite/APSW": check_apsw(),
    }

    print("\nSummary")
    print("-------")
    for database, passed in results.items():
        print(f"{database:14} {'PASS' if passed else 'FAIL'}")

    if all(results.values()):
        print("\nAll database connection checks passed.")
        return 0

    print("\nOne or more checks failed. Review the messages above.")
    return 1


if __name__ == "__main__":
    sys.exit(main())
