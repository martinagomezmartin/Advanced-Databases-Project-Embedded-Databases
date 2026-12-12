package com.oltpbenchmark.api;

import com.oltpbenchmark.BenchmarkState;
import com.oltpbenchmark.WorkloadConfiguration;
import com.oltpbenchmark.benchmarks.chbenchmark.CHBenCHmark;
import com.oltpbenchmark.benchmarks.tpcc.TPCCBenchmark;
import com.oltpbenchmark.benchmarks.tpcc.TPCCWorker;
import com.oltpbenchmark.types.DatabaseType;
import com.oltpbenchmark.types.TransactionStatus;
import java.io.*;
import java.math.BigDecimal;
import java.nio.file.*;
import java.security.MessageDigest;
import java.sql.*;
import java.util.*;
import org.json.*;

/** Correctness audit utility. Compile normally; do not use Java source-file launching. */
public final class EmbeddedCHAudit {
  static final String[] TABLES = {"warehouse", "district", "item", "stock", "customer",
      "history", "oorder", "new_order", "order_line", "region", "nation", "supplier"};
  static final String[] KEYS = {"w_id", "d_w_id,d_id", "i_id", "s_w_id,s_i_id",
      "c_w_id,c_d_id,c_id", "", "o_w_id,o_d_id,o_id", "no_w_id,no_d_id,no_o_id",
      "ol_w_id,ol_d_id,ol_o_id,ol_number", "r_regionkey", "n_nationkey", "su_suppkey"};
  static final String[][] FKS = {
      {"stock","s_w_id","warehouse","w_id"}, {"stock","s_i_id","item","i_id"},
      {"district","d_w_id","warehouse","w_id"},
      {"customer","c_w_id,c_d_id","district","d_w_id,d_id"},
      {"history","h_c_w_id,h_c_d_id,h_c_id","customer","c_w_id,c_d_id,c_id"},
      {"history","h_w_id,h_d_id","district","d_w_id,d_id"},
      {"oorder","o_w_id,o_d_id,o_c_id","customer","c_w_id,c_d_id,c_id"},
      {"new_order","no_w_id,no_d_id,no_o_id","oorder","o_w_id,o_d_id,o_id"},
      {"order_line","ol_w_id,ol_d_id,ol_o_id","oorder","o_w_id,o_d_id,o_id"},
      {"order_line","ol_supply_w_id,ol_i_id","stock","s_w_id,s_i_id"},
      {"nation","n_regionkey","region","r_regionkey"},
      {"supplier","su_nationkey","nation","n_nationkey"}};
  static DatabaseType engine;
  static Path out;

  static WorkloadConfiguration config(String name, String url) {
    WorkloadConfiguration c = new WorkloadConfiguration();
    c.setDatabaseType(engine); c.setBenchmarkName(name); c.setUrl(url);
    c.setScaleFactor(1); c.setBatchSize(128); c.setLoaderThreads(1); c.setRandomSeed(42);
    c.setTerminals(1); c.setMaxRetries(3);
    c.setIsolationMode(engine != DatabaseType.SQLITE ? "TRANSACTION_REPEATABLE_READ" : "TRANSACTION_SERIALIZABLE");
    c.setTransTypes(new TransactionTypes(new ArrayList<>()));
    return c;
  }
  static void save(String name, Object data) throws Exception {
    Files.writeString(out.resolve(name), data instanceof JSONObject ? ((JSONObject)data).toString(2) : data.toString());
  }
  static long count(Connection c, String sql) throws Exception {
    try (Statement s=c.createStatement(); ResultSet r=s.executeQuery(sql)) {r.next(); return r.getLong(1);}
  }
  static BigDecimal number(Connection c, String sql) throws Exception {
    try (Statement s=c.createStatement(); ResultSet r=s.executeQuery(sql)) {r.next(); BigDecimal n=r.getBigDecimal(1); return n==null ? BigDecimal.ZERO : n;}
  }
  static void require(boolean value, String message) {if(!value) throw new AssertionError(message);}
  static JSONArray rows(Connection c, String sql) throws Exception {
    JSONArray a=new JSONArray();
    try(Statement s=c.createStatement(); ResultSet r=s.executeQuery(sql)) {
      ResultSetMetaData m=r.getMetaData();
      while(r.next()) {JSONArray row=new JSONArray(); for(int i=1;i<=m.getColumnCount();i++) {
        Object v=r.getObject(i);
        if(v==null) row.put(JSONObject.NULL);
        else if(v instanceof Double && !Double.isFinite((Double)v)) row.put(new JSONObject().put("special",v.toString()));
        else if(v instanceof Number) row.put(new JSONObject().put("n",new BigDecimal(v.toString()).stripTrailingZeros().toPlainString()));
        else if(v instanceof Timestamp) row.put(new JSONObject().put("t",((Timestamp)v).toLocalDateTime().toString()));
        else row.put(new JSONObject().put("s",v.toString()));
      } a.put(row);}
    } return a;
  }
  static void schema(String url) throws Exception {
    new TPCCBenchmark(config("tpcc",url)).createDatabase();
    new CHBenCHmark(config("chbenchmark",url)).createDatabase();
  }
  static void validate(String url) throws Exception {
    JSONObject report=new JSONObject(); JSONArray tables=new JSONArray(), refs=new JSONArray();
    try(Connection c=DriverManager.getConnection(url)) {
      report.put("version",c.getMetaData().getDatabaseProductVersion());
      long[] expected={1,10,100000,100000,30000,30000,30000,9000,count(c,"SELECT sum(o_ol_cnt) FROM oorder"),5,62,10000};
      for(int i=0;i<TABLES.length;i++) {
        String table=TABLES[i]; JSONObject t=new JSONObject().put("table",table).put("pk",KEYS[i]);
        long n=count(c,"SELECT count(*) FROM "+table); t.put("rows",n).put("expected",expected[i]);
        long dup=KEYS[i].isEmpty()?0:count(c,"SELECT count(*) FROM (SELECT "+KEYS[i]+" FROM "+table+" GROUP BY "+KEYS[i]+" HAVING count(*)>1) d");
        t.put("duplicateKeys",dup);
        List<String> conditions=new ArrayList<>(); JSONArray columns=new JSONArray();
        try(Statement s=c.createStatement();ResultSet r=s.executeQuery("SELECT * FROM "+table+" LIMIT 0")) {
          ResultSetMetaData m=r.getMetaData();
          for(int k=1;k<=m.getColumnCount();k++) {
            String col=m.getColumnName(k).toLowerCase(Locale.ROOT);
            boolean nullable=col.equals("o_carrier_id")||col.equals("ol_delivery_d");
            if(!nullable) conditions.add(col+" IS NULL");
            columns.put(new JSONObject().put("name",col).put("type",m.getColumnTypeName(k)).put("allowedNull",nullable));
          }
        }
        long nulls=count(c,"SELECT count(*) FROM "+table+" WHERE "+String.join(" OR ",conditions));
        t.put("unexpectedNullRows",nulls).put("columns",columns);
        t.put("status", n==expected[i]&&dup==0&&nulls==0 ? "PASS":"FAIL"); tables.put(t);
      }
      for(String[] fk:FKS) {
        String[] child=fk[1].split(","), parent=fk[3].split(","); List<String> eq=new ArrayList<>();
        for(int i=0;i<child.length;i++) eq.add("p."+parent[i]+"=x."+child[i]);
        long invalid=count(c,"SELECT count(*) FROM "+fk[0]+" x WHERE NOT EXISTS (SELECT 1 FROM "+fk[2]+" p WHERE "+String.join(" AND ",eq)+")");
        refs.put(new JSONObject().put("child",fk[0]+"("+fk[1]+")").put("parent",fk[2]+"("+fk[3]+")").put("invalid",invalid));
      }
      report.put("orderLineHeaderDifference", count(c,"SELECT count(*) FROM order_line")-count(c,"SELECT sum(o_ol_cnt) FROM oorder"));
      report.put("nullableOrderCarriers",count(c,"SELECT count(*) FROM oorder WHERE o_carrier_id IS NULL"));
      report.put("nullableDeliveryDates",count(c,"SELECT count(*) FROM order_line WHERE ol_delivery_d IS NULL"));
      report.put("settings",engine==DatabaseType.SQLITE ? rows(c,"PRAGMA compile_options") : rows(c,"SELECT name,value FROM duckdb_settings() WHERE name IN ('threads','memory_limit','access_mode','checkpoint_threshold','preserve_insertion_order') ORDER BY name"));
      if(engine==DatabaseType.SQLITE) {
        report.put("foreignKeys",count(c,"PRAGMA foreign_keys"));
        report.put("foreignKeyCheck",rows(c,"PRAGMA foreign_key_check"));
        for(String pragma:new String[]{"journal_mode","synchronous","cache_size","busy_timeout","page_size","read_uncommitted"}) report.put(pragma,rows(c,"PRAGMA "+pragma));
        JSONArray definitions=new JSONArray(); for(String table:TABLES) definitions.put(new JSONObject().put("table",table).put("foreignKeys",rows(c,"PRAGMA foreign_key_list("+table+")")).put("indexes",rows(c,"PRAGMA index_list("+table+")"))); report.put("constraints",definitions);
      } else {
        report.put("constraints",rows(c,"SELECT table_name,constraint_type,constraint_text FROM duckdb_constraints() WHERE schema_name='main' ORDER BY table_name,constraint_index"));
        report.put("indexes",rows(c,"SELECT table_name,index_name,sql FROM duckdb_indexes() WHERE schema_name='main' ORDER BY table_name,index_name"));
      }
      report.put("tables",tables).put("references",refs);
      save("schema-data.json",report);
    }
  }
  static void invariants(String url)throws Exception {
    LinkedHashMap<String,String> checks=new LinkedHashMap<>();
    checks.put("warehouseDomain","SELECT count(*) FROM warehouse WHERE w_id<>1");
    checks.put("districtDomain","SELECT count(*) FROM district WHERE d_id NOT BETWEEN 1 AND 10");
    checks.put("itemDomain","SELECT count(*) FROM item WHERE i_id NOT BETWEEN 1 AND 100000");
    checks.put("customerDomain","SELECT count(*) FROM customer WHERE c_id NOT BETWEEN 1 AND 3000");
    checks.put("orderDomain","SELECT count(*) FROM oorder WHERE o_id NOT BETWEEN 1 AND 3000 OR o_ol_cnt NOT BETWEEN 5 AND 15 OR o_all_local<>1");
    checks.put("newOrderDomain","SELECT count(*) FROM new_order WHERE no_o_id NOT BETWEEN 2101 AND 3000");
    checks.put("supplierDomain","SELECT count(*) FROM supplier WHERE su_suppkey NOT BETWEEN 1 AND 10000");
    checks.put("regionDomain","SELECT count(*) FROM region WHERE r_regionkey NOT BETWEEN 1 AND 5");
    checks.put("nationDomain","SELECT count(*) FROM nation WHERE NOT (n_nationkey BETWEEN 48 AND 57 OR n_nationkey BETWEEN 65 AND 90 OR n_nationkey BETWEEN 97 AND 122)");
    checks.put("historyPerCustomer","SELECT count(*) FROM (SELECT h_c_w_id,h_c_d_id,h_c_id FROM history GROUP BY h_c_w_id,h_c_d_id,h_c_id HAVING count(*)<>1) h");
    checks.put("historyCoverage","SELECT count(*) FROM (SELECT c_w_id,c_d_id,c_id FROM customer EXCEPT SELECT h_c_w_id,h_c_d_id,h_c_id FROM history) missing");
    checks.put("linesPerOrder","SELECT count(*) FROM (SELECT o_w_id,o_d_id,o_id,o_ol_cnt FROM oorder o LEFT JOIN order_line l ON l.ol_w_id=o.o_w_id AND l.ol_d_id=o.o_d_id AND l.ol_o_id=o.o_id GROUP BY o_w_id,o_d_id,o_id,o_ol_cnt HAVING count(l.ol_number)<>o_ol_cnt OR min(l.ol_number)<>1 OR max(l.ol_number)<>o_ol_cnt) x");
    checks.put("initialQuantity","SELECT count(*) FROM order_line WHERE ol_quantity<>5");
    checks.put("initialDeliveryNullPattern","SELECT count(*) FROM order_line WHERE (ol_o_id>=2101 AND ol_delivery_d IS NOT NULL) OR (ol_o_id<2101 AND ol_delivery_d IS NULL)");
    checks.put("initialCarrierNullPattern","SELECT count(*) FROM oorder WHERE (o_id>=2101 AND o_carrier_id IS NOT NULL) OR (o_id<2101 AND (o_carrier_id IS NULL OR o_carrier_id NOT BETWEEN 1 AND 10))");
    checks.put("deliveredInitialAmount","SELECT count(*) FROM order_line WHERE ol_o_id<2101 AND ol_amount<>0");
    checks.put("unprocessedInitialAmount","SELECT count(*) FROM order_line WHERE ol_o_id>=2101 AND (round(ol_amount,2)<0.01 OR round(ol_amount,2)>9999.99)");
    JSONObject report=new JSONObject();try(Connection c=DriverManager.getConnection(url)){for(Map.Entry<String,String> check:checks.entrySet()){long failures=count(c,check.getValue());report.put(check.getKey(),new JSONObject().put("violations",failures).put("status",failures==0?"PASS":"FAIL").put("sql",check.getValue()));}}save("native-invariants.json",report);
  }
  static void post(String url) throws Exception {
    LinkedHashMap<String,String> checks=new LinkedHashMap<>();
    for(String[] fk:FKS) {
      String[] child=fk[1].split(","), parent=fk[3].split(",");
      List<String> joins=new ArrayList<>();
      for(int i=0;i<child.length;i++)joins.add("c."+child[i]+"=p."+parent[i]);
      checks.put("reference-"+fk[0]+"-"+fk[1],"SELECT count(*) FROM "+fk[0]+" c LEFT JOIN "+fk[2]+" p ON "+String.join(" AND ",joins)+" WHERE p."+parent[0]+" IS NULL");
    }
    checks.put("linesPerOrder","SELECT count(*) FROM (SELECT o_w_id,o_d_id,o_id,o_ol_cnt FROM oorder o LEFT JOIN order_line l ON l.ol_w_id=o.o_w_id AND l.ol_d_id=o.o_d_id AND l.ol_o_id=o.o_id GROUP BY o_w_id,o_d_id,o_id,o_ol_cnt HAVING count(l.ol_number)<>o_ol_cnt OR min(l.ol_number)<>1 OR max(l.ol_number)<>o_ol_cnt) x");
    checks.put("nextOrder","SELECT count(*) FROM district d JOIN (SELECT o_w_id,o_d_id,max(o_id)+1 AS expected FROM oorder GROUP BY o_w_id,o_d_id) o ON d.d_w_id=o.o_w_id AND d.d_id=o.o_d_id WHERE d.d_next_o_id<>o.expected");
    checks.put("pendingCarrier","SELECT count(*) FROM new_order n JOIN oorder o ON n.no_w_id=o.o_w_id AND n.no_d_id=o.o_d_id AND n.no_o_id=o.o_id WHERE o.o_carrier_id IS NOT NULL");
    JSONObject report=new JSONObject();
    try(Connection c=DriverManager.getConnection(url)){for(Map.Entry<String,String> check:checks.entrySet()){long n=count(c,check.getValue());report.put(check.getKey(),new JSONObject().put("sql",check.getValue()).put("violations",n).put("status",n==0?"PASS":"FAIL"));}}
    save("post-workload-integrity.json",report);
  }
  static void queries(String url, String prefix) throws Exception {
    CHBenCHmark b=new CHBenCHmark(config("chbenchmark",url)); List<TransactionType> ts=new ArrayList<>();
    for(int i=1;i<=22;i++) ts.add(b.initTransactionType("Q"+i,i,0,0));
    b.getWorkloadConfiguration().setTransTypes(new TransactionTypes(ts)); Map<TransactionType,Procedure> procs=b.getProcedures();
    JSONArray summary=new JSONArray();
    try(Connection c=DriverManager.getConnection(url)) { c.setAutoCommit(false);
      for(int i=1;i<=22;i++) {
        JSONObject q=new JSONObject().put("query","Q"+i); Procedure p=procs.get(ts.get(i-1));
        try(Statement s=c.createStatement()) {
          if(i==15) s.execute(p.getStatements().get("createview_stmt").getSQL());
          String sql=p.getStatements().get("query_stmt").getSQL();
          Files.writeString(out.resolve(prefix+"-Q"+i+".sql"),sql);
          JSONArray result=rows(c,sql); save(prefix+"-Q"+i+".json",result);
          if(i==15) s.execute(p.getStatements().get("dropview_stmt").getSQL());
          c.commit(); q.put("status","PASS").put("rows",result.length());
        } catch(Exception failure) { c.rollback(); q.put("status","FAIL").put("error",failure.toString()); }
        summary.put(q); save(prefix+"-queries.json",summary); System.out.println(q);
      }
    }
  }
  static Map<String,Object> values(Object... pairs) {Map<String,Object> m=new HashMap<>(); for(int i=0;i<pairs.length;i+=2)m.put((String)pairs[i],pairs[i+1]); return m;}
  static void insert(Connection c,String table,Map<String,Object> overrides) throws Exception {
    try(Statement s=c.createStatement();ResultSet r=s.executeQuery("SELECT * FROM "+table+" LIMIT 0")) {
      ResultSetMetaData m=r.getMetaData(); int n=m.getColumnCount(); String marks=String.join(",",Collections.nCopies(n,"?"));
      try(PreparedStatement p=c.prepareStatement("INSERT INTO "+table+" VALUES("+marks+")")) {
        for(int i=1;i<=n;i++) {String col=m.getColumnName(i).toLowerCase(Locale.ROOT); Object v;
          if(overrides.containsKey(col))v=overrides.get(col);
          else if(col.endsWith("_d")||col.endsWith("_date")||col.equals("c_since"))v=Timestamp.valueOf("2008-01-03 00:00:00");
          else {int t=m.getColumnType(i); v=(t==Types.CHAR||t==Types.VARCHAR||t==Types.LONGVARCHAR)?"a":1;}
          if(v instanceof Timestamp)p.setTimestamp(i,(Timestamp)v); else if(v instanceof BigDecimal)p.setBigDecimal(i,(BigDecimal)v); else p.setObject(i,v);
        } p.executeUpdate();
      }
    }
  }
  static void fixture(String url, boolean mixedCase) throws Exception {
    schema(url);
    try(Connection c=DriverManager.getConnection(url)) { c.setAutoCommit(false);
      insert(c,"region",values("r_regionkey",1,"r_name","Europe"));
      insert(c,"nation",values("n_nationkey",65,"n_name","Germany","n_regionkey",1));
      insert(c,"nation",values("n_nationkey",66,"n_name","Cambodia","n_regionkey",1));
      insert(c,"warehouse",values("w_id",1,"w_tax",new BigDecimal("0.10")));
      insert(c,"district",values("d_w_id",1,"d_id",1,"d_tax",new BigDecimal("0.10"),"d_next_o_id",16));
      for(int i=1;i<=24;i++) {
        String data=i%4==0?"PRb":i%4==1?"cobb":i%4==2?"coa":"zzc";
        if(mixedCase&&i%3==0)data=data.toUpperCase(Locale.ROOT);
        insert(c,"item",values("i_id",i,"i_name","item"+i,"i_data",data,"i_price",new BigDecimal("12.25")));
        insert(c,"stock",values("s_w_id",1,"s_i_id",i,"s_quantity",i%5+1,"s_order_cnt",i,"s_ytd",0,"s_remote_cnt",0));
        insert(c,"supplier",values("su_suppkey",i,"su_nationkey",i%2==0?65:66,"su_name","supplier"+i,"su_comment",i%11==0?"bad":"good"));
      }
      for(int i=1;i<=6;i++)insert(c,"customer",values("c_w_id",1,"c_d_id",1,"c_id",i,"c_credit","GC","c_state",i%2==0?"AA":"BA","c_phone","1234567890123456","c_balance",i*100,"c_discount",new BigDecimal("0.10"),"c_last","Last"+i,"c_first","First"+i));
      for(int o=1;o<=15;o++) {
        insert(c,"oorder",values("o_w_id",1,"o_d_id",1,"o_id",o,"o_c_id",(o-1)%5+1,"o_ol_cnt",3,"o_carrier_id",o>=14?null:o%10+1,"o_entry_d",Timestamp.valueOf(o%2==0?"2008-01-03 00:00:00":"2011-06-01 00:00:00")));
        if(o>=14)insert(c,"new_order",values("no_w_id",1,"no_d_id",1,"no_o_id",o));
        for(int j=1;j<=3;j++)insert(c,"order_line",values("ol_w_id",1,"ol_d_id",1,"ol_o_id",o,"ol_number",j,"ol_i_id",(o+j)%24+1,"ol_supply_w_id",1,"ol_quantity",j+o%3,"ol_amount",new BigDecimal(o%3==0?"150.25":"10.10"),"ol_delivery_d",o==15?null:Timestamp.valueOf(o%2==0?"2008-01-04 00:00:00":"2011-06-02 00:00:00")));
      }
      insert(c,"history",values("h_c_w_id",1,"h_c_d_id",1,"h_c_id",1,"h_w_id",1,"h_d_id",1));
      c.commit();
    }
    save(mixedCase?"fixture-case.json":"fixture.json",new JSONObject().put("status","PASS").put("dataset",mixedCase?"mixed ASCII case":"lowercase predicates and historical dates").put("rows",tableCounts(url)));
  }
  static JSONObject tableCounts(String url)throws Exception {JSONObject j=new JSONObject();try(Connection c=DriverManager.getConnection(url)){for(String t:TABLES)j.put(t,count(c,"SELECT count(*) FROM "+t));}return j;}
  static JSONObject snapshot(Connection c, boolean tpccOnly) throws Exception {
    JSONObject j=new JSONObject();for(String t:tpccOnly?Arrays.copyOf(TABLES,9):TABLES)j.put(t,count(c,"SELECT count(*) FROM "+t));
    String[][] sums={{"nextOrder","district","d_next_o_id"},{"warehouseYtd","warehouse","w_ytd"},{"districtYtd","district","d_ytd"},{"customerBalance","customer","c_balance"},{"customerPayments","customer","c_payment_cnt"},{"customerDelivery","customer","c_delivery_cnt"},{"stockQuantity","stock","s_quantity"},{"stockYtd","stock","s_ytd"},{"stockOrders","stock","s_order_cnt"},{"historyAmount","history","h_amount"}};
    for(String[] s:sums)j.put(s[0],number(c,"SELECT sum("+s[2]+") FROM "+s[1]).toPlainString());
    j.put("deliveredLines",count(c,"SELECT count(*) FROM order_line WHERE ol_delivery_d IS NOT NULL"));
    return j;
  }
  static BigDecimal delta(JSONObject before,JSONObject after,String name){return new BigDecimal(after.get(name).toString()).subtract(new BigDecimal(before.get(name).toString()));}
  static String digest(Connection c) throws Exception {
    return digest(c, false);
  }
  static String digest(Connection c, boolean tpccOnly) throws Exception {
    MessageDigest d=MessageDigest.getInstance("SHA-256");
    for(String t:tpccOnly?Arrays.copyOf(TABLES,9):TABLES)try(Statement s=c.createStatement();ResultSet r=s.executeQuery("SELECT * FROM "+t+" ORDER BY "+(t.equals("history")?"h_c_w_id,h_c_d_id,h_c_id,h_date,h_amount,h_data":KEYS[Arrays.asList(TABLES).indexOf(t)]))) {
      int n=r.getMetaData().getColumnCount();while(r.next())for(int i=1;i<=n;i++){String v=r.getString(i);byte[] bytes=(v==null?"<NULL>":v).getBytes(java.nio.charset.StandardCharsets.UTF_8);d.update(java.nio.ByteBuffer.allocate(4).putInt(bytes.length).array());d.update(bytes);}
    } return HexFormat.of().formatHex(d.digest());
  }
  static void transactions(String url, boolean tpccOnly) throws Exception {
    JSONArray results=new JSONArray();
    for(String name:new String[]{"NewOrder","Payment","OrderStatus","Delivery","StockLevel"}) {
      JSONObject result=new JSONObject().put("transaction",name);
      try(Connection c=BenchmarkModule.openEmbeddedConnection(url)) {
        c.setAutoCommit(false); JSONObject before=snapshot(c,tpccOnly);
        String beforeHash=digest(c,tpccOnly);
        Procedure p=(Procedure)Class.forName("com.oltpbenchmark.benchmarks.tpcc.procedures."+name).getDeclaredConstructor().newInstance();
        p.initialize(engine);p.loadSQLDialect(new StatementDialects(config("tpcc",url)));
        java.lang.reflect.Method method=p.getClass().getMethod("run",Connection.class,Random.class,int.class,int.class,int.class,int.class,TPCCWorker.class);
        // A single district lets us verify the exact order and its line count independently.
        int lastDistrict = name.equals("NewOrder") ? 1 : 10;
        // The entire before/after digest must match after an explicitly rolled-back execution.
        method.invoke(p,c,new Random(42),1,1,1,lastDistrict,null);c.rollback();
        require(beforeHash.equals(digest(c,tpccOnly)),name+" rollback changed data"); c.commit();
        JSONArray pending=name.equals("Delivery")?rows(c,"SELECT no_d_id,min(no_o_id) FROM new_order WHERE no_w_id=1 GROUP BY no_d_id ORDER BY no_d_id"):new JSONArray();
        BigDecimal deliveryAmount=BigDecimal.ZERO; long deliveryLines=0;
        if(name.equals("Delivery"))for(Object v:pending){JSONArray row=(JSONArray)v;int district=new BigDecimal(row.getJSONObject(0).getString("n")).intValueExact(), oid=new BigDecimal(row.getJSONObject(1).getString("n")).intValueExact();deliveryAmount=deliveryAmount.add(number(c,"SELECT sum(ol_amount) FROM order_line WHERE ol_w_id=1 AND ol_d_id="+district+" AND ol_o_id="+oid));deliveryLines+=count(c,"SELECT count(*) FROM order_line WHERE ol_w_id=1 AND ol_d_id="+district+" AND ol_o_id="+oid+" AND ol_delivery_d IS NULL");}
        method.invoke(p,c,new Random(42),1,1,1,lastDistrict,null);c.commit(); JSONObject after=snapshot(c,tpccOnly);
        if(name.equals("NewOrder")) {
          require(delta(before,after,"oorder").intValueExact()==1,"order count");
          require(delta(before,after,"new_order").intValueExact()==1,"new order count");
          require(delta(before,after,"nextOrder").intValueExact()==1,"district next order");
          long oid=count(c,"SELECT max(o_id) FROM oorder WHERE o_w_id=1 AND o_d_id=1"); long lineCount=count(c,"SELECT o_ol_cnt FROM oorder WHERE o_w_id=1 AND o_d_id=1 AND o_id="+oid);
          require(delta(before,after,"order_line").longValueExact()==lineCount,"line count");
          require(delta(before,after,"stockOrders").longValueExact()==lineCount,"stock order counts");
          require(count(c,"SELECT count(*) FROM order_line")==count(c,"SELECT sum(o_ol_cnt) FROM oorder"),"order line invariant");
        } else if(name.equals("Payment")) {
          require(delta(before,after,"history").intValueExact()==1,"history count");
          BigDecimal amount=delta(before,after,"historyAmount");
          require(amount.subtract(delta(before,after,"warehouseYtd")).abs().compareTo(new BigDecimal("0.000001"))<=0,"warehouse payment");
          require(amount.subtract(delta(before,after,"districtYtd")).abs().compareTo(new BigDecimal("0.000001"))<=0,"district payment");
          require(amount.add(delta(before,after,"customerBalance")).abs().compareTo(new BigDecimal("0.000001"))<=0,"customer payment");
          require(delta(before,after,"customerPayments").intValueExact()==1,"payment counter");
        } else if(name.equals("Delivery")) {
          require(delta(before,after,"new_order").intValueExact()==-pending.length(),"delivered orders");
          require(delta(before,after,"customerDelivery").intValueExact()==pending.length(),"delivery counter");
          require(delta(before,after,"deliveredLines").longValueExact()==deliveryLines,"delivery timestamps");
          require(delta(before,after,"customerBalance").subtract(deliveryAmount).abs().compareTo(new BigDecimal("0.000001"))<=0,"delivery balance");
        } else require(beforeHash.equals(digest(c,tpccOnly)),name+" read-only operation changed data");
        c.commit();
        try(Connection reopened=BenchmarkModule.openEmbeddedConnection(url)){require(snapshot(reopened,tpccOnly).toString().equals(after.toString()),"commit persistence");}
        result.put("status","PASS").put("rollbackDigestUnchanged",true).put("before",before).put("after",after).put("pendingDeliveryOrders",pending);
      }catch(Throwable failure){result.put("status","FAIL").put("error",failure.toString()).put("cause",String.valueOf(failure.getCause()));}
      results.put(result);save("transactions.json",results);System.out.println(name+" "+result.getString("status"));
    }
    // Force exactly the production invalid-item path; verify every table/column after rollback.
    try(Connection c=BenchmarkModule.openEmbeddedConnection(url)) { c.setAutoCommit(false);String before=digest(c,tpccOnly);
      com.oltpbenchmark.benchmarks.tpcc.procedures.NewOrder p=new com.oltpbenchmark.benchmarks.tpcc.procedures.NewOrder();
      ((Procedure)p).initialize(engine);p.loadSQLDialect(new StatementDialects(config("tpcc",url)));
      boolean aborted=false;try{p.run(c,new Random(0){@Override public double nextDouble(){return 0;}},1,1,1,10,null);}catch(Procedure.UserAbortException expected){aborted=true;}
      c.rollback();require(aborted&&before.equals(digest(c,tpccOnly)),"expected abort or complete rollback failed");c.commit();
      save("expected-abort.json",new JSONObject().put("status","PASS").put("allTableDigestUnchanged",true));
    }
  }
  public static class Probe extends Procedure {}
  static class ProbeWorker extends Worker<TPCCBenchmark> {
    final String mode; Connection owner; int attempts; JSONArray exceptions=new JSONArray();
    ProbeWorker(TPCCBenchmark b,String m){super(b,0);mode=m;}
    @Override protected TransactionStatus executeWork(Connection c,TransactionType tt)throws SQLException {
      attempts++;
      try(Statement s=c.createStatement()) {
        try{s.executeUpdate("UPDATE audit_probe SET value=value+1 WHERE id=1");}
        catch(SQLException conflict){exceptions.put(new JSONObject().put("state",String.valueOf(conflict.getSQLState())).put("code",conflict.getErrorCode()).put("message",conflict.getMessage()));if(owner!=null)owner.rollback();throw conflict;}
      }
      if(mode.equals("error"))throw new SQLException("Deliberately injected statement failure","42000",123);
      if(mode.equals("abort"))throw new Procedure.UserAbortException("Deliberately injected abort");
      if(mode.equals("retry-exhausted"))throw new SQLException("Injected serialization failure","40001",0);
      return TransactionStatus.SUCCESS;
    }
    JSONObject counters(){return new JSONObject().put("attempts",attempts).put("success",getTransactionSuccessHistogram().getSampleCount()).put("errors",getTransactionErrorHistogram().getSampleCount()).put("aborts",getTransactionAbortHistogram().getSampleCount()).put("retries",getTransactionRetryHistogram().getSampleCount()).put("exceptions",exceptions);}
  }
  static void workers(String url)throws Exception {
    JSONArray result=new JSONArray();
    try(Connection setup=DriverManager.getConnection(url);Statement s=setup.createStatement()){s.execute("CREATE TABLE audit_probe(id INTEGER PRIMARY KEY,value INTEGER)");s.execute("INSERT INTO audit_probe VALUES(1,0)");}
    for(String mode:new String[]{"success","error","abort","conflict","retry-exhausted"}) {
      try(Connection reset=DriverManager.getConnection(url);Statement s=reset.createStatement()){s.executeUpdate("UPDATE audit_probe SET value=0");}
      WorkloadConfiguration cfg=config("tpcc",url);cfg.initializeState(new BenchmarkState(1));
      TransactionType tt=new TransactionType(Probe.class,1,false,0,0);cfg.setTransTypes(new TransactionTypes(new ArrayList<>(List.of(tt))));
      ProbeWorker worker=new ProbeWorker(new TPCCBenchmark(cfg),mode);
      Connection owner=null;
      try {
        if(mode.equals("conflict")){owner=DriverManager.getConnection(url);owner.setAutoCommit(false);owner.createStatement().executeUpdate("UPDATE audit_probe SET value=10 WHERE id=1");worker.owner=owner;}
        worker.doWork(engine,tt); JSONObject j=worker.counters().put("mode",mode);
        worker.tearDown();try(Connection inspect=DriverManager.getConnection(url)){j.put("storedValue",count(inspect,"SELECT value FROM audit_probe"));}
        long success=j.getLong("success"), value=j.getLong("storedValue");
        j.put("terminalStatus",worker.getLastTransactionStatus().name());
        boolean pass=mode.equals("success")?success==1&&value==1:mode.equals("error")?success==0&&value==0&&j.getLong("errors")==1:mode.equals("abort")?success==0&&value==0&&j.getLong("aborts")==1:mode.equals("retry-exhausted")?success==0&&value==0&&j.getLong("errors")==1&&j.getLong("retries")==3:engine==DatabaseType.DUCKDB?success==1&&value==1&&j.getLong("retries")==1:success==0&&value==0&&j.getLong("errors")==1;
        j.put("status",pass?"PASS":"FAIL");result.put(j);save("worker-accounting.json",result);
      }finally{worker.tearDown();if(owner!=null)owner.close();}
    }
  }
  static void q15Contention(String url)throws Exception {
    com.oltpbenchmark.benchmarks.chbenchmark.queries.Q15 query=new com.oltpbenchmark.benchmarks.chbenchmark.queries.Q15();
    ((Procedure)query).initialize(engine);query.loadSQLDialect(new StatementDialects(config("chbenchmark",url)));
    JSONObject result=new JSONObject();
    try(Connection first=DriverManager.getConnection(url);Connection second=DriverManager.getConnection(url);Statement stmt=first.createStatement()) {
      first.setAutoCommit(false);second.setAutoCommit(false);stmt.execute(query.createview_stmt.getSQL());
      long expected=count(first,"SELECT count(*) FROM revenue0");
      try{query.run(second);result.put("contender","SUCCEEDED");}catch(SQLException conflict){result.put("contender","FAIL").put("code",conflict.getErrorCode()).put("state",String.valueOf(conflict.getSQLState())).put("message",conflict.getMessage()).put("suppressed",conflict.getSuppressed().length);second.rollback();}
      result.put("ownerViewIntact",count(first,"SELECT count(*) FROM revenue0")==expected);
      stmt.execute(query.dropview_stmt.getSQL());first.commit();
    } save("q15-contention.json",result);
  }
  static void boundary(String url)throws Exception {
    fixture(url,false);
    try(Connection c=DriverManager.getConnection(url)) {
      try(PreparedStatement p=c.prepareStatement("UPDATE order_line SET ol_delivery_d=? WHERE ol_o_id=1 AND ol_number=1")){p.setTimestamp(1,Timestamp.valueOf("2007-01-02 00:00:00"));p.executeUpdate();}
      try(PreparedStatement p=c.prepareStatement("UPDATE oorder SET o_entry_d=? WHERE o_id=14")){p.setTimestamp(1,Timestamp.valueOf("2007-01-02 00:00:00"));p.executeUpdate();}
      try(PreparedStatement p=c.prepareStatement("UPDATE order_line SET ol_delivery_d=? WHERE ol_o_id=3 AND ol_number=2")){p.setTimestamp(1,Timestamp.valueOf("2010-05-23 12:00:00"));p.executeUpdate();}
    }
  }
  static void labels(String url)throws Exception {
    try(Connection c=DriverManager.getConnection(url)) {
      JSONObject result=new JSONObject().put("EuropeExact",count(c,"SELECT count(*) FROM region WHERE r_name='Europe'"))
          .put("EuropeAfterRtrim",count(c,"SELECT count(*) FROM region WHERE rtrim(r_name)='Europe'"))
          .put("GermanyExact",count(c,"SELECT count(*) FROM nation WHERE n_name='Germany'"))
          .put("GermanyAfterRtrim",count(c,"SELECT count(*) FROM nation WHERE rtrim(n_name)='Germany'"))
          .put("regions",rows(c,"SELECT r_regionkey,'['||r_name||']',length(r_name) FROM region ORDER BY r_regionkey"));
      save("labels.json",result);
    }
  }
  public static void main(String[] args)throws Exception {
    if(args.length<4)throw new IllegalArgumentException("mode engine jdbc-url output-directory [query-prefix]");
    String mode=args[0],url=args[2];engine=DatabaseType.get(args[1]);out=Path.of(args[3]);Files.createDirectories(out);
    Class.forName(engine==DatabaseType.POSTGRES?"org.postgresql.Driver":engine==DatabaseType.DUCKDB?"org.duckdb.DuckDBDriver":"org.sqlite.JDBC");
    if(mode.equals("post")){post(url);return;}
    switch(mode){case "validate"->validate(url);case "invariants"->invariants(url);case "labels"->labels(url);case "fingerprint"->{try(Connection c=DriverManager.getConnection(url)){save(args.length>4?args[4]:"tpc-fingerprint.json",new JSONObject().put("sha256",digest(c,true)));}}case "queries"->queries(url,args.length>4?args[4]:"native");case "fixture"->fixture(url,false);case "fixture-case"->fixture(url,true);case "fixture-boundary"->boundary(url);case "fixture-lower"->{fixture(url,false);try(Connection c=DriverManager.getConnection(url);Statement s=c.createStatement()){s.executeUpdate("UPDATE item SET i_data=lower(i_data)");}}case "fixture-zero"->{fixture(url,false);try(Connection c=DriverManager.getConnection(url);Statement s=c.createStatement()){s.executeUpdate("UPDATE order_line SET ol_amount=0");}}case "export"->{JSONObject tables=new JSONObject();try(Connection c=DriverManager.getConnection(url)){for(int i=0;i<TABLES.length;i++)tables.put(TABLES[i],rows(c,"SELECT * FROM "+TABLES[i]+" ORDER BY "+(KEYS[i].isEmpty()?"h_c_w_id,h_c_d_id,h_c_id":KEYS[i])));}save("fixture-input.json",tables);}case "transactions"->transactions(url,args.length>4&&args[4].equals("tpcc"));case "workers"->workers(url);case "q15"->q15Contention(url);default->throw new IllegalArgumentException(mode);}
  }
}
