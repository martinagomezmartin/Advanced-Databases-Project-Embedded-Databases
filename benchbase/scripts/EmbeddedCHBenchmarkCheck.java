import com.oltpbenchmark.WorkloadConfiguration;
import com.oltpbenchmark.api.Procedure;
import com.oltpbenchmark.api.SQLStmt;
import com.oltpbenchmark.api.TransactionType;
import com.oltpbenchmark.api.TransactionTypes;
import com.oltpbenchmark.benchmarks.chbenchmark.CHBenCHmark;
import com.oltpbenchmark.types.DatabaseType;
import java.sql.*;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;

/** Run from an extracted distribution, with benchbase.jar and lib/* on the classpath. */
public class EmbeddedCHBenchmarkCheck {
  private static String sql(Procedure procedure, String name) throws ReflectiveOperationException {
    return ((SQLStmt) procedure.getClass().getField(name).get(procedure)).getSQL();
  }

  private static long scalar(Connection conn, String sql) throws SQLException {
    try (Statement stmt = conn.createStatement(); ResultSet rs = stmt.executeQuery(sql)) {
      if (!rs.next()) throw new IllegalStateException("No result: " + sql);
      return rs.getLong(1);
    }
  }

  public static void main(String[] args) throws Exception {
    if (args.length < 3) {
      throw new IllegalArgumentException("Usage: DUCKDB|SQLITE jdbc-url warehouses [initial]");
    }
    DatabaseType type = DatabaseType.get(args[0]);
    if (type != DatabaseType.DUCKDB && type != DatabaseType.SQLITE) {
      throw new IllegalArgumentException("Only DuckDB and SQLite are supported by this check");
    }
    int warehouses = Integer.parseInt(args[2]);
    boolean initial = args.length == 4 && args[3].equals("initial");
    WorkloadConfiguration conf = new WorkloadConfiguration();
    conf.setDatabaseType(type);
    conf.setBenchmarkName("chbenchmark");
    CHBenCHmark benchmark = new CHBenCHmark(conf);
    List<TransactionType> types = new ArrayList<>();
    for (int i = 1; i <= 22; i++) {
      types.add(benchmark.initTransactionType("Q" + i, i, 0, 0));
    }
    conf.setTransTypes(new TransactionTypes(types));
    Map<TransactionType, Procedure> procedures = benchmark.getProcedures();
    Class.forName(type == DatabaseType.DUCKDB ? "org.duckdb.DuckDBDriver" : "org.sqlite.JDBC");
    try (Connection conn = DriverManager.getConnection(args[1])) {
      System.out.println(conn.getMetaData().getDatabaseProductVersion());
      String[] tables = {"warehouse", "district", "item", "stock", "customer", "history",
          "oorder", "new_order", "region", "nation", "supplier", "order_line"};
      long[] expected = {warehouses, 10L*warehouses, 100000, 100000L*warehouses,
          30000L*warehouses, 30000L*warehouses, 30000L*warehouses, 9000L*warehouses,
          5, 62, 10000};
      for (int i = 0; i < tables.length; i++) {
        long count = scalar(conn, "SELECT count(*) FROM " + tables[i]);
        System.out.println(tables[i] + "=" + count);
        if (count == 0 || (initial && i < expected.length && count != expected[i])) {
          throw new IllegalStateException("Unexpected cardinality for " + tables[i]);
        }
      }
      if (scalar(conn, "SELECT count(*) FROM order_line") !=
          scalar(conn, "SELECT sum(o_ol_cnt) FROM oorder")) {
        throw new IllegalStateException("Order line counts disagree with orders");
      }
      if (type == DatabaseType.SQLITE) {
        if (scalar(conn, "PRAGMA foreign_keys") != 1) {
          throw new IllegalStateException("SQLite foreign key enforcement is disabled");
        }
        try (Statement stmt = conn.createStatement();
            ResultSet rs = stmt.executeQuery("PRAGMA foreign_key_check")) {
          if (rs.next()) throw new IllegalStateException("SQLite has orphaned foreign keys");
        }
      }
      conn.setAutoCommit(false);
      for (int i = 1; i <= 22; i++) {
        Procedure proc = procedures.get(conf.getTransTypes().getType("Q" + i));
        boolean view = i == 15;
        try (Statement stmt = conn.createStatement()) {
          if (view) stmt.execute(sql(proc, "createview_stmt"));
          long rows = 0;
          try (ResultSet rs = stmt.executeQuery(sql(proc, "query_stmt"))) {
            while (rs.next()) rows++;
          }
          if (view) stmt.execute(sql(proc, "dropview_stmt"));
          System.out.println("Q" + i + " rows=" + rows);
          conn.commit();
        } catch (SQLException failure) {
          conn.rollback();
          throw new SQLException("Q" + i + " failed", failure);
        }
      }
      System.out.println("Cardinalities, integrity checks, and all 22 queries passed.");
    }
  }
}
