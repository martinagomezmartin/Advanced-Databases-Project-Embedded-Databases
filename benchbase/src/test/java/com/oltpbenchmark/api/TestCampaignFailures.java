package com.oltpbenchmark.api;

import static org.junit.Assert.assertEquals;

import com.oltpbenchmark.types.DatabaseType;
import java.sql.SQLException;
import java.sql.SQLTimeoutException;
import org.junit.Test;

public class TestCampaignFailures {
  @Test
  public void distinguishContentionAndTimeouts() {
    for (String state : new String[] {"40001", "40P01", "55P03"}) {
      assertEquals("concurrency",
          Worker.failureCategory(DatabaseType.POSTGRES, new SQLException("conflict", state)));
    }
    assertEquals("concurrency",
        Worker.failureCategory(DatabaseType.SQLITE, new SQLException("busy", null, 5)));
    assertEquals("concurrency",
        Worker.failureCategory(DatabaseType.DUCKDB,
            new SQLException("TransactionContext Error: Conflict on update!")));
    assertEquals("timeout",
        Worker.failureCategory(DatabaseType.POSTGRES, new SQLTimeoutException()));
    assertEquals("other",
        Worker.failureCategory(DatabaseType.POSTGRES, new SQLException("duplicate key", "23505")));
  }
}
