package com.oltpbenchmark.api;

import com.oltpbenchmark.WorkloadConfiguration;
import com.oltpbenchmark.benchmarks.tpcc.TPCCBenchmark;
import com.oltpbenchmark.benchmarks.tpch.TPCHBenchmark;
import com.oltpbenchmark.util.RandomGenerator;
import com.oltpbenchmark.benchmarks.chbenchmark.CHBenCHmark;
import com.oltpbenchmark.types.DatabaseType;
import java.math.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.security.MessageDigest;
import java.sql.*;
import java.time.LocalDate;
import java.util.*;
import org.json.*;
import org.duckdb.DuckDBAppender;
import org.duckdb.DuckDBConnection;

/** Offline snapshot preparation/inspection. Never invoked inside a measured workload. */
public final class PortableData {
  static final String[] TABLES={"warehouse","district","item","stock","customer","history",
      "oorder","new_order","order_line","region","nation","supplier"};
  static final String[] KEYS={"w_id","d_w_id,d_id","i_id","s_w_id,s_i_id","c_w_id,c_d_id,c_id",
      "h_c_w_id,h_c_d_id,h_c_id,h_w_id,h_d_id,h_date,h_amount,h_data","o_w_id,o_d_id,o_id","no_w_id,no_d_id,no_o_id",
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
  static final String[] TPCH_TABLES={"region","nation","supplier","customer","part","partsupp","orders","lineitem"};
  static final String[] TPCH_KEYS={"r_regionkey","n_nationkey","s_suppkey","c_custkey","p_partkey",
      "ps_partkey,ps_suppkey","o_orderkey","l_orderkey,l_linenumber"};

  static String[] tables(String benchmark) {
    return switch (benchmark) {
      case "tpch" -> TPCH_TABLES;
      case "tpcc" -> Arrays.copyOf(TABLES, 9);
      default -> TABLES;
    };
  }

  static void execute(Connection c,String sql)throws Exception {try(Statement s=c.createStatement()){s.execute(sql);}}
  static long count(Connection c,String sql)throws Exception {try(Statement s=c.createStatement();ResultSet rs=s.executeQuery(sql)){rs.next();return rs.getLong(1);}}
  static void check(boolean b,String message){if(!b)throw new IllegalStateException(message);}
  static void save(String file,JSONObject v)throws Exception {Files.writeString(Path.of(file),v.toString(2));}
  static JSONArray rows(Connection c,String sql)throws Exception {
    JSONArray a=new JSONArray();try(Statement s=c.createStatement();ResultSet rs=s.executeQuery(sql)){
      while(rs.next()){JSONArray row=new JSONArray();for(int i=1;i<=rs.getMetaData().getColumnCount();i++)row.put(rs.getObject(i));a.put(row);}}
    return a;
  }
  static WorkloadConfiguration config(String engine,String url,double scale,String benchmark){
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
    if(target.getColumnType(i)==Types.DATE)return LocalDate.parse(rs.getString(i).substring(0,10));
    if(target.getColumnType(i)==Types.TIMESTAMP)return Timestamp.valueOf(rs.getString(i).replace('T',' '));
    if(target.getColumnType(i)==Types.BIGINT)return rs.getLong(i);
    if(target.getColumnType(i)==Types.INTEGER||target.getColumnType(i)==Types.SMALLINT)return rs.getInt(i);
    return rs.getString(i);
  }
  static String digest(Connection c,Connection schema,String benchmark)throws Exception {
    String[] tables=tables(benchmark), keys=benchmark.equals("tpch")?TPCH_KEYS:KEYS;
    MessageDigest hash=MessageDigest.getInstance("SHA-256");
    for(int t=0;t<tables.length;t++){
      try(Statement ss=schema.createStatement();ResultSet sr=ss.executeQuery("SELECT * FROM "+tables[t]+" LIMIT 0");
          Statement s=c.createStatement();ResultSet rs=s.executeQuery("SELECT * FROM "+tables[t]+" ORDER BY "+keys[t])){
        ResultSetMetaData m=sr.getMetaData();hash.update(tables[t].getBytes(StandardCharsets.UTF_8));
        while(rs.next()){JSONArray row=new JSONArray();for(int i=1;i<=m.getColumnCount();i++){
          Object v=value(rs,m,i);
          if(v instanceof BigDecimal n)v=n.stripTrailingZeros().toPlainString();
          if(v instanceof Timestamp ts)v=ts.toLocalDateTime().toString();
          row.put(v==null?JSONObject.NULL:v);
        }hash.update((row.toString()+"\n").getBytes(StandardCharsets.UTF_8));}
      }
    }return HexFormat.of().formatHex(hash.digest());
  }
  static JSONObject inspect(String engine,String url,double scale,boolean initial,String benchmark)throws Exception {
    try(Connection c=DriverManager.getConnection(url)){
      JSONObject result=new JSONObject().put("engine",engine).put("databaseVersion",c.getMetaData().getDatabaseProductVersion())
          .put("driverVersion",c.getMetaData().getDriverVersion()).put("initial",initial);
      if (benchmark.equals("tpch")) {
        inspectTPCH(c, scale, result);
        String catalog = switch (engine) {
          case "postgres" -> "SELECT indexname, indexdef FROM pg_indexes WHERE schemaname='public'";
          case "sqlite" -> "SELECT name, sql FROM sqlite_master WHERE type='index' AND tbl_name NOT LIKE 'sqlite_%'";
          default -> "SELECT index_name, sql FROM duckdb_indexes() WHERE schema_name='main'";
        };
        JSONArray indexes = rows(c, catalog + " ORDER BY 1");
        List<String> names = new ArrayList<>();
        for (int i=0; i<indexes.length(); i++) names.add(indexes.getJSONArray(i).getString(0));
        check(names.equals(List.of("lineitem_orderkey_idx", "lineitem_partsupp_idx",
            "orders_custkey_idx", "partsupp_partkey_idx")), "Unexpected TPC-H indexes: " + indexes);
        result.put("indexes", indexes);
      } else {
        inspectOrders(c, (int) scale, initial, benchmark, result);
      }
      if(engine.equals("sqlite")){
        check(count(c,"PRAGMA foreign_keys")==1,"SQLite foreign keys disabled");
        check(count(c,"SELECT 'a' LIKE 'A'")==0,"SQLite LIKE is not case-sensitive; use case_sensitive_like=true");
        JSONArray integrity=rows(c,"PRAGMA quick_check");check(integrity.toString().equals("[[\"ok\"]]"),"SQLite quick_check: "+integrity);
        JSONArray foreignKeys = rows(c,"PRAGMA foreign_key_check");
        check(foreignKeys.isEmpty(), "SQLite foreign_key_check: " + foreignKeys);
        result.put("quickCheck",integrity).put("foreignKeyCheck",foreignKeys);
        for(String setting:new String[]{"journal_mode","synchronous","busy_timeout","cache_size","page_size","read_uncommitted"})result.put(setting,rows(c,"PRAGMA "+setting));
      }else if(engine.equals("postgres")){
        result.put("settings",rows(c,"SELECT name,setting,unit FROM pg_settings WHERE name IN ('fsync','full_page_writes','synchronous_commit','wal_level','shared_buffers','work_mem','autovacuum','max_parallel_workers_per_gather','transaction_isolation','timezone') ORDER BY name"));
        check(count(c,"SELECT count(*) FROM pg_settings WHERE name IN ('fsync','synchronous_commit','full_page_writes') AND setting='on'")==3,"Unsafe PostgreSQL durability");
        result.put("database_bytes",count(c,"SELECT pg_database_size(current_database())"));
      }else result.put("settings",rows(c,"SELECT name,value FROM duckdb_settings() WHERE name IN ('threads','memory_limit','checkpoint_threshold','access_mode') ORDER BY name"));
      return result.put("status","PASS");
    }
  }
  static void inspectOrders(Connection c,int scale,boolean initial,String benchmark,JSONObject result)throws Exception {
    long[] expected={scale,10L*scale,100000,100000L*scale,30000L*scale,30000L*scale,
        30000L*scale,9000L*scale,count(c,"SELECT sum(o_ol_cnt) FROM oorder"),5,62,10000};
    String[] tables=tables(benchmark);
    JSONObject counts=new JSONObject();
    for(int i=0;i<tables.length;i++){
      long n=count(c,"SELECT count(*) FROM "+tables[i]);counts.put(tables[i],n);
      if(initial)check(n==expected[i],"Unexpected "+tables[i]+" count: "+n+", expected "+expected[i]);
    }
    check(count(c,"SELECT count(*) FROM order_line")==expected[8],"Order headers/lines disagree");
    check(count(c,"SELECT count(*) FROM district d JOIN (SELECT o_w_id,o_d_id,max(o_id)+1 n FROM oorder GROUP BY o_w_id,o_d_id) o ON d.d_w_id=o.o_w_id AND d.d_id=o.o_d_id WHERE d_next_o_id<>n")==0,"Next-order ID inconsistent");
    int references = benchmark.equals("tpcc") ? 10 : FKS.length;
    for(int i=0;i<references;i++){
      String[] fk=FKS[i], child=fk[1].split(","), parent=fk[3].split(",");
      List<String> join=new ArrayList<>();
      for(int k=0;k<child.length;k++) join.add("c."+child[k]+"=p."+parent[k]);
      check(count(c,"SELECT count(*) FROM "+fk[0]+" c LEFT JOIN "+fk[2]+" p ON "+String.join(" AND ",join)+" WHERE p."+parent[0]+" IS NULL")==0,"Orphan in "+fk[0]);
    }
    result.put("counts",counts).put("foreignKeyRelationshipsChecked",references);
  }

  static void inspectTPCH(Connection c,double scale,JSONObject result)throws Exception {
    long[] expected={5,25,(long)(10000*scale),(long)(150000*scale),(long)(200000*scale),
        4*(long)(200000*scale),(long)(1500000*scale)};
    JSONObject counts=new JSONObject();
    for(int i=0;i<TPCH_TABLES.length;i++){
      long n=count(c,"SELECT count(*) FROM "+TPCH_TABLES[i]);
      check(i<expected.length?n==expected[i]:n>=expected[6]&&n<=7*expected[6],
          "Unexpected TPC-H "+TPCH_TABLES[i]+" count: "+n);
      check(count(c,"SELECT count(*) FROM (SELECT "+TPCH_KEYS[i]+" FROM "+TPCH_TABLES[i]
          +" GROUP BY "+TPCH_KEYS[i]+" HAVING count(*)>1) duplicates")==0,"Duplicate "+TPCH_TABLES[i]+" key");
      counts.put(TPCH_TABLES[i],n);
    }
    String[][] references={
        {"nation","region","n_regionkey=r_regionkey","r_regionkey"},
        {"supplier","nation","s_nationkey=n_nationkey","n_nationkey"},
        {"customer","nation","c_nationkey=n_nationkey","n_nationkey"},
        {"partsupp","part","ps_partkey=p_partkey","p_partkey"},
        {"partsupp","supplier","ps_suppkey=s_suppkey","s_suppkey"},
        {"orders","customer","o_custkey=c_custkey","c_custkey"},
        {"lineitem","orders","l_orderkey=o_orderkey","o_orderkey"},
        {"lineitem","partsupp","l_partkey=ps_partkey AND l_suppkey=ps_suppkey","ps_partkey"}};
    for(String[] fk:references)
      check(count(c,"SELECT count(*) FROM "+fk[0]+" LEFT JOIN "+fk[1]+" ON "+fk[2]+" WHERE "+fk[3]+" IS NULL")==0,
          "TPC-H missing reference: "+Arrays.toString(fk));
    result.put("counts",counts).put("foreignKeyRelationshipsChecked",references.length);
  }

  static void pair(String sqlite,String duck,double scale,String file,String benchmark)throws Exception {
    if (benchmark.equals("tpch")) {
      new TPCHBenchmark(config("duckdb",duck,scale,"tpch")).createDatabase();
    } else {
      new TPCCBenchmark(config("duckdb",duck,scale,"tpcc")).createDatabase();
      if (benchmark.equals("ch")) new CHBenCHmark(config("duckdb",duck,scale,"chbenchmark")).createDatabase();
    }
    try(Connection source=DriverManager.getConnection(sqlite);Connection dest=DriverManager.getConnection(duck)){
      source.setAutoCommit(false);dest.setAutoCommit(false);
      // Canonical initial clock protocol v1. Keep original NULL/delivered patterns.
      if (!benchmark.equals("tpch")) {
        execute(source,"UPDATE customer SET c_since='2011-01-01 00:00:00.000'");
      execute(source,"UPDATE history SET h_date='2011-01-01 00:00:00.000'");
      execute(source,"UPDATE oorder SET o_entry_d=strftime('%Y-%m-%d %H:%M:%f','2011-01-01','+'||((o_w_id-1)*86400+(o_d_id-1)*3600+o_id)||' seconds')");
      execute(source,"UPDATE order_line SET ol_delivery_d=strftime('%Y-%m-%d %H:%M:%f',(SELECT o_entry_d FROM oorder WHERE o_w_id=ol_w_id AND o_d_id=ol_d_id AND o_id=ol_o_id),'+1 day') WHERE ol_delivery_d IS NOT NULL");
      }
      for(String table:tables(benchmark)){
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
                else if(v instanceof LocalDate date)insert.append(date);
                else if(v instanceof Timestamp timestamp)insert.append(timestamp.toLocalDateTime());
                else if(v instanceof Long integer)insert.append(integer.longValue());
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
      String a=digest(source,dest,benchmark),b=digest(dest,dest,benchmark);check(a.equals(b),"Canonical logical data digest differs");
      source.commit();dest.commit();dest.setAutoCommit(true);execute(dest,"CHECKPOINT");
      save(file,new JSONObject().put("protocol","canonical-v2").put("logicalSha256",a)
          .put("decimalProtocol","Declared column scale, HALF_UP; SQLite stores numeric affinity")
          .put("clockProtocol",benchmark.equals("tpch")?"Generated ISO calendar dates":"2011-01-01 + warehouse/day + district/hour + order/second; initial delivered +1day")
          .put("sqlite",inspect("sqlite",sqlite,scale,true,benchmark)).put("duckdb",inspect("duckdb",duck,scale,true,benchmark)));
    }
  }
  static void postgres(String sqlite,String duck,String url,double scale,String file,String benchmark)throws Exception {
    // Managed read-only TPC-H uses the same four indexes and audited keys as SQLite and DuckDB.
    if(benchmark.equals("tpch")) {
      TPCHBenchmark tpch = new TPCHBenchmark(config("postgres",url,scale,"tpch"));
      tpch.runScript(tpch.getDatabaseDDLPath(null));
    }
    else {
      new TPCCBenchmark(config("postgres",url,scale,"tpcc")).createDatabase();
      if(benchmark.equals("ch")) new CHBenCHmark(config("postgres",url,scale,"chbenchmark")).createDatabase();
    }
    try(Connection source=DriverManager.getConnection(sqlite);
        Connection schema=DriverManager.getConnection(duck);
        Connection dest=DriverManager.getConnection(url)){
      dest.setAutoCommit(false);
      // PostgreSQL CHAR pads values. Preserve canonical text including significant spaces.
      for(JSONArray change : charColumns(dest))
        execute(dest,"ALTER TABLE "+change.getString(0)+" ALTER COLUMN "+change.getString(1)
            +" TYPE varchar("+change.getInt(2)+")");
      for(String table:tables(benchmark)){
        try(Statement ss=schema.createStatement();ResultSet sr=ss.executeQuery("SELECT * FROM "+table+" LIMIT 0");
            Statement s=source.createStatement();ResultSet rs=s.executeQuery("SELECT * FROM "+table)){
          ResultSetMetaData m=sr.getMetaData();
          String params=String.join(",",Collections.nCopies(m.getColumnCount(),"?"));
          try(PreparedStatement insert=dest.prepareStatement("INSERT INTO "+table+" VALUES ("+params+")")){
            int n=0;
            while(rs.next()){
              for(int i=1;i<=m.getColumnCount();i++)insert.setObject(i,value(rs,m,i));
              insert.addBatch();
              if(++n%1024==0)insert.executeBatch();
              if(n%32768==0)dest.commit();
            }
            insert.executeBatch();
            dest.commit();
          }
        }
      }
      String hash=digest(dest,schema,benchmark);
      save(file,inspect("postgres",url,scale,true,benchmark).put("logicalSha256",hash));
    }
  }

  static List<JSONArray> charColumns(Connection c)throws Exception {
    List<JSONArray> result=new ArrayList<>();
    for(Object row:rows(c,"SELECT table_name,column_name,character_maximum_length FROM information_schema.columns WHERE table_schema='public' AND data_type='character'"))
      result.add((JSONArray)row);
    return result;
  }

  static void captureQueries(String engine,String url,String benchmark,double scale,int seed,Path output)throws Exception {
    String plugin=benchmark.equals("tpch")?"tpch":"chbenchmark";
    WorkloadConfiguration cfg=config(engine,url,scale,plugin);
    BenchmarkModule module=benchmark.equals("tpch")?new TPCHBenchmark(cfg):new CHBenCHmark(cfg);
    List<TransactionType> types=new ArrayList<>();
    for(int i=1;i<=22;i++) types.add(module.initTransactionType("Q"+i,i,0,0));
    cfg.setTransTypes(new TransactionTypes(types));
    Map<TransactionType,Procedure> procedures=module.getProcedures();
    JSONArray report=new JSONArray();
    try(Connection c=BenchmarkModule.openEmbeddedConnection(url)){
      c.setAutoCommit(false);
      for(TransactionType type:types){
        Procedure procedure=procedures.get(type);
        String query=procedure.getClass().getSimpleName();
        JSONObject outcome=new JSONObject().put("query",query);
        try(PreparedStatement p=procedure instanceof com.oltpbenchmark.benchmarks.tpch.procedures.GenericQuery tpch
                ?tpch.prepareQuery(c,new RandomGenerator(seed + type.getId()),scale)
                :((com.oltpbenchmark.benchmarks.chbenchmark.queries.GenericQuery)procedure).prepareQuery(c);
            ResultSet rs=p.executeQuery()){
          JSONArray rows=new JSONArray();
          int columns=rs.getMetaData().getColumnCount();
          while(rs.next()){
            JSONArray row=new JSONArray();
            for(int i=1;i<=columns;i++){
              Object value=rs.getObject(i);
              if(value instanceof Number number){
                row.put(new JSONObject().put("number",number.toString()));
              } else {
                row.put(value==null?JSONObject.NULL:value.toString());
              }
            }
            rows.put(row);
          }
          Files.writeString(output.resolve(query+".json"),rows.toString());
          outcome.put("status","PASS").put("rows",rows.length());
        } catch(SQLException failure){
          outcome.put("status","FAIL").put("error",failure.toString());
        } finally {
          c.rollback();
        }
        report.put(outcome);
        save(output.resolve("queries.json").toString(), new JSONObject().put("queries",report));
      }
    }
  }

  static void attachmentProbe(Path file,String writerEngine,String readerEngine)throws Exception {
    String nativeUrl="jdbc:sqlite:"+file+"?journal_mode=WAL&synchronous=FULL&busy_timeout=3000";
    if(writerEngine.equals("read-only")){
      try(Connection c=DriverManager.getConnection(nativeUrl)){
        execute(c,"CREATE TABLE probe(id INTEGER PRIMARY KEY, value INTEGER NOT NULL)");
        execute(c,"INSERT INTO probe VALUES(1,10)");
      }
      try(Connection c=BenchmarkModule.openEmbeddedConnection("jdbc:duckdb:sqlite:ro:"+file)){
        check(count(c,"SELECT value FROM probe WHERE id=1")==10,"SQLite attachment returned wrong data");
      }
      return;
    }
    boolean duck = writerEngine.equals("native-duckdb");
    if (duck) nativeUrl = "jdbc:duckdb:"+file;
    String writer=writerEngine.equals("sqlite")||duck?nativeUrl:"jdbc:duckdb:sqlite:rw:"+file;
    String reader=readerEngine.equals("sqlite")||duck?nativeUrl:"jdbc:duckdb:sqlite:ro:"+file;
    try(Connection c=DriverManager.getConnection(nativeUrl)){
      execute(c,"CREATE TABLE probe(id INTEGER PRIMARY KEY, value INTEGER NOT NULL)");
      execute(c,"INSERT INTO probe VALUES(1,10)");
    }
    try(Connection a=BenchmarkModule.openEmbeddedConnection(writer);
        Connection b=BenchmarkModule.openEmbeddedConnection(reader)){
      a.setAutoCommit(false);
      execute(a,"UPDATE probe SET value=20 WHERE id=1");
      check(count(b,"SELECT value FROM probe WHERE id=1")==10,"Reader saw an uncommitted update");
      a.rollback();
      check(count(b,"SELECT value FROM probe WHERE id=1")==10,"Rollback did not restore initial value");
      execute(a,"UPDATE probe SET value=30 WHERE id=1");
      if (readerEngine.equals("sqlite") || duck) {
        b.setAutoCommit(false);
        try {
          execute(b,"UPDATE probe SET value=50 WHERE id=1");
          throw new IllegalStateException("Competing writes to the same row both succeeded");
        } catch (SQLException conflict) {
          String message = conflict.getMessage().toLowerCase(Locale.ROOT);
          check(message.contains("busy") || message.contains("locked") || message.contains("conflict"),
              "Unexpected concurrent-write failure: " + conflict);
        } finally {
          b.rollback();
          b.setAutoCommit(true);
        }
      }
      a.commit();
      check(count(b,"SELECT value FROM probe WHERE id=1")==30,"Reader did not observe committed update");
    }
    try(Connection c=DriverManager.getConnection(nativeUrl)){
      check(count(c,"SELECT value FROM probe WHERE id=1")==30,"Commit did not persist in SQLite storage");
    }
  }

  public static void main(String[] args)throws Exception {
    Class.forName("org.sqlite.JDBC");Class.forName("org.duckdb.DuckDBDriver");
    switch(args[0]){
      case "pg-probe"->{try(Connection c=DriverManager.getConnection(args[1])){check(count(c,"SELECT 1")==1,"JDBC probe failed");save(args[2],new JSONObject().put("status","PASS").put("version",c.getMetaData().getDatabaseProductVersion()));}}
      case "postgres"->postgres(args[1],args[2],args[3]+"&reWriteBatchedInserts=true",Double.parseDouble(args[4]),args[5],args[6]);
      case "pair"->pair(args[1],args[2],Double.parseDouble(args[3]),args[4],args.length>5?args[5]:"ch");
      case "inspect"->save(args[4],inspect(args[1],args[2],Double.parseDouble(args[3]),args.length<6||Boolean.parseBoolean(args[5]),args.length>6?args[6]:"ch"));
      case "queries"->captureQueries(args[1],args[2],args[3],Double.parseDouble(args[4]),
          Integer.parseInt(args[5]),Path.of(args[6]));
      case "attachment"->attachmentProbe(Path.of(args[1]),args[2],args[3]);
      case "attached-digest"->{
        try(Connection attached=BenchmarkModule.openEmbeddedConnection(args[1]);
            Connection schema=DriverManager.getConnection(args[2])) {
          save(args[4], new JSONObject().put("logicalSha256",digest(attached,schema,args[3])));
        }
      }
      case "install-extension"->{
        try(Connection c=DriverManager.getConnection("jdbc:duckdb:")){
          execute(c,"SET home_directory='/app'");
          execute(c,"INSTALL sqlite");
        }
      }
      case "probe"->{JSONObject report=new JSONObject();for(String engine:new String[]{"sqlite","duckdb"}){
        String url=engine.equals("sqlite")?"jdbc:sqlite::memory:?case_sensitive_like=true":"jdbc:duckdb:";
        try(Connection c=DriverManager.getConnection(url)){report.put(engine,new JSONObject().put("databaseVersion",c.getMetaData().getDatabaseProductVersion()).put("driverVersion",c.getMetaData().getDriverVersion()).put("aLikeA",count(c,"SELECT CAST('a' LIKE 'A' AS INTEGER)")));}}
        save(args[1],report);}
      default->throw new IllegalArgumentException("pair sqlite-url duckdb-url scale json | inspect engine url scale json [initial] | probe json");
    }
  }
}
