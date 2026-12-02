package com.oltpbenchmark.api;

import static org.junit.Assert.*;

import com.oltpbenchmark.benchmarks.chbenchmark.queries.Q15;
import java.lang.reflect.Proxy;
import java.sql.*;
import java.util.Locale;
import org.junit.Test;

public class TestQ15Cleanup {
  private static final class Calls {
    int creates;
    int drops;
    SQLException createFailure;
    SQLException queryFailure;
    SQLException dropFailure;

    Connection connection() {
      ResultSet rows =
          (ResultSet)
              Proxy.newProxyInstance(
                  getClass().getClassLoader(),
                  new Class<?>[] {ResultSet.class},
                  (proxy, method, args) -> {
                    if (method.getName().equals("next")) return false;
                    return null;
                  });
      Statement statement =
          (Statement)
              Proxy.newProxyInstance(
                  getClass().getClassLoader(),
                  new Class<?>[] {Statement.class},
                  (proxy, method, args) -> {
                    if (method.getName().equals("executeUpdate")) {
                      if (((String) args[0]).toUpperCase(Locale.ROOT).startsWith("CREATE")) {
                        creates++;
                        if (createFailure != null) throw createFailure;
                      } else {
                        drops++;
                        if (dropFailure != null) throw dropFailure;
                      }
                      return 0;
                    }
                    return null;
                  });
      PreparedStatement query =
          (PreparedStatement)
              Proxy.newProxyInstance(
                  getClass().getClassLoader(),
                  new Class<?>[] {PreparedStatement.class},
                  (proxy, method, args) -> {
                    if (method.getName().equals("executeQuery")) {
                      if (queryFailure != null) throw queryFailure;
                      return rows;
                    }
                    return null;
                  });
      return (Connection)
          Proxy.newProxyInstance(
              getClass().getClassLoader(),
              new Class<?>[] {Connection.class},
              (proxy, method, args) -> {
                if (method.getName().equals("createStatement")) return statement;
                if (method.getName().equals("prepareStatement")) return query;
                return null;
              });
    }
  }

  @Test
  public void failedCreateNeverDropsAnotherWorkersView() {
    Calls calls = new Calls();
    calls.createFailure = new SQLException("create failed");
    calls.dropFailure = new SQLException("must not run");
    assertSame(
        calls.createFailure,
        assertThrows(SQLException.class, () -> new Q15().run(calls.connection())));
    assertEquals(1, calls.creates);
    assertEquals(0, calls.drops);
  }

  @Test
  public void cleanupDoesNotMaskQueryFailure() {
    Calls calls = new Calls();
    calls.queryFailure = new SQLException("query failed");
    calls.dropFailure = new SQLException("cleanup failed");
    SQLException failure =
        assertThrows(SQLException.class, () -> new Q15().run(calls.connection()));
    assertSame(calls.queryFailure, failure);
    assertArrayEquals(new Throwable[] {calls.dropFailure}, failure.getSuppressed());
    assertEquals(1, calls.drops);
  }

  @Test
  public void successfulQueryStillCreatesAndDropsView() throws Exception {
    Calls calls = new Calls();
    new Q15().run(calls.connection());
    assertEquals(1, calls.creates);
    assertEquals(1, calls.drops);
  }
}
