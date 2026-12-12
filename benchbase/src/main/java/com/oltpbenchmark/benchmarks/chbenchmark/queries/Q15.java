/*
 * Copyright 2020 by OLTPBenchmark Project
 *
 * Licensed under the Apache License, Version 2.0 (the "License");
 * you may not use this file except in compliance with the License.
 * You may obtain a copy of the License at
 *
 *     http://www.apache.org/licenses/LICENSE-2.0
 *
 * Unless required by applicable law or agreed to in writing, software
 * distributed under the License is distributed on an "AS IS" BASIS,
 * WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
 * See the License for the specific language governing permissions and
 * limitations under the License.
 *
 */

package com.oltpbenchmark.benchmarks.chbenchmark.queries;

import com.oltpbenchmark.api.SQLStmt;
import com.oltpbenchmark.types.DatabaseType;
import java.sql.Connection;
import java.sql.PreparedStatement;
import java.sql.SQLException;
import java.sql.Statement;

public class Q15 extends GenericQuery {

  public final SQLStmt createview_stmt =
      new SQLStmt(
          "CREATE view revenue0 (supplier_no, total_revenue) AS "
              + "SELECT "
              + "mod((s_w_id * s_i_id),10000) as supplier_no, "
              + "sum(ol_amount) as total_revenue "
              + "FROM "
              + "order_line, stock "
              + "WHERE "
              + "ol_i_id = s_i_id "
              + "AND ol_supply_w_id = s_w_id "
              + "AND ol_delivery_d >= '2007-01-02 00:00:00.000000' "
              + "GROUP BY "
              + "supplier_no");

  public final SQLStmt query_stmt =
      new SQLStmt(
          "SELECT su_suppkey, "
              + "su_name, "
              + "su_address, "
              + "su_phone, "
              + "total_revenue "
              + "FROM supplier, revenue0 "
              + "WHERE su_suppkey = supplier_no "
              + "AND total_revenue = (select max(total_revenue) from revenue0) "
              + "ORDER BY su_suppkey");

  public final SQLStmt dropview_stmt = new SQLStmt("DROP VIEW revenue0");

  protected SQLStmt get_query() {
    return query_stmt;
  }

  private boolean usesStatementCte() {
    return getDbType() == DatabaseType.POSTGRES || getDbType() == DatabaseType.SQLITE || getDbType() == DatabaseType.DUCKDB;
  }

  @Override
  public PreparedStatement prepareQuery(Connection conn) throws SQLException {
    if (!usesStatementCte()) {
      return super.prepareQuery(conn);
    }
    // Keep the dialect's SELECT, but scope the relation to the statement for read-only readers.
    String definition = createview_stmt.getSQL().split("(?i)\\s+AS\\s+", 2)[1];
    return conn.prepareStatement(
        "WITH revenue0(supplier_no, total_revenue) AS (" + definition + ") " + query_stmt.getSQL());
  }

  @Override
  public void run(Connection conn) throws SQLException {
    if (usesStatementCte()) {
      super.run(conn);
      return;
    }
    // With this query, we have to set up a view before we execute the
    // query, then drop it once we're done.
    try (Statement stmt = conn.createStatement()) {
      // A failed CREATE must not attempt to remove another worker's view.
      stmt.executeUpdate(createview_stmt.getSQL());
      Throwable queryFailure = null;
      try {
        super.run(conn);
      } catch (SQLException | RuntimeException | Error failure) {
        queryFailure = failure;
        throw failure;
      } finally {
        try {
          stmt.executeUpdate(dropview_stmt.getSQL());
        } catch (SQLException cleanupFailure) {
          if (queryFailure == null) {
            throw cleanupFailure;
          }
          queryFailure.addSuppressed(cleanupFailure);
        }
      }
    }
  }
}
