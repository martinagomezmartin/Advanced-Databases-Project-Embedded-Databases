package com.oltpbenchmark.api;

import static org.junit.Assert.*;
import static org.junit.Assume.assumeTrue;

import com.oltpbenchmark.WorkloadConfiguration;
import com.oltpbenchmark.benchmarks.chbenchmark.CHBenCHmark;
import com.oltpbenchmark.benchmarks.chbenchmark.queries.GenericQuery;
import com.oltpbenchmark.benchmarks.tpcc.TPCCBenchmark;
import com.oltpbenchmark.types.DatabaseType;
import java.nio.file.Files;
import java.nio.file.Path;
import java.sql.*;
import org.junit.Test;

public class TestSQLiteCHBenchmark {
  @Test
  public void schemaQueriesAndTextTimestamps() throws Exception {
    boolean available;
    try {
      Class.forName("org.sqlite.JDBC");
      available = true;
    } catch (ClassNotFoundException e) {
      available = false;
    }
    assumeTrue("Run with -P sqlite", available);
    Path directory = Files.createTempDirectory("benchbase-sqlite-");
    Path file = directory.resolve("chbenchmark.sqlite");
    String url = "jdbc:sqlite:" + file + "?foreign_keys=on&date_class=TEXT";
    try {
      WorkloadConfiguration conf = new WorkloadConfiguration();
      conf.setDatabaseType(DatabaseType.SQLITE);
      conf.setUrl(url);
      conf.setBenchmarkName("tpcc");
      new TPCCBenchmark(conf).createDatabase();
      conf.setBenchmarkName("chbenchmark");
      CHBenCHmark analytical = new CHBenCHmark(conf);
      analytical.createDatabase();
      LoaderThread failedStage =
          new LoaderThread(analytical) {
            @Override
            public void load(Connection conn) throws SQLException {
              try (Statement stmt = conn.createStatement()) {
                stmt.execute("INSERT INTO region VALUES (99, 'test', 'must roll back')");
              }
              throw new SQLException("Deliberately fail the loader stage");
            }
          };
      assertThrows(RuntimeException.class, failedStage::run);
      try (Connection conn = DriverManager.getConnection(url);
          Statement stmt = conn.createStatement()) {
        try (ResultSet rs = stmt.executeQuery("SELECT count(*) FROM region")) {
          assertTrue(rs.next());
          assertEquals(0, rs.getInt(1));
        }
        try (ResultSet rs = stmt.executeQuery("PRAGMA foreign_keys")) {
          assertTrue(rs.next());
          assertEquals(1, rs.getInt(1));
        }
        stmt.execute("CREATE TABLE timestamp_probe(ts TIMESTAMP)");
        try (PreparedStatement insert =
            conn.prepareStatement("INSERT INTO timestamp_probe VALUES (?)")) {
          insert.setTimestamp(1, Timestamp.valueOf("2008-01-01 12:00:00"));
          insert.executeUpdate();
        }
        try (ResultSet rs =
            stmt.executeQuery(
                "SELECT count(*) FROM timestamp_probe "
                    + "WHERE ts > datetime('2007-01-02 00:00:00')")) {
          assertTrue(rs.next());
          assertEquals(1, rs.getInt(1));
        }
        conn.setAutoCommit(false);
        StatementDialects dialects = new StatementDialects(conf);
        for (int i = 1; i <= 22; i++) {
          Procedure proc =
              (Procedure)
                  Class.forName("com.oltpbenchmark.benchmarks.chbenchmark.queries.Q" + i)
                      .getDeclaredConstructor()
                      .newInstance();
          proc.initialize(DatabaseType.SQLITE);
          proc.loadSQLDialect(dialects);
          ((GenericQuery) proc).run(conn);
        }
        conn.commit();
      }
    } finally {
      Files.deleteIfExists(file);
      Files.deleteIfExists(directory);
    }
  }
}
