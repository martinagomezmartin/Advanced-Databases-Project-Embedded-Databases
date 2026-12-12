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

public class Q21 extends GenericQuery {

  public final SQLStmt query_stmt =
      new SQLStmt(
          "SELECT su_name, "
              + "count(*) AS numwait "
              + "FROM supplier, "
              + "order_line l1, "
              + "oorder, "
              + "stock, "
              + "nation "
              + "WHERE ol_o_id = o_id "
              + "AND ol_w_id = o_w_id "
              + "AND ol_d_id = o_d_id "
              + "AND ol_w_id = s_w_id "
              + "AND ol_i_id = s_i_id "
              + "AND mod((s_w_id * s_i_id),10000) = su_suppkey "
              + "AND l1.ol_delivery_d > o_entry_d "
              + "AND NOT EXISTS "
              + "(SELECT * "
              + "FROM order_line l2 "
              + "WHERE l2.ol_o_id = l1.ol_o_id "
              + "AND l2.ol_w_id = l1.ol_w_id "
              + "AND l2.ol_d_id = l1.ol_d_id "
              + "AND l2.ol_delivery_d > l1.ol_delivery_d) "
              + "AND su_nationkey = n_nationkey "
              + "AND n_name = 'Germany' "
              + "GROUP BY su_name "
              + "ORDER BY numwait DESC, su_name");

  // A line has no later delivery if its date equals the maximum for its order. Keep
  // all ties. This avoids an expansive correlated self-join when attached storage
  // cannot supply useful column statistics to the optimizer.
  public final SQLStmt embedded_query_stmt =
      new SQLStmt(
          """
          WITH latest_lines AS MATERIALIZED (
            SELECT ol_w_id, ol_d_id, ol_o_id, ol_i_id, ol_delivery_d
            FROM (
              SELECT ol_w_id, ol_d_id, ol_o_id, ol_i_id, ol_delivery_d,
                     MAX(ol_delivery_d) OVER (PARTITION BY ol_w_id, ol_d_id, ol_o_id) AS last_delivery
              FROM order_line
            ) ranked
            WHERE ol_delivery_d = last_delivery
          ),
          deliveries AS MATERIALIZED (
            SELECT l.ol_w_id, l.ol_i_id,
                   CASE WHEN l.ol_delivery_d > o.o_entry_d THEN 1 ELSE 0 END AS waited
            FROM latest_lines l
            JOIN oorder o ON o.o_w_id = l.ol_w_id AND o.o_d_id = l.ol_d_id AND o.o_id = l.ol_o_id
          ),
          german_stock AS MATERIALIZED (
            SELECT s.s_w_id, s.s_i_id, su.su_name
            FROM stock s
            JOIN supplier su ON su.su_suppkey = MOD(s.s_w_id * s.s_i_id, 10000)
            JOIN nation n ON n.n_nationkey = su.su_nationkey
            WHERE n.n_name = 'Germany'
          )
          SELECT su_name, SUM(waited) AS numwait
          FROM deliveries d
          JOIN german_stock s ON s.s_w_id = d.ol_w_id AND s.s_i_id = d.ol_i_id
          GROUP BY su_name
          HAVING SUM(waited) > 0
          ORDER BY numwait DESC, su_name
          """);

  @Override
  protected SQLStmt get_query() {
    return getDbType() == DatabaseType.POSTGRES || getDbType() == DatabaseType.SQLITE || getDbType() == DatabaseType.DUCKDB
        ? embedded_query_stmt
        : query_stmt;
  }
}
