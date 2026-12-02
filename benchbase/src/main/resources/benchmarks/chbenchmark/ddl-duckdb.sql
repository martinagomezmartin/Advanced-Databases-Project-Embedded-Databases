-- DuckDB retains all PostgreSQL keys and explicit indexes.
-- Cascading deletes are unsupported; foreign keys use restrictive deletion.
-- TPC-C transactions never delete referenced parent rows. Recreate in dependency order.
DROP TABLE IF EXISTS supplier;
DROP TABLE IF EXISTS nation;
DROP TABLE IF EXISTS region;

CREATE TABLE region (
    r_regionkey int       NOT NULL,
    r_name      char(55)  NOT NULL,
    r_comment   char(152) NOT NULL,
    PRIMARY KEY (r_regionkey)
);

CREATE TABLE nation (
    n_nationkey int       NOT NULL,
    n_name      char(25)  NOT NULL,
    n_regionkey int       NOT NULL,
    n_comment   char(152) NOT NULL,
    FOREIGN KEY (n_regionkey) REFERENCES region (r_regionkey),
    PRIMARY KEY (n_nationkey)
);

CREATE TABLE supplier (
    su_suppkey   int            NOT NULL,
    su_name      char(25)       NOT NULL,
    su_address   varchar(40)    NOT NULL,
    su_nationkey int            NOT NULL,
    su_phone     char(15)       NOT NULL,
    su_acctbal   numeric(12, 2) NOT NULL,
    su_comment   char(101)      NOT NULL,
    FOREIGN KEY (su_nationkey) REFERENCES nation (n_nationkey),
    PRIMARY KEY (su_suppkey)
);
