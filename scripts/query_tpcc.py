import argparse
import csv
import os
from pathlib import Path
from typing import Any

import apsw
import duckdb


TABLES = (
    "item",
    "warehouse",
    "stock",
    "district",
    "customer",
    "history",
    "orders",
    "order_line",
    "new_order",
)

QUERIES = (
    (
        "Rows per table",
        """
        SELECT 'warehouse' AS table_name, COUNT(*) AS row_count FROM warehouse
        UNION ALL SELECT 'district', COUNT(*) FROM district
        UNION ALL SELECT 'customer', COUNT(*) FROM customer
        UNION ALL SELECT 'history', COUNT(*) FROM history
        UNION ALL SELECT 'orders', COUNT(*) FROM orders
        UNION ALL SELECT 'order_line', COUNT(*) FROM order_line
        UNION ALL SELECT 'new_order', COUNT(*) FROM new_order
        UNION ALL SELECT 'item', COUNT(*) FROM item
        UNION ALL SELECT 'stock', COUNT(*) FROM stock
        ORDER BY table_name
        """,
    ),
    (
        "Warehouse summary",
        """
        SELECT
            w.w_id,
            w.w_name,
            (SELECT COUNT(*) FROM district d WHERE d.d_w_id = w.w_id) AS districts,
            (SELECT COUNT(*) FROM customer c WHERE c.c_w_id = w.w_id) AS customers,
            (SELECT COUNT(*) FROM orders o WHERE o.o_w_id = w.w_id) AS orders
        FROM warehouse w
        ORDER BY w.w_id
        """,
    ),
    (
        "10 highest-priced items",
        """
        SELECT i_id, i_name, ROUND(CAST(i_price AS DOUBLE), 2) AS price
        FROM item
        ORDER BY CAST(i_price AS DOUBLE) DESC
        LIMIT 10
        """,
    ),
    (
        "Average stock quantity by warehouse",
        """
        SELECT s_w_id AS warehouse_id,
               ROUND(AVG(CAST(s_quantity AS REAL)), 2) AS average_quantity
        FROM stock
        GROUP BY s_w_id
        ORDER BY s_w_id
        """,
    ),
    (
        "Orders by delivery status",
        """
        SELECT
            CASE
                WHEN o_carrier_id IS NULL
                     OR TRIM(CAST(o_carrier_id AS TEXT)) = '' THEN 'pending'
                ELSE 'delivered'
            END AS status,
            COUNT(*) AS order_count
        FROM orders
        GROUP BY status
        ORDER BY status
        """,
    ),
    (
        "Undelivered orders by warehouse and district",
        """
        SELECT no_w_id AS warehouse_id,
               no_d_id AS district_id,
               COUNT(*) AS undelivered_orders
        FROM new_order
        GROUP BY no_w_id, no_d_id
        ORDER BY CAST(no_w_id AS INTEGER), CAST(no_d_id AS INTEGER)
        """,
    ),
)


def quote_identifier(identifier: str) -> str:
    return '"' + identifier.replace('"', '""') + '"'


def csv_path(csv_directory: Path, table: str) -> Path:
    path = csv_directory / f"{table}.csv"
    if not path.is_file():
        raise FileNotFoundError(f"Missing generated CSV file: {path}")
    return path


def load_duckdb(connection: Any, csv_directory: Path) -> None:
    for table in TABLES:
        path = csv_path(csv_directory, table)
        connection.execute(
            f"CREATE OR REPLACE TABLE {quote_identifier(table)} "
            "AS SELECT * FROM read_csv_auto(?)",
            (str(path),),
        )


def load_sqlite(connection: apsw.Connection, csv_directory: Path) -> None:
    connection.execute("BEGIN")
    for table in TABLES:
        path = csv_path(csv_directory, table)
        with path.open(newline="", encoding="utf-8") as csv_file:
            reader = csv.reader(csv_file)
            headers = next(reader, None)
            if not headers:
                raise ValueError(f"CSV file has no header row: {path}")

            columns = ", ".join(
                f"{quote_identifier(header)} TEXT" for header in headers
            )
            table_name = quote_identifier(table)
            connection.execute(f"DROP TABLE IF EXISTS {table_name}")
            connection.execute(f"CREATE TABLE {table_name} ({columns})")
            placeholders = ", ".join("?" for _ in headers)
            insert = f"INSERT INTO {table_name} VALUES ({placeholders})"
            connection.executemany(
                insert,
                (
                    tuple(None if value == "" else value for value in row)
                    for row in reader
                ),
            )
    connection.execute("COMMIT")


def print_query_results(connection: Any, engine: str) -> None:
    for title, query in QUERIES:
        cursor = connection.execute(query)
        description = (
            cursor.get_description() if engine == "sqlite" else cursor.description
        )
        print(f"\n{title}")
        print(" | ".join(str(column[0]) for column in description))
        for row in cursor.fetchall():
            print(" | ".join(str(value) for value in row))


def run_duckdb(csv_directory: Path, database_directory: Path) -> None:
    database_path = database_directory / "tpcc.duckdb"
    connection = duckdb.connect(str(database_path))
    try:
        load_duckdb(connection, csv_directory)
        print(f"Loaded CSVs into DuckDB: {database_path}")
        print_query_results(connection, "duckdb")
    finally:
        connection.close()


def run_sqlite(csv_directory: Path, database_directory: Path) -> None:
    database_path = database_directory / "tpcc.sqlite"
    connection = apsw.Connection(str(database_path))
    try:
        load_sqlite(connection, csv_directory)
        print(f"Loaded CSVs into SQLite: {database_path}")
        print_query_results(connection, "sqlite")
    finally:
        connection.close()


def main() -> int:
    data_directory = Path(os.environ.get("BENCHMARK_DATA_DIR", "benchmark-data"))
    parser = argparse.ArgumentParser(
        description="Load generated TPC-C CSVs and run read-only inspection queries."
    )
    parser.add_argument(
        "--engine",
        choices=("duckdb", "sqlite", "both"),
        default="both",
        help="database engine to use (default: both)",
    )
    parser.add_argument(
        "--csv-dir",
        type=Path,
        default=data_directory / "tpcc_data",
        help="directory containing the generated CSV files",
    )
    parser.add_argument(
        "--database-dir",
        type=Path,
        default=data_directory,
        help="directory for the DuckDB and SQLite database files",
    )
    args = parser.parse_args()
    args.database_dir.mkdir(parents=True, exist_ok=True)

    if args.engine in ("duckdb", "both"):
        run_duckdb(args.csv_dir, args.database_dir)
    if args.engine in ("sqlite", "both"):
        run_sqlite(args.csv_dir, args.database_dir)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
