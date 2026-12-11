package com.oltpbenchmark.api;

import static org.junit.Assert.*;
import static org.junit.Assume.assumeTrue;

import com.oltpbenchmark.WorkloadConfiguration;
import com.oltpbenchmark.benchmarks.chbenchmark.queries.Q1;
import com.oltpbenchmark.types.DatabaseType;
import java.nio.file.*;
import java.sql.*;
import org.junit.Test;

public class TestSQLiteDateBoundary {
  @Test
  public void strictTimestampComparisonExcludesExactCutoff() throws Exception {
    try {
      Class.forName("org.sqlite.JDBC");
    } catch (ClassNotFoundException missing) {
      assumeTrue("Run with SQLite profile", false);
    }
    Path directory = Files.createTempDirectory("benchbase-date-boundary-");
    Path file = directory.resolve("boundary.sqlite");
    String url = "jdbc:sqlite:" + file + "?date_class=TEXT";
    try (Connection c = DriverManager.getConnection(url);
        Statement stmt = c.createStatement()) {
      stmt.execute(
          "CREATE TABLE order_line(ol_number INTEGER,ol_quantity NUMERIC,ol_amount NUMERIC,ol_delivery_d TIMESTAMP)");
      try (PreparedStatement insert =
          c.prepareStatement("INSERT INTO order_line VALUES(1,1,1,?)")) {
        for (String time : new String[] {"2007-01-02 00:00:00.000", "2007-01-02 00:00:00.001"}) {
          insert.setTimestamp(1, Timestamp.valueOf(time));
          insert.executeUpdate();
        }
      }
      WorkloadConfiguration cfg = new WorkloadConfiguration();
      cfg.setDatabaseType(DatabaseType.SQLITE);
      cfg.setBenchmarkName("chbenchmark");
      Q1 query = new Q1();
      ((Procedure) query).initialize(DatabaseType.SQLITE);
      query.loadSQLDialect(new StatementDialects(cfg));
      try (ResultSet rs = stmt.executeQuery(query.query_stmt.getSQL())) {
        assertTrue(rs.next());
        assertEquals(1, rs.getLong("count_order"));
        assertFalse(rs.next());
      }
    } finally {
      Files.deleteIfExists(file);
      Files.deleteIfExists(directory);
    }
  }
}
