package cn.xiaowo.app;
import static org.junit.Assert.*;
import org.junit.Test;
import org.json.JSONObject;
public class CredentialPolicyTest {
 static JSONObject record() throws Exception {
  JSONObject p=new JSONObject().put("id","SYNTHETIC_A").put("auth_mode","cas").put("authenticated",true).put("profile",new JSONObject().put("id","SYNTHETIC_A"));
  return new JSONObject().put("schema_version",2).put("session_version",2).put("revision","revision-00000001").put("api_base","https://service.example/api/v1").put("owner",CredentialPolicy.owner("https://service.example/api/v1","SYNTHETIC_A")).put("access_token","a".repeat(43)).put("refresh_token","r".repeat(43)).put("expires_at",2000000100).put("refresh_expires_at",2000000300).put("refresh_idle_expires_at",2000000200).put("offline_expires_at",2000000200).put("session",new JSONObject().put("session_version",2).put("principal",p));
 }
 @Test public void boundAccountCanReadAfterAccessExpiresButNotAfterOfflineDeadline() throws Exception {JSONObject r=record();CredentialPolicy.validate(r.toString());assertEquals(r.getString("owner"),CredentialPolicy.cacheOwner(r,2000000150));assertNull(CredentialPolicy.cacheOwner(r,2000000301));}
 @Test public void mismatchedAccountAndOriginAreRejected() throws Exception {JSONObject wrongOrigin=record();wrongOrigin.put("api_base","https://another.example/api/v1");assertThrows(Exception.class,()->CredentialPolicy.validate(wrongOrigin.toString()));JSONObject r=record();r.getJSONObject("session").getJSONObject("principal").getJSONObject("profile").put("id","SYNTHETIC_B");final JSONObject changed=r;assertThrows(Exception.class,()->CredentialPolicy.validate(changed.toString()));}
 @Test public void malformedCredentialsAndUnexpectedSecretsAreRejected() throws Exception {JSONObject r=record();r.put("refresh_token","bad");assertThrows(Exception.class,()->CredentialPolicy.validate(r.toString()));JSONObject other=record();other.getJSONObject("session").put("cookies","secret");assertThrows(Exception.class,()->CredentialPolicy.validate(other.toString()));}
 @Test public void nestedOrTopLevelSecretsCannotEnterCredentialDescriptor() throws Exception {JSONObject top=record();top.put("cookies","secret");assertThrows(Exception.class,()->CredentialPolicy.validate(top.toString()));JSONObject nested=record();nested.getJSONObject("session").put("capabilities",new JSONObject().put("cookie","secret"));assertThrows(Exception.class,()->CredentialPolicy.validate(nested.toString()));}
 @Test public void officialDomainUsesTheExistingIpAccountNamespaceOnlyForTheExactEndpoint() throws Exception {
  String expected="46b63d7ea5d4b54b09d60a86d384dd02c6dba4de4a946fa1012acd2eab065a0f";
  assertEquals(expected,CredentialPolicy.owner("https://150.158.32.37/api/v1","SYNTHETIC_A"));
  assertEquals(expected,CredentialPolicy.owner("https://xn--fiqy8y78zk5k.com/api/v1","SYNTHETIC_A"));
  for(String base:new String[]{"https://other.example/api/v1","https://xn--fiqy8y78zk5k.com.evil.invalid/api/v1","https://xn--fiqy8y78zk5k.com:8443/api/v1","https://xn--fiqy8y78zk5k.com/api/v1/"})assertNotEquals(expected,CredentialPolicy.owner(base,"SYNTHETIC_A"));
  assertNotEquals(expected,CredentialPolicy.owner("https://xn--fiqy8y78zk5k.com/api/v1","SYNTHETIC_B"));
  JSONObject migrated=record().put("api_base","https://xn--fiqy8y78zk5k.com/api/v1").put("owner",expected);
  CredentialPolicy.validate(migrated.toString());
 }
}
