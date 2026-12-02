package com.oltpbenchmark.api;

import com.oltpbenchmark.WorkloadConfiguration;
import com.oltpbenchmark.benchmarks.tpcc.TPCCBenchmark;
import com.oltpbenchmark.benchmarks.chbenchmark.CHBenCHmark;
import com.oltpbenchmark.types.DatabaseType;
import java.math.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.security.MessageDigest;
import java.sql.*;
import java.util.*;
import org.json.*;
import org.duckdb.DuckDBAppender;
import org.duckdb.DuckDBConnection;

/** Offline snapshot preparation/inspection. Never invoked inside a measured workload. */
public final class PortableData {
  static final String[] TABLES={"warehouse","district","item","stock","customer","history",
      "oorder","new_order","order_line","region","nation","supplier"};
  static final String[] KEYS={"w_id","d_w_id,d_id","i_id","s_w_id,s_i_id","c_w_id,c_d_id,c_id",
      "h_c_w_id,h_c_d_id,h_c_id","o_w_id,o_d_id,o_id","no_w_id,no_d_id,no_o_id",
      "ol_w_id,ol_d_id,ol_o_id,ol_number","r_regionkey","n_nationkey","su_suppkey"};
  static final String[][] FKS={
      {"district","d_w_id","warehouse","w_id"},{"stock","s_w_id","warehouse","w_id"},
      {"stock","s_i_id","item","i_id"},{"customer","c_w_id,c_d_id","district","d_w_id,d_id"},
      {"history","h_c_w_id,h_c_d_id,h_c_id","customer","c_w_id,c_d_id,c_id"},
      {"history","h_w_id,h_d_id","district","d_w_id,d_id"},
      {"oorder","o_w_id,o_d_id,o_c_id","customer","c_w_id,c_d_id,c_id"},
      {"new_order","no_w_id,no_d_id,no_o_id","oorder","o_w_id,o_d_id,o_id"},
      {"order_line","ol_w_id,ol_d_id,ol_o_id","oorder","o_w_id,o_d_id,o_id"},
      {"order_line","ol_supply_w_id,ol_i_id","stock","s_w_id,s_i_id"},
      {"nation","n_regionkey","region","r_regionkey"},{"supplier","su_nationkey","nation","n_nationkey"}};
  static void execute(Connection c,String sql)throws Exception {try(Statement s=c.createStatement()){s.execute(sql);}}
  static long count(Connection c,String sql)throws Exception {try(Statement s=c.createStatement();ResultSet rs=s.executeQuery(sql)){rs.next();return rs.getLong(1);}}
  static void check(boolean b,String message){if(!b)throw new IllegalStateException(message);}
  static void save(String file,JSONObject v)throws Exception {Files.writeString(Path.of(file),v.toString(2));}
  static JSONArray rows(Connection c,String sql)throws Exception {
    JSONArray a=new JSONArray();try(Statement s=c.createStatement();ResultSet rs=s.executeQuery(sql)){
      while(rs.next()){JSONArray row=new JSONArray();for(int i=1;i<=rs.getMetaData().getColumnCount();i++)row.put(rs.getObject(i));a.put(row);}}
    return a;
  }
  static WorkloadConfiguration config(String engine,String url,int scale,String benchmark){
    WorkloadConfiguration c=new WorkloadConfiguration();c.setDatabaseType(DatabaseType.get(engine));
    c.setBenchmarkName(benchmark);c.setUrl(url);c.setScaleFactor(scale);c.setBatchSize(128);c.setLoaderThreads(1);
    return c;
  }
  static boolean decimal(ResultSetMetaData m,int i)throws Exception {return m.getColumnType(i)==Types.DECIMAL||m.getColumnType(i)==Types.NUMERIC;}
  static Object value(ResultSet rs,ResultSetMetaData target,int i)throws Exception {
    if(rs.getObject(i)==null)return null;
    if(decimal(target,i))return rs.getBigDecimal(i).setScale(target.getScale(i),RoundingMode.HALF_UP);
    if(target.getColumnType(i)==Types.FLOAT||target.getColumnType(i)==Types.REAL)return rs.getFloat(i);
    if(target.getColumnType(i)==Types.DOUBLE)return rs.getDouble(i);
    if(target.getColumnType(i)==Types.TIMESTAMP)return rs.getTimestamp(i);
    if(target.getColumnType(i)==Types.INTEGER||target.getColumnType(i)==Types.SMALLINT)return rs.getInt(i);
    return rs.getString(i);
  }
  static String digest(Connection c,Connection schema)throws Exception {
    MessageDigest hash=MessageDigest.getInstance("SHA-256");
    for(int t=0;t<TABLES.length;t++){
      try(Statement ss=schema.createStatement();ResultSet sr=ss.executeQuery("SELECT * FROM "+TABLES[t]+" LIMIT 0");
          Statement s=c.createStatement();ResultSet rs=s.executeQuery("SELECT * FROM "+TABLES[t]+" ORDER BY "+KEYS[t])){
        ResultSetMetaData m=sr.getMetaData();hash.update(TABLES[t].getBytes(StandardCharsets.UTF_8));
        while(rs.next()){JSONArray row=new JSONArray();for(int i=1;i<=m.getColumnCount();i++){
          Object v=value(rs,m,i);
          if(v instanceof BigDecimal n)v=n.stripTrailingZeros().toPlainString();
          if(v instanceof Timestamp ts)v=ts.toLocalDateTime().toString();
          row.put(v==null?JSONObject.NULL:v);
        }hash.update((row.toString()+"\n").getBytes(StandardCharsets.UTF_8));}
      }
    }return HexFormat.of().formatHex(hash.digest());
  }
  static JSONObject inspect(String engine,String url,int scale,boolean initial)throws Exception {
    try(Connection c=DriverManager.getConnection(url)){
      JSONObject result=new JSONObject().put("engine",engine).put("databaseVersion",c.getMetaData().getDatabaseProductVersion())
          .put("driverVersion",c.getMetaData().getDriverVersion()).put("initial",initial);
      long[] expected={scale,10L*scale,100000,100000L*scale,30000L*scale,30000L*scale,
          30000L*scale,9000L*scale,count(c,"SELECT sum(o_ol_cnt) FROM oorder"),5,62,10000};
      JSONObject counts=new JSONObject();
      for(int i=0;i<TABLES.length;i++){long n=count(c,"SELECT count(*) FROM "+TABLES[i]);counts.put(TABLES[i],n);
        if(initial)check(n==expected[i],"Unexpected "+TABLES[i]+" count: "+n+", expected "+expected[i]);}
      check(count(c,"SELECT count(*) FROM order_line")==expected[8],"Order headers/lines disagree");
      check(count(c,"SELECT count(*) FROM district d JOIN (SELECT o_w_id,o_d_id,max(o_id)+1 n FROM oorder GROUP BY o_w_id,o_d_id) o ON d.d_w_id=o.o_w_id AND d.d_id=o.o_d_id WHERE d_next_o_id<>n")==0,"Next-order ID inconsistent");
      for(String[] fk:FKS){String[] child=fk[1].split(","),parent=fk[3].split(",");List<String> join=new ArrayList<>();
        for(int i=0;i<child.length;i++)join.add("c."+child[i]+"=p."+parent[i]);
        check(count(c,"SELECT count(*) FROM "+fk[0]+" c LEFT JOIN "+fk[2]+" p ON "+String.join(" AND ",join)+" WHERE p."+parent[0]+" IS NULL")==0,"Orphan in "+fk[0]);}
      result.put("counts",counts).put("foreignKeyRelationshipsChecked",12);
      if(engine.equals("sqlite")){
        check(count(c,"PRAGMA foreign_keys")==1,"SQLite foreign keys disabled");
        check(count(c,"SELECT 'a' LIKE 'A'")==0,"SQLite LIKE is not case-sensitive; use case_sensitive_like=true");
        JSONArray integrity=rows(c,"PRAGMA quick_check");check(integrity.toString().equals("[[\"ok\"]]"),"SQLite quick_check: "+integrity);
        result.put("quickCheck",integrity).put("foreignKeyCheck",rows(c,"PRAGMA foreign_key_check"));
        for(String setting:new String[]{"journal_mode","synchronous","busy_timeout","cache_size","page_size","read_uncommitted"})result.put(setting,rows(c,"PRAGMA "+setting));
      }else result.put("settings",rows(c,"SELECT name,value FROM duckdb_settings() WHERE name IN ('threads','memory_limit','checkpoint_threshold','access_mode') ORDER BY name"));
      return result.put("status","PASS");
    }
  }
  static void pair(String sqlite,String duck,int scale,String file)throws Exception {
    new TPCCBenchmark(config("duckdb",duck,scale,"tpcc")).createDatabase();
    new CHBenCHmark(config("duckdb",duck,scale,"chbenchmark")).createDatabase();
    try(Connection source=DriverManager.getConnection(sqlite);Connection dest=DriverManager.getConnection(duck)){
      source.setAutoCommit(false);dest.setAutoCommit(false);
      // Canonical initial clock protocol v1. Keep original NULL/delivered patterns.
      execute(source,"UPDATE customer SET c_since='2011-01-01 00:00:00.000'");
      execute(source,"UPDATE history SET h_date='2011-01-01 00:00:00.000'");
      execute(source,"UPDATE oorder SET o_entry_d=strftime('%Y-%m-%d %H:%M:%f','2011-01-01','+'||((o_w_id-1)*86400+(o_d_id-1)*3600+o_id)||' seconds')");
      execute(source,"UPDATE order_line SET ol_delivery_d=strftime('%Y-%m-%d %H:%M:%f',(SELECT o_entry_d FROM oorder WHERE o_w_id=ol_w_id AND o_d_id=ol_d_id AND o_id=ol_o_id),'+1 day') WHERE ol_delivery_d IS NOT NULL");
      for(String table:TABLES){
        try(Statement ss=dest.createStatement();ResultSet sr=ss.executeQuery("SELECT * FROM "+table+" LIMIT 0")){
          ResultSetMetaData m=sr.getMetaData();List<String> assignments=new ArrayList<>();
          for(int i=1;i<=m.getColumnCount();i++)if(decimal(m,i))assignments.add(m.getColumnName(i)+"=round("+m.getColumnName(i)+","+m.getScale(i)+")");
          if(!assignments.isEmpty())execute(source,"UPDATE "+table+" SET "+String.join(",",assignments));
          // Offline import only: no load-speed comparison or measured workload uses this path.
          try(DuckDBAppender insert=dest.unwrap(DuckDBConnection.class).createAppender(table);
              Statement s=source.createStatement();ResultSet rs=s.executeQuery("SELECT * FROM "+table)){
            int n=0;while(rs.next()){
              insert.beginRow();
              for(int i=1;i<=m.getColumnCount();i++){
                Object v=value(rs,m,i);
                if(v==null)insert.appendNull();
                else if(v instanceof BigDecimal decimal)insert.append(decimal);
                else if(v instanceof Timestamp timestamp)insert.append(timestamp.toLocalDateTime());
                else if(v instanceof Integer integer)insert.append(integer.intValue());
                else if(v instanceof Float real)insert.append(real.floatValue());
                else if(v instanceof Double real)insert.append(real.doubleValue());
                else insert.append(v.toString());
              }
              insert.endRow();n++;
            }
            System.out.println("Imported "+table+": "+n+" rows");
          }
        }
      }
      source.commit();dest.commit();
      String a=digest(source,dest),b=digest(dest,dest);check(a.equals(b),"Canonical logical data digest differs");
      source.commit();dest.commit();dest.setAutoCommit(true);execute(dest,"CHECKPOINT");
      save(file,new JSONObject().put("protocol","canonical-v2").put("logicalSha256",a)
          .put("decimalProtocol","Declared column scale, HALF_UP; SQLite stores numeric affinity")
          .put("clockProtocol","2011-01-01 + warehouse/day + district/hour + order/second; initial delivered +1day")
          .put("sqlite",inspect("sqlite",sqlite,scale,true)).put("duckdb",inspect("duckdb",duck,scale,true)));
    }
  }
  public static void main(String[] args)throws Exception {
    Class.forName("org.sqlite.JDBC");Class.forName("org.duckdb.DuckDBDriver");
    switch(args[0]){
      case "pair"->pair(args[1],args[2],Integer.parseInt(args[3]),args[4]);
      case "inspect"->save(args[4],inspect(args[1],args[2],Integer.parseInt(args[3]),args.length<6||Boolean.parseBoolean(args[5])));
      case "probe"->{JSONObject report=new JSONObject();for(String engine:new String[]{"sqlite","duckdb"}){
        String url=engine.equals("sqlite")?"jdbc:sqlite::memory:?case_sensitive_like=true":"jdbc:duckdb:";
        try(Connection c=DriverManager.getConnection(url)){report.put(engine,new JSONObject().put("databaseVersion",c.getMetaData().getDatabaseProductVersion()).put("driverVersion",c.getMetaData().getDriverVersion()).put("aLikeA",count(c,"SELECT CAST('a' LIKE 'A' AS INTEGER)")));}}
        save(args[1],report);}
      default->throw new IllegalArgumentException("pair sqlite-url duckdb-url scale json | inspect engine url scale json [initial] | probe json");
    }
  }
}
