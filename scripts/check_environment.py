import sys

import apsw
import duckdb


EXPECTED_DUCKDB = "1.5.0"
EXPECTED_SQLITE = "3.51.0"


def check_package_version(name: str, actual: str, expected: str) -> bool:
    matches = actual == expected
    result = "OK" if matches else f"expected {expected}"
    print(f"{name}: {actual} ({result})")
    return matches


def main() -> int:
    checks = [
        check_package_version("DuckDB", duckdb.__version__, EXPECTED_DUCKDB),
        check_package_version("SQLite", apsw.sqlitelibversion(), EXPECTED_SQLITE),
    ]

    if not all(checks):
        print("Environment check failed.", file=sys.stderr)
        return 1

    print("DuckDB and SQLite are ready.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
