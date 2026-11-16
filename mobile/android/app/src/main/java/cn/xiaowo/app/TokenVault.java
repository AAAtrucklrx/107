package cn.xiaowo.app;
import android.content.Context;
import android.content.SharedPreferences;
import android.security.keystore.KeyGenParameterSpec;
import android.security.keystore.KeyProperties;
import android.util.Base64;
import java.io.IOException;
import java.nio.charset.StandardCharsets;
import java.security.KeyStore;
import javax.crypto.AEADBadTagException;
import javax.crypto.Cipher;
import javax.crypto.KeyGenerator;
import javax.crypto.SecretKey;
import javax.crypto.spec.GCMParameterSpec;
import org.json.JSONObject;
import org.json.JSONException;

/** Atomic Keystore record: credentials plus the verified, API-bound offline account. */
final class TokenVault {
 private static final String ALIAS="xiaowo.mobile.token.v1",CIPHERTEXT="ciphertext";
 private static final byte[] AAD="cn.xiaowo.app:bearer:v1".getBytes(StandardCharsets.UTF_8);
 private final SharedPreferences prefs;private final Context context;
 TokenVault(Context context){this.context=context.getApplicationContext();prefs=this.context.getSharedPreferences("xiaowo_secure_token",Context.MODE_PRIVATE);}
 void set(String value)throws Exception {if(value==null||!value.matches("[A-Za-z0-9_-]{43}"))throw new IllegalArgumentException("INVALID_TOKEN");synchronized(PersonalDataVault.LOCK){if(!value.equals(get()))PersonalDataVault.clearLocked(context);write(value);}}
 void setRecord(String value,String expectedRevision)throws Exception {
  JSONObject next=CredentialPolicy.validate(value);
  synchronized(PersonalDataVault.LOCK){
   String oldRaw=read();JSONObject previous=oldRaw!=null&&oldRaw.startsWith("{")?CredentialPolicy.validate(oldRaw):null;
   String revision=previous==null?null:previous.getString("revision");
   if(expectedRevision==null?revision!=null:!expectedRevision.equals(revision))throw new IllegalStateException("STALE_CREDENTIALS");
   String before=previous==null?null:previous.optString("owner",null),after=next.optString("owner",null);
   // Same verified account survives access/refresh rotation; logout and account change destroy its key.
   if(before==null||!before.equals(after))PersonalDataVault.clearLocked(context);
   write(value);
  }
 }
 String get()throws Exception {synchronized(PersonalDataVault.LOCK){String raw=read();return raw==null?null:raw.startsWith("{")?CredentialPolicy.validate(raw).getString("access_token"):raw;}}
 String getRecord()throws Exception {synchronized(PersonalDataVault.LOCK){String raw=read();return raw!=null&&raw.startsWith("{")?raw:null;}}
 String cacheBinding(String owner)throws Exception {synchronized(PersonalDataVault.LOCK){String raw=read();if(raw==null)return null;if(!raw.startsWith("{"))return raw;JSONObject record=CredentialPolicy.validate(raw);String allowed=CredentialPolicy.cacheOwner(record,System.currentTimeMillis()/1000.0);return owner.equals(allowed)?allowed:null;}}
 private void write(String value)throws Exception {
  KeyStore store=keyStore();SecretKey key=(SecretKey)store.getKey(ALIAS,null);
  if(key==null){KeyGenerator gen=KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES,"AndroidKeyStore");gen.init(new KeyGenParameterSpec.Builder(ALIAS,KeyProperties.PURPOSE_ENCRYPT|KeyProperties.PURPOSE_DECRYPT).setKeySize(256).setBlockModes(KeyProperties.BLOCK_MODE_GCM).setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE).setRandomizedEncryptionRequired(true).build());key=gen.generateKey();}
  Cipher cipher=Cipher.getInstance("AES/GCM/NoPadding");cipher.init(Cipher.ENCRYPT_MODE,key);cipher.updateAAD(AAD);byte[] encrypted=cipher.doFinal(value.getBytes(StandardCharsets.UTF_8));
  String record="v1."+Base64.encodeToString(cipher.getIV(),Base64.NO_WRAP)+"."+Base64.encodeToString(encrypted,Base64.NO_WRAP);
  if(!prefs.edit().putString(CIPHERTEXT,record).commit())throw new IOException("TOKEN_WRITE_FAILED");
 }
 private String read()throws Exception {
  try{String stored=prefs.getString(CIPHERTEXT,null);if(stored==null)return null;String[] pieces=stored.split("\\.",-1);if(pieces.length!=3||!pieces[0].equals("v1"))throw new IllegalArgumentException("INVALID_RECORD");
   SecretKey key=(SecretKey)keyStore().getKey(ALIAS,null);if(key==null)throw new IllegalArgumentException("KEY_MISSING");byte[] iv=Base64.decode(pieces[1],Base64.NO_WRAP);if(iv.length!=12)throw new IllegalArgumentException("INVALID_IV");
   Cipher cipher=Cipher.getInstance("AES/GCM/NoPadding");cipher.init(Cipher.DECRYPT_MODE,key,new GCMParameterSpec(128,iv));cipher.updateAAD(AAD);String raw=new String(cipher.doFinal(Base64.decode(pieces[2],Base64.NO_WRAP)),StandardCharsets.UTF_8);
   if(raw.startsWith("{"))CredentialPolicy.validate(raw);else if(!raw.matches("[A-Za-z0-9_-]{43}"))throw new IllegalArgumentException("INVALID_TOKEN");return raw;
  }catch(Exception error){if(!isCorruptRecord(error))throw error;remove();return null;}
 }
 static boolean isCorruptRecord(Exception error){
  return error instanceof IllegalArgumentException || error instanceof ClassCastException
      || error instanceof JSONException || error instanceof AEADBadTagException;
 }
 void remove()throws Exception {synchronized(PersonalDataVault.LOCK){Exception error=null;try{PersonalDataVault.clearLocked(context);}catch(Exception e){error=e;}boolean cleared=prefs.edit().clear().commit();try{KeyStore store=keyStore();if(store.containsAlias(ALIAS))store.deleteEntry(ALIAS);}catch(Exception e){error=e;}if(!cleared)error=new IOException("TOKEN_CLEAR_FAILED");if(error!=null)throw error;}}
 private KeyStore keyStore()throws Exception {KeyStore store=KeyStore.getInstance("AndroidKeyStore");store.load(null);return store;}
}
