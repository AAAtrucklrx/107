package cn.xiaowo.app;
import java.net.URI;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.Iterator;
import java.util.Set;
import org.json.JSONObject;
/** Validates account binding in the native trust boundary, not only in JavaScript. */
final class CredentialPolicy {
 static String owner(String api,String student) throws Exception {
  // The verified deployment changed its endpoint, not its accounts. Keep the
  // existing encrypted-cache binding; do not generalize this to host suffixes.
  String namespace="https://xn--fiqy8y78zk5k.com/api/v1".equals(api)?"https://150.158.32.37/api/v1":api;
  byte[] digest=MessageDigest.getInstance("SHA-256").digest((namespace+":cas:"+student).getBytes(StandardCharsets.UTF_8));StringBuilder out=new StringBuilder();for(byte b:digest)out.append(String.format("%02x",b));return out.toString();
 }
 static JSONObject validate(String text) throws Exception {
  if(text==null || text.length()>32768)throw new IllegalArgumentException("INVALID_CREDENTIALS");
  JSONObject r=new JSONObject(text);int version=r.getInt("schema_version");
  token(r.getString("access_token"));if(!r.getString("revision").matches("[A-Za-z0-9_-]{16,128}"))throw new IllegalArgumentException("INVALID_REVISION");
  if(r.has("pending_request")){JSONObject p=r.getJSONObject("pending_request");checkFields(p,Set.of("kind","request_id"));if(!p.getString("request_id").matches("[A-Za-z0-9_-]{16,128}")||!Set.of("refresh","upgrade").contains(p.getString("kind")))throw new IllegalArgumentException("INVALID_PENDING");}
  if(version==1){checkFields(r,Set.of("schema_version","access_token","revision","pending_request"));if(!r.has("pending_request")||!r.getJSONObject("pending_request").getString("kind").equals("upgrade"))throw new IllegalArgumentException("INVALID_UPGRADE");return r;}
  if(version!=2||r.getInt("session_version")!=2)throw new IllegalArgumentException("INVALID_VERSION");
  checkFields(r,Set.of("schema_version","session_version","access_token","refresh_token","expires_at","expires_in","refresh_expires_at","refresh_idle_expires_at","offline_expires_at","session","revision","api_base","owner","pending_request"));
  token(r.getString("refresh_token"));String base=r.getString("api_base");URI uri=new URI(base);
  boolean loopback="http".equals(uri.getScheme())&&"127.0.0.1".equals(uri.getHost());
  if(!("https".equals(uri.getScheme())||loopback)||uri.getHost()==null||uri.getUserInfo()!=null||uri.getQuery()!=null||uri.getFragment()!=null||!"/api/v1".equals(uri.getPath()))throw new IllegalArgumentException("INVALID_ORIGIN");
  JSONObject session=r.getJSONObject("session"),principal=session.getJSONObject("principal");String id=principal.getString("id");
  if(session.getInt("session_version")!=2||!principal.getBoolean("authenticated")||!"cas".equals(principal.getString("auth_mode"))||!id.matches("[A-Z0-9_-]{4,32}")||!id.equals(principal.getJSONObject("profile").getString("id"))||!owner(base,id).equals(r.getString("owner")))throw new IllegalArgumentException("INVALID_ACCOUNT");
  if(session.has("jw_identity")&&!id.equals(session.getJSONObject("jw_identity").optString("student_id",id)))throw new IllegalArgumentException("INVALID_ACCOUNT");
  checkFields(session,Set.of("session_version","principal","capabilities","csrf_token","jw_session","jw_identity","connections"));
  if(session.has("capabilities"))checkFields(session.getJSONObject("capabilities"),Set.of("public_chat","server_history","personal_academic","knowledge_review","production_publish"));
  if(session.has("connections")){JSONObject connections=session.getJSONObject("connections");checkFields(connections,Set.of("jw","young"));for(String name:new String[]{"jw","young"})if(connections.has(name)){JSONObject connection=connections.getJSONObject(name);checkFields(connection,Set.of("status","checked_at"));if(!Set.of("connected","reconnect_required","unknown").contains(connection.getString("status")))throw new IllegalArgumentException("INVALID_CONNECTION");}}
  if(!session.optString("csrf_token","").isEmpty())throw new IllegalArgumentException("INVALID_FIELD");
  checkFields(principal,Set.of("id","auth_mode","authenticated","profile","is_admin","review_namespace"));
  checkFields(principal.getJSONObject("profile"),Set.of("id","name","major","grade","profile_source","logged_in"));
  if(session.has("jw_identity"))checkFields(session.getJSONObject("jw_identity"),Set.of("student_id","name","college","major","grade"));
  for(String k: new String[]{"expires_at","refresh_expires_at","refresh_idle_expires_at","offline_expires_at"})if(!Double.isFinite(r.getDouble(k))||r.getDouble(k)<=0)throw new IllegalArgumentException("INVALID_EXPIRY");
  if(r.getDouble("offline_expires_at")>r.getDouble("refresh_expires_at"))throw new IllegalArgumentException("INVALID_EXPIRY");
  return r;
 }
 static String cacheOwner(JSONObject record,double now) throws Exception {return record!=null&&record.optInt("schema_version")==2&&record.getDouble("offline_expires_at")>now?record.getString("owner"):null;}
 private static void token(String value){if(!value.matches("[A-Za-z0-9_-]{43}"))throw new IllegalArgumentException("INVALID_TOKEN");}
 private static void checkFields(JSONObject object,Set<String> names){Iterator<String> it=object.keys();while(it.hasNext())if(!names.contains(it.next()))throw new IllegalArgumentException("INVALID_FIELD");}
}
