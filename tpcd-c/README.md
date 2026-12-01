# TPC-C Sample Data Generator

This project contains `tpcc_load.c`, a standalone C program that
generates CSV data for loading into **DuckDB** and **SQLite**.

The generator is an educational CSV-based adaptation of the **TPC-C
v5.11** sample load program in **Appendix A.6**, using the initial
database population rules in **Clause 4.3** as its reference. It is not
the official benchmark kit and does not, by itself, make a benchmark run
TPC-C compliant or certified.

## 1. Requirements

-   A C compiler such as GCC or Clang
-   A terminal (Linux, macOS, or WSL recommended)

Check that GCC is installed:

``` bash
gcc --version
```

## 2. Compile the generator

Place `tpcc_load.c` in your working directory, then run:

``` bash
gcc -std=c11 -O2 -Wall -Wextra -pedantic tpcc_load.c -o tpcc_load
```

This creates the executable `tpcc_load`.

## 3. Generate the CSV data

Run the program with:

``` bash
./tpcc_load [warehouses] [seed] [output_directory]
```

Arguments:

  ------------------------------------------------------------------------
  Argument              Meaning                                    Default
  --------------------- --------------------- ----------------------------
  `warehouses`          Number of warehouses                           `1`
                        to generate (must be  
                        at least 1)           

  `seed`                Random-number seed;                        `12345`
                        reuse it to reproduce 
                        the same generated    
                        data                  

  `output_directory`    Directory in which                     `tpcc_data`
                        the CSV files are     
                        written               
  ------------------------------------------------------------------------

### Example: one warehouse

``` bash
./tpcc_load 1 12345 tpcc_data
```

### Example: five warehouses

``` bash
./tpcc_load 5 12345 tpcc_data_5
```

The output directory is created if it does not exist. If it already
exists, files with the same names are overwritten.

On Windows, the simplest route is to compile and run the program inside
**WSL**.

## 4. Generated files

The program creates nine CSV files. Each file includes a header row.

  -----------------------------------------------------------------------
  File                    Table                   Contents
  ----------------------- ----------------------- -----------------------
  `item.csv`              `ITEM`                  100,000 items in total

  `warehouse.csv`         `WAREHOUSE`             One row per warehouse

  `stock.csv`             `STOCK`                 100,000 stock rows per
                                                  warehouse

  `district.csv`          `DISTRICT`              10 districts per
                                                  warehouse

  `customer.csv`          `CUSTOMER`              3,000 customers per
                                                  district

  `history.csv`           `HISTORY`               One initial history row
                                                  per customer

  `orders.csv`            `ORDERS`                3,000 orders per
                                                  district

  `order_line.csv`        `ORDER_LINE`            5--15 lines per order;
                                                  total varies

  `new_order.csv`         `NEW_ORDER`             The 900 undelivered
                                                  orders per district
  -----------------------------------------------------------------------

For example, with one warehouse, the generator creates 10 districts,
30,000 customers, 30,000 orders, and 9,000 `NEW_ORDER` rows. `ITEM` is
generated once globally; `STOCK` is generated separately for every
warehouse.

The generated CSV column names correspond to the TPC-C table attributes
(for example, `w_id`, `d_id`, `c_id`, and `o_id`). Empty CSV fields
represent SQL `NULL` values, such as the carrier and delivery date for
undelivered orders.

## 5. Load the data into a database

First, create the nine tables using your database schema. Make sure the
column order and data types match the CSV headers and the TPC-C table
definitions.

A practical load order when using foreign keys is:

1.  `item.csv` → `ITEM`
2.  `warehouse.csv` → `WAREHOUSE`
3.  `stock.csv` → `STOCK`
4.  `district.csv` → `DISTRICT`
5.  `customer.csv` → `CUSTOMER`
6.  `history.csv` → `HISTORY`
7.  `orders.csv` → `ORDERS`
8.  `order_line.csv` → `ORDER_LINE`
9.  `new_order.csv` → `NEW_ORDER`

### DuckDB example

After creating the matching `item` table, load its CSV with:

``` sql
COPY item
FROM 'tpcc_data/item.csv'
(HEADER, DELIMITER ',');
```

Repeat the `COPY` command for the other tables, changing the table name
and file path.

### SQLite example

Using the SQLite command-line shell, after creating the matching table:

``` text
.mode csv
.import --skip 1 tpcc_data/item.csv item
```

Repeat for the other tables. The `--skip 1` option skips each CSV header
row. If your SQLite version does not support this option, remove the
header row before importing or use an import method that skips it.

### Run the example read queries in Docker

The project query runner imports the generated CSV files and runs the same
read-only inspection queries with DuckDB, SQLite, or both. It creates or
refreshes `tpcc.duckdb` and `tpcc.sqlite` under `/benchmark-data`; the CSV
imports and database files are kept in the persistent Docker volume.

``` bash
docker compose run --rm --no-deps benchmarks \
  python scripts/query_tpcc.py --engine both
```

Choose one database with `--engine duckdb` or `--engine sqlite`. Each run
re-imports the CSV files and replaces the corresponding tables. The queries
report table row counts, warehouse/customer/order totals, highest-priced
items, average stock quantity, order delivery status, and undelivered orders
per district.

## 6. Reproducibility and benchmark notes

-   The same warehouse count and seed produce the same generated data.
-   Use the same generated CSV files when comparing DuckDB and SQLite so
    that both systems receive identical input.
-   Record the warehouse count, seed, database version, schema, loading
    procedure, and benchmark configuration for each experiment.
-   The generator produces initial data only. It does not execute the
    five TPC-C transactions or run the benchmark workload.
-   A TPC-C-compliant benchmark involves additional requirements beyond
    populating the tables. Do not describe results as officially TPC-C
    compliant or certified solely because this generator was used.

## 7. TPC-C documentation reference

This generator is based on the structure and population approach
described in:

-   **TPC-C Specification, Version 5.11, Appendix A.6 --- Sample Load
    Program**
-   **TPC-C Specification, Version 5.11, Clause 4.3 --- Initial Database
    Population**

Consult the full specification for the authoritative table definitions,
cardinalities, data-generation rules, transaction mix, execution
requirements, and compliance criteria.
