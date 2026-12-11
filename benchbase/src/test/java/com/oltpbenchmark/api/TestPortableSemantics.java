package com.oltpbenchmark.api;

import static org.junit.Assert.*;
import static org.junit.Assume.assumeTrue;

import com.oltpbenchmark.WorkloadConfiguration;
import com.oltpbenchmark.benchmarks.tpcc.procedures.Delivery;
import com.oltpbenchmark.types.DatabaseType;
import java.lang.reflect.Method;
import java.math.BigDecimal;
import java.sql.*;
import org.junit.Test;

public class TestPortableSemantics {
  private void check(DatabaseType type) throws Exception {
    try {
      Class.forName(type == DatabaseType.SQLITE ? "org.sqlite.JDBC" : "org.duckdb.DuckDBDriver");
    } catch (ClassNotFoundException missing) {
      assumeTrue("Both driver profiles required", false);
    }
    String url =
        type == DatabaseType.SQLITE
            ? "jdbc:sqlite::memory:?case_sensitive_like=true&foreign_keys=on&date_class=TEXT"
            : "jdbc:duckdb:";
    try (Connection c = DriverManager.getConnection(url);
        Statement s = c.createStatement()) {
      try (ResultSet rs = s.executeQuery("SELECT 'prb' LIKE 'PR%', 0.0 / NULLIF(0.0,0)")) {
        assertTrue(rs.next());
        assertFalse(rs.getBoolean(1));
        assertNull(rs.getObject(2));
      }
      s.execute(
          "CREATE TABLE order_line(ol_w_id int,ol_d_id int,ol_o_id int,ol_amount decimal(6,2))");
      s.execute(
          "INSERT INTO order_line VALUES (1,1,1,9999.99),(1,1,1,9999.99),(1,1,1,9999.99),(1,1,1,9999.99),(1,1,1,9999.99),(1,1,1,9999.99),(1,1,1,9999.99)");
      s.execute(
          "CREATE TABLE customer(c_w_id int,c_d_id int,c_id int,c_balance decimal(12,2),c_delivery_cnt int)");
      s.execute("INSERT INTO customer VALUES (1,1,1,-10,0)");
      Delivery delivery = new Delivery();
      ((Procedure) delivery).initialize(type);
      WorkloadConfiguration cfg = new WorkloadConfiguration();
      cfg.setDatabaseType(type);
      cfg.setBenchmarkName("tpcc");
      delivery.loadSQLDialect(new StatementDialects(cfg));
      Method sum =
          Delivery.class.getDeclaredMethod(
              "getOrderLineTotal", Connection.class, int.class, int.class, int.class);
      Method update =
          Delivery.class.getDeclaredMethod(
              "updateBalanceAndDelivery",
              Connection.class,
              int.class,
              int.class,
              int.class,
              BigDecimal.class);
      sum.setAccessible(true);
      update.setAccessible(true);
      BigDecimal amount = (BigDecimal) sum.invoke(delivery, c, 1, 1, 1);
      assertTrue(
          amount.subtract(new BigDecimal("69999.93")).abs().compareTo(new BigDecimal("0.00000001"))
              < 0);
      // The former float round-trip loses more than 1e-6 at this magnitude.
      assertTrue(
          BigDecimal.valueOf(amount.floatValue())
                  .subtract(amount)
                  .abs()
                  .compareTo(new BigDecimal("0.000001"))
              > 0);
      update.invoke(delivery, c, 1, 1, 1, amount);
      try (ResultSet rs = s.executeQuery("SELECT c_balance,c_delivery_cnt FROM customer")) {
        assertTrue(rs.next());
        assertTrue(
            rs.getBigDecimal(1)
                    .subtract(new BigDecimal("69989.93"))
                    .abs()
                    .compareTo(new BigDecimal("0.00000001"))
                < 0);
        assertEquals(1, rs.getInt(2));
      }
    }
  }

  @Test
  public void sqliteCommonSemanticsAndDeliveryPrecision() throws Exception {
    check(DatabaseType.SQLITE);
  }

  @Test
  public void duckdbCommonSemanticsAndDeliveryPrecision() throws Exception {
    check(DatabaseType.DUCKDB);
  }
}
