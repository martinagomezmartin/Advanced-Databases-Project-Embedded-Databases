package com.oltpbenchmark.api;

import static org.junit.Assert.*;
import static org.junit.Assume.assumeTrue;

import com.oltpbenchmark.WorkloadConfiguration;
import com.oltpbenchmark.benchmarks.chbenchmark.CHBenCHmark;
import com.oltpbenchmark.benchmarks.chbenchmark.queries.GenericQuery;
import com.oltpbenchmark.benchmarks.tpcc.TPCCBenchmark;
import com.oltpbenchmark.benchmarks.tpcc.TPCCWorker;
import com.oltpbenchmark.types.DatabaseType;
import java.nio.file.Files;
import java.nio.file.Path;
import java.sql.*;
import java.util.Random;
import org.junit.Before;
import org.junit.Test;

/** Real JDBC tests; skipped when the DuckDB profile is not on the classpath. */
public class TestDuckDBIntegration {
  @Before
  public void requireDriver() {
    boolean available;
    try {
      Class.forName("org.duckdb.DuckDBDriver");
      available = true;
    } catch (ClassNotFoundException e) {
      available = false;
    }
    assumeTrue("Run with -P duckdb", available);
  }

  private WorkloadConfiguration config(String benchmark, String url) {
    WorkloadConfiguration conf = new WorkloadConfiguration();
    conf.setBenchmarkName(benchmark);
    conf.setDatabaseType(DatabaseType.DUCKDB);
    conf.setUrl(url);
    conf.setBatchSize(128);
    conf.setLoaderThreads(1);
    conf.setScaleFactor(1);
    conf.setRandomSeed(42);
    return conf;
  }

  private long scalar(Connection conn, String sql) throws SQLException {
    try (Statement stmt = conn.createStatement();
        ResultSet rs = stmt.executeQuery(sql)) {
      assertTrue(rs.next());
      return rs.getLong(1);
    }
  }

  private void queries(Connection conn, WorkloadConfiguration conf) throws Exception {
    StatementDialects dialects = new StatementDialects(conf);
    for (int i = 1; i <= 22; i++) {
      Procedure proc =
          (Procedure)
              Class.forName("com.oltpbenchmark.benchmarks.chbenchmark.queries.Q" + i)
                  .getDeclaredConstructor()
                  .newInstance();
      proc.initialize(DatabaseType.DUCKDB);
      proc.loadSQLDialect(dialects);
      ((GenericQuery) proc).run(conn);
      System.out.println("DuckDB Q" + i + " executed");
    }
  }

  @Test
  public void schemaQueriesAndCatalog() throws Exception {
    Path directory = Files.createTempDirectory("benchbase-duckdb-");
    Path file = directory.resolve("chbenchmark.duckdb");
    String url = "jdbc:duckdb:" + file;
    try {
      WorkloadConfiguration tpcc = config("tpcc", url);
      WorkloadConfiguration ch = config("chbenchmark", url);
      TPCCBenchmark transactional = new TPCCBenchmark(tpcc);
      CHBenCHmark analytical = new CHBenCHmark(ch);
      transactional.createDatabase();
      analytical.createDatabase();
      // Recreating must drop children before parents, with constraints still enforced.
      transactional.createDatabase();
      analytical.createDatabase();
      transactional.refreshCatalog();
      assertEquals(12, transactional.getCatalog().getTables().size());
      assertEquals(9, transactional.getCatalog().getTable("warehouse").getColumns().size());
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
      try (Connection conn = DriverManager.getConnection(url)) {
        assertEquals(0, scalar(conn, "SELECT count(*) FROM region"));
        conn.setTransactionIsolation(Connection.TRANSACTION_REPEATABLE_READ);
        assertEquals(Connection.TRANSACTION_REPEATABLE_READ, conn.getTransactionIsolation());
        conn.setAutoCommit(false);
        queries(conn, ch);
        conn.commit();
      }
      assertTrue(Files.size(file) > 0);
    } finally {
      Files.deleteIfExists(file);
      Files.deleteIfExists(directory);
    }
  }

  @Test
  public void monetaryArithmeticPreservesCents() throws Exception {
    Path directory = Files.createTempDirectory("benchbase-duckdb-decimals-");
    Path file = directory.resolve("money.duckdb");
    String url = "jdbc:duckdb:" + file;
    try (Connection conn = DriverManager.getConnection(url);
        Statement stmt = conn.createStatement()) {
      stmt.execute("CREATE TABLE warehouse(w_id INTEGER, w_ytd DECIMAL(12,2))");
      stmt.execute("CREATE TABLE district(d_w_id INTEGER, d_id INTEGER, d_ytd DECIMAL(12,2))");
      stmt.execute(
          "CREATE TABLE customer(c_w_id INTEGER, c_d_id INTEGER, c_id INTEGER, "
              + "c_balance DECIMAL(12,2), c_delivery_cnt INTEGER)");
      stmt.execute("INSERT INTO warehouse VALUES(1,300000)");
      stmt.execute("INSERT INTO district VALUES(1,1,30000)");
      stmt.execute("INSERT INTO customer VALUES(1,1,1,300000,0)");
      StatementDialects dialects = new StatementDialects(config("tpcc", url));
      com.oltpbenchmark.benchmarks.tpcc.procedures.Payment payment =
          new com.oltpbenchmark.benchmarks.tpcc.procedures.Payment();
      ((Procedure) payment).initialize(DatabaseType.DUCKDB);
      payment.loadSQLDialect(dialects);
      conn.setAutoCommit(false);
      try (PreparedStatement warehouse =
              payment.getPreparedStatement(conn, payment.payUpdateWhseSQL);
          PreparedStatement district =
              payment.getPreparedStatement(conn, payment.payUpdateDistSQL)) {
        for (int i = 0; i < 100; i++) {
          java.math.BigDecimal amount = java.math.BigDecimal.valueOf((float) 1910.58);
          warehouse.setBigDecimal(1, amount);
          warehouse.setInt(2, 1);
          assertEquals(1, warehouse.executeUpdate());
          district.setBigDecimal(1, amount);
          district.setInt(2, 1);
          district.setInt(3, 1);
          assertEquals(1, district.executeUpdate());
        }
      }
      com.oltpbenchmark.benchmarks.tpcc.procedures.Delivery delivery =
          new com.oltpbenchmark.benchmarks.tpcc.procedures.Delivery();
      ((Procedure) delivery).initialize(DatabaseType.DUCKDB);
      delivery.loadSQLDialect(dialects);
      try (PreparedStatement update =
          delivery.getPreparedStatement(conn, delivery.delivUpdateCustBalDelivCntSQL)) {
        update.setBigDecimal(1, java.math.BigDecimal.valueOf((float) 2510.27));
        for (int i = 2; i <= 4; i++) update.setInt(i, 1);
        assertEquals(1, update.executeUpdate());
      }
      conn.commit();
      assertEquals(49105800, scalar(conn, "SELECT w_ytd*100 FROM warehouse"));
      assertEquals(22105800, scalar(conn, "SELECT d_ytd*100 FROM district"));
      assertEquals(30251027, scalar(conn, "SELECT c_balance*100 FROM customer"));
      assertEquals(1, scalar(conn, "SELECT c_delivery_cnt FROM customer"));
      conn.commit();
    } finally {
      Files.deleteIfExists(file);
      Files.deleteIfExists(directory);
    }
  }

  @Test
  public void analyticalFixtureAndConstraints() throws Exception {
    Path directory = Files.createTempDirectory("benchbase-duckdb-fixture-");
    Path file = directory.resolve("fixture.duckdb");
    String url = "jdbc:duckdb:" + file;
    try (Connection conn = DriverManager.getConnection(url);
        Statement stmt = conn.createStatement()) {
      stmt.execute(
          "CREATE TABLE order_line(ol_number INTEGER, ol_quantity DECIMAL(6,2), "
              + "ol_amount DECIMAL(6,2), ol_delivery_d TIMESTAMP)");
      stmt.execute(
          "INSERT INTO order_line VALUES "
              + "(1,2,10,'2008-01-01'),(1,4,20,'2008-01-02'),"
              + "(1,99,999,NULL),(2,5,50,'2006-01-01')");
      com.oltpbenchmark.benchmarks.chbenchmark.queries.Q1 query =
          new com.oltpbenchmark.benchmarks.chbenchmark.queries.Q1();
      try (ResultSet rs = stmt.executeQuery(query.query_stmt.getSQL())) {
        assertTrue(rs.next());
        assertEquals(1, rs.getInt("ol_number"));
        assertEquals(6, rs.getInt("sum_qty"));
        assertEquals(30, rs.getInt("sum_amount"));
        assertEquals(3, rs.getInt("avg_qty"));
        assertEquals(15, rs.getInt("avg_amount"));
        assertEquals(2, rs.getInt("count_order"));
        assertFalse(rs.next());
      }
      stmt.execute("CREATE TABLE parent(id INTEGER PRIMARY KEY)");
      stmt.execute("CREATE TABLE child(id INTEGER REFERENCES parent(id))");
      stmt.execute("INSERT INTO parent VALUES (1)");
      for (String invalid :
          new String[] {
            "INSERT INTO parent VALUES (1)",
            "INSERT INTO child VALUES (2)",
            "INSERT INTO parent VALUES (NULL)"
          }) {
        try {
          stmt.execute(invalid);
          fail("Constraint violation expected: " + invalid);
        } catch (SQLException expected) {
          assertFalse(Worker.isDuckDBTransactionConflict(expected));
        }
      }
    } finally {
      Files.deleteIfExists(file);
      Files.deleteIfExists(directory);
    }
  }

  @Test
  public void persistenceBatchRollbackAndConflicts() throws Exception {
    Path directory = Files.createTempDirectory("benchbase-duckdb-txn-");
    Path file = directory.resolve("transactions.duckdb");
    String url = "jdbc:duckdb:" + file;
    try {
      try (Connection first = DriverManager.getConnection(url)) {
        try (Statement stmt = first.createStatement()) {
          stmt.execute("CREATE TABLE probe(id INTEGER PRIMARY KEY, balance DECIMAL(12,2))");
        }
        first.setAutoCommit(false);
        try (PreparedStatement stmt = first.prepareStatement("INSERT INTO probe VALUES (?, ?)")) {
          for (int i = 1; i <= 2; i++) {
            stmt.setInt(1, i);
            stmt.setBigDecimal(2, new java.math.BigDecimal("12.34"));
            stmt.addBatch();
          }
          assertEquals(2, stmt.executeBatch().length);
        }
        first.commit();
        try (Statement stmt = first.createStatement()) {
          stmt.executeUpdate("UPDATE probe SET balance=99 WHERE id=1");
        }
        first.rollback();
        assertEquals(1234, scalar(first, "SELECT balance*100 FROM probe WHERE id=1"));
        first.commit();
        try (Connection second = DriverManager.getConnection(url);
            Statement a = first.createStatement();
            Statement b = second.createStatement()) {
          second.setAutoCommit(false);
          a.executeUpdate("UPDATE probe SET balance=20 WHERE id=1");
          try {
            b.executeUpdate("UPDATE probe SET balance=30 WHERE id=1");
            fail("Overlapping writes must conflict");
          } catch (SQLException expected) {
            assertTrue(Worker.isDuckDBTransactionConflict(expected));
            System.out.println(
                "DuckDB write conflict: state="
                    + expected.getSQLState()
                    + ", code="
                    + expected.getErrorCode()
                    + ", message="
                    + expected.getMessage());
            second.rollback();
          }
          first.rollback();
        }
      }
      try (Connection reopened = DriverManager.getConnection(url)) {
        assertEquals(2, scalar(reopened, "SELECT count(*) FROM probe"));
        assertEquals(1234, scalar(reopened, "SELECT balance*100 FROM probe WHERE id=1"));
      }
    } finally {
      Files.deleteIfExists(file);
      Files.deleteIfExists(directory);
    }
  }

  /** Opt-in one-warehouse integration test uses the production loaders. */
  @Test
  public void newOrderRollbackOnLoadedDatabase() throws Exception {
    String file = System.getProperty("duckdb.loadedDatabase");
    assumeTrue("Provide an already loaded test database", file != null);
    String url = "jdbc:duckdb:" + file;
    try (Connection conn = DriverManager.getConnection(url)) {
      conn.setAutoCommit(false);
      long orders = scalar(conn, "SELECT count(*) FROM oorder");
      long nextOrder = scalar(conn, "SELECT sum(d_next_o_id) FROM district");
      com.oltpbenchmark.benchmarks.tpcc.procedures.NewOrder proc =
          new com.oltpbenchmark.benchmarks.tpcc.procedures.NewOrder();
      ((Procedure) proc).initialize(DatabaseType.DUCKDB);
      proc.loadSQLDialect(new StatementDialects(config("tpcc", url)));
      // Selecting the minimum of every draw forces the production 1% invalid-item path.
      Random abortDraws =
          new Random(0) {
            @Override
            public double nextDouble() {
              return 0;
            }
          };
      assertThrows(
          Procedure.UserAbortException.class, () -> proc.run(conn, abortDraws, 1, 1, 1, 10, null));
      conn.rollback();
      assertEquals(orders, scalar(conn, "SELECT count(*) FROM oorder"));
      assertEquals(nextOrder, scalar(conn, "SELECT sum(d_next_o_id) FROM district"));
      conn.commit();
    }
  }

  @Test
  public void fullLoadAndTransactions() throws Exception {
    assumeTrue("Enable with -Dduckdb.fullTest=true", Boolean.getBoolean("duckdb.fullTest"));
    Path directory = Files.createTempDirectory("benchbase-duckdb-full-");
    boolean retain = System.getProperty("duckdb.testDatabase") != null;
    Path file =
        retain
            ? Path.of(System.getProperty("duckdb.testDatabase"))
            : directory.resolve("full.duckdb");
    String url = "jdbc:duckdb:" + file;
    try {
      WorkloadConfiguration tpcc = config("tpcc", url);
      WorkloadConfiguration ch = config("chbenchmark", url);
      TPCCBenchmark transactional = new TPCCBenchmark(tpcc);
      CHBenCHmark analytical = new CHBenCHmark(ch);
      transactional.createDatabase();
      analytical.createDatabase();
      transactional.refreshCatalog();
      transactional.loadDatabase();
      analytical.loadDatabase();
      try (Connection conn = DriverManager.getConnection(url)) {
        String[] tables = {
          "warehouse",
          "district",
          "item",
          "stock",
          "customer",
          "history",
          "oorder",
          "new_order",
          "region",
          "nation",
          "supplier"
        };
        long[] counts = {1, 10, 100000, 100000, 30000, 30000, 30000, 9000, 5, 62, 10000};
        for (int i = 0; i < tables.length; i++) {
          assertEquals(tables[i], counts[i], scalar(conn, "SELECT count(*) FROM " + tables[i]));
          System.out.println(tables[i] + "=" + counts[i]);
        }
        long lines = scalar(conn, "SELECT count(*) FROM order_line");
        assertEquals(scalar(conn, "SELECT sum(o_ol_cnt) FROM oorder"), lines);
        assertTrue(lines >= 150000 && lines <= 450000);
        conn.setAutoCommit(false);
        queries(conn, ch);
        conn.commit();
        StatementDialects dialects = new StatementDialects(tpcc);
        for (String name :
            new String[] {"NewOrder", "Payment", "OrderStatus", "Delivery", "StockLevel"}) {
          long ordersBefore = scalar(conn, "SELECT count(*) FROM oorder");
          long historyBefore = scalar(conn, "SELECT count(*) FROM history");
          long newOrdersBefore = scalar(conn, "SELECT count(*) FROM new_order");
          Procedure proc =
              (Procedure)
                  Class.forName("com.oltpbenchmark.benchmarks.tpcc.procedures." + name)
                      .getDeclaredConstructor()
                      .newInstance();
          proc.initialize(DatabaseType.DUCKDB);
          proc.loadSQLDialect(dialects);
          proc.getClass()
              .getMethod(
                  "run",
                  Connection.class,
                  Random.class,
                  int.class,
                  int.class,
                  int.class,
                  int.class,
                  TPCCWorker.class)
              .invoke(proc, conn, new Random(42), 1, 1, 1, 10, null);
          conn.commit();
          assertEquals(
              ordersBefore + (name.equals("NewOrder") ? 1 : 0),
              scalar(conn, "SELECT count(*) FROM oorder"));
          assertEquals(
              historyBefore + (name.equals("Payment") ? 1 : 0),
              scalar(conn, "SELECT count(*) FROM history"));
          assertEquals(
              newOrdersBefore + (name.equals("NewOrder") ? 1 : name.equals("Delivery") ? -10 : 0),
              scalar(conn, "SELECT count(*) FROM new_order"));
          conn.commit();
          System.out.println("DuckDB " + name + " committed");
        }
      }
    } finally {
      if (!retain) {
        Files.deleteIfExists(file);
      }
      Files.deleteIfExists(directory);
    }
  }
}
