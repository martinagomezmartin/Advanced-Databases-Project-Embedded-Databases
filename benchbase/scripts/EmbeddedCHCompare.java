import java.math.BigDecimal;
import java.nio.file.*;
import java.sql.Timestamp;
import java.util.*;
import org.json.*;

/** Compares saved value multisets and separately checks every explicit ORDER BY. */
public final class EmbeddedCHCompare {
  static final int[][] ORDER = {{1},{3,2,4},{-4,5},{1},{-2},{},{1,2,3},{1},{1,-2},{-3},
      {-2},{1},{-2,-1},{},{1},{-4},{},{-6,4},{},{1},{-2,1},{1}};
  static String kind(Object cell) {
    if(cell==JSONObject.NULL)return "null";
    JSONObject j=(JSONObject)cell;
    if(j.has("n"))return "n";
    if(j.has("t"))return "t";
    String s=j.optString("s");
    if(s.matches("\\d{4}-\\d{2}-\\d{2}[ T]\\d{2}:\\d{2}:\\d{2}.*"))return "t";
    // SQLite strftime returns text whereas DuckDB EXTRACT returns an integer.
    if(s.matches("\\d{4}"))return "year";
    return j.has("special")?"special":"s";
  }
  static String value(Object cell) {
    String k=kind(cell); if(k.equals("null"))return "";
    JSONObject j=(JSONObject)cell;
    if(k.equals("t")){String s=j.has("t")?j.getString("t"):j.getString("s");return Timestamp.valueOf(s.replace('T',' ')+ (s.length()==16?":00":"")).toLocalDateTime().toString();}
    return k.equals("n")?j.getString("n"):k.equals("special")?j.getString("special"):j.getString("s");
  }
  static int compare(Object a,Object b) {
    String ka=kind(a),kb=kind(b);
    if((ka.equals("n")||ka.equals("year"))&&(kb.equals("n")||kb.equals("year")))return new BigDecimal(value(a)).compareTo(new BigDecimal(value(b)));
    int k=ka.compareTo(kb);return k!=0?k:value(a).compareTo(value(b));
  }
  static boolean equivalent(Object a,Object b) {
    String ka=kind(a),kb=kind(b);
    if((ka.equals("n")||ka.equals("year"))&&(kb.equals("n")||kb.equals("year"))) {
      BigDecimal x=new BigDecimal(value(a)),y=new BigDecimal(value(b));
      BigDecimal tolerance=new BigDecimal("0.000001").add(x.abs().max(y.abs()).multiply(new BigDecimal("0.000000000001")));
      return x.subtract(y).abs().compareTo(tolerance)<=0;
    }
    return ka.equals(kb)&&value(a).equals(value(b));
  }
  static List<JSONArray> sorted(JSONArray a){List<JSONArray> r=new ArrayList<>();for(Object o:a)r.add((JSONArray)o);r.sort((x,y)->{for(int i=0;i<Math.min(x.length(),y.length());i++){int c=compare(x.get(i),y.get(i));if(c!=0)return c;}return Integer.compare(x.length(),y.length());});return r;}
  static boolean ordered(JSONArray rows,int[] keys){for(int i=1;i<rows.length();i++){JSONArray a=rows.getJSONArray(i-1),b=rows.getJSONArray(i);for(int key:keys){int c=compare(a.get(Math.abs(key)-1),b.get(Math.abs(key)-1))*(key<0?-1:1);if(c>0)return false;if(c<0)break;}}return true;}
  public static void main(String[] args)throws Exception {
    Path left=Path.of(args[0]),right=Path.of(args[1]),output=Path.of(args[3]);String prefix=args[2];
    if(prefix.equals("input")) {
      JSONObject a=new JSONObject(Files.readString(left.resolve("fixture-input.json"))),b=new JSONObject(Files.readString(right.resolve("fixture-input.json")));JSONArray checked=new JSONArray();
      for(String table:a.keySet()){List<JSONArray>x=sorted(a.getJSONArray(table)),y=sorted(b.getJSONArray(table));boolean same=x.size()==y.size();for(int i=0;i<Math.min(x.size(),y.size());i++){same&=x.get(i).length()==y.get(i).length();for(int k=0;k<Math.min(x.get(i).length(),y.get(i).length());k++)same&=equivalent(x.get(i).get(k),y.get(i).get(k));}checked.put(new JSONObject().put("table",table).put("rows",x.size()).put("status",same?"PASS":"FAIL"));}Files.writeString(output,checked.toString(2));System.out.println(checked);return;
    }
    JSONArray report=new JSONArray();
    for(int q=1;q<=22;q++) {
      JSONObject j=new JSONObject().put("query","Q"+q);
      try {
        JSONArray a=new JSONArray(Files.readString(left.resolve(prefix+"-Q"+q+".json"))), b=new JSONArray(Files.readString(right.resolve(prefix+"-Q"+q+".json")));
        j.put("sqliteRows",a.length()).put("duckdbRows",b.length());
        boolean sqliteOrder=ordered(a,ORDER[q-1]),duckOrder=ordered(b,ORDER[q-1]);j.put("sqliteOrdered",sqliteOrder).put("duckdbOrdered",duckOrder);
        List<JSONArray> x=sorted(a),y=sorted(b);boolean same=x.size()==y.size();JSONArray differences=new JSONArray();
        for(int i=0;i<Math.min(x.size(),y.size());i++){if(x.get(i).length()!=y.get(i).length())same=false;for(int k=0;k<Math.min(x.get(i).length(),y.get(i).length());k++)if(!equivalent(x.get(i).get(k),y.get(i).get(k))) {
          same=false;if(differences.length()<5)differences.put(new JSONObject().put("sortedRow",i).put("column",k).put("sqlite",x.get(i).get(k)).put("duckdb",y.get(i).get(k)));
        }}
        j.put("equivalent",same).put("differences",differences).put("status",same&&sqliteOrder&&duckOrder?"PASS":"FAIL");
      }catch(Exception e){j.put("status","FAIL").put("error",e.toString());}
      report.put(j);System.out.println(j);
    }
    Files.writeString(output,report.toString(2));
  }
}
