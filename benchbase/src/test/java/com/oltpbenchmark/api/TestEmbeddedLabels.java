package com.oltpbenchmark.api;

import static org.junit.Assert.*;
import static org.junit.Assume.assumeTrue;

import com.oltpbenchmark.WorkloadConfiguration;
import com.oltpbenchmark.benchmarks.chbenchmark.CHBenCHmark;
import com.oltpbenchmark.types.DatabaseType;
import java.nio.file.*;
import java.sql.*;
import org.junit.Test;

public class TestEmbeddedLabels {
  private void check(DatabaseType type) throws Exception {
    String driver = type == DatabaseType.DUCKDB ? "org.duckdb.DuckDBDriver" : "org.sqlite.JDBC";
    try {
      Class.forName(driver);
    } catch (ClassNotFoundException missing) {
      assumeTrue("Driver profile is required", false);
    }
    Path directory = Files.createTempDirectory("benchbase-labels-");
    Path file = directory.resolve("labels.db");
    String url = "jdbc:" + type.name().toLowerCase(java.util.Locale.ROOT) + ":" + file;
    if (type == DatabaseType.SQLITE) url += "?foreign_keys=on&date_class=TEXT";
    try {
      WorkloadConfiguration cfg = new WorkloadConfiguration();
      cfg.setDatabaseType(type);
      cfg.setBenchmarkName("chbenchmark");
      cfg.setUrl(url);
      cfg.setBatchSize(128);
      cfg.setLoaderThreads(1);
      cfg.setScaleFactor(1);
      CHBenCHmark benchmark = new CHBenCHmark(cfg);
      benchmark.createDatabase();
      benchmark.loadDatabase();
      try (Connection c = DriverManager.getConnection(url);
          Statement stmt = c.createStatement()) {
        String[] sql = {
          "SELECT count(*) FROM region WHERE r_name='Europe'",
          "SELECT count(*) FROM nation WHERE n_name='Germany'",
          "SELECT count(*) FROM supplier"
        };
        long[] expected = {1, 1, 10000};
        for (int i = 0; i < sql.length; i++)
          try (ResultSet rs = stmt.executeQuery(sql[i])) {
            assertTrue(rs.next());
            assertEquals(expected[i], rs.getLong(1));
          }
      }
    } finally {
      Files.deleteIfExists(file);
      Files.deleteIfExists(directory);
    }
  }

  @Test
  public void sqliteLabelsMatchBenchmarkFilters() throws Exception {
    check(DatabaseType.SQLITE);
  }

  @Test
  public void duckdbLabelsMatchBenchmarkFilters() throws Exception {
    check(DatabaseType.DUCKDB);
  }
}
