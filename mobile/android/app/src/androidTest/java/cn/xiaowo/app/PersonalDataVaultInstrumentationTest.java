package cn.xiaowo.app;

import static org.junit.Assert.*;
import android.content.Context;
import androidx.test.core.app.ApplicationProvider;
import androidx.test.ext.junit.runners.AndroidJUnit4;
import java.io.File;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.security.KeyStore;
import java.util.Collections;
import org.junit.After;
import org.junit.Before;
import org.junit.Test;
import org.junit.runner.RunWith;

/** Destructive synthetic fixtures: never run on a device with an active real login. */
@RunWith(AndroidJUnit4.class)
public class PersonalDataVaultInstrumentationTest {
    private Context context;
    private TokenVault tokens;
    private PersonalDataVault vault;
    private static final String OWNER=String.join("",Collections.nCopies(64,"a")),OTHER=String.join("",Collections.nCopies(64,"b"));
    private static final String TOKEN=String.join("",Collections.nCopies(43,"A")),SECOND_TOKEN=String.join("",Collections.nCopies(43,"B"));
    private static final String SNAPSHOT="{\"schema_version\":1,\"resources\":{\"young\":{\"profile\":{\"total_hours\":17,\"modules\":[{\"key\":\"virtue\",\"name\":\"synthetic-person\",\"hours\":17,\"score\":2.5}]},\"labels\":[],\"pending_activities\":[]}}}";
    @Before public void before() throws Exception {
        context=ApplicationProvider.getApplicationContext();tokens=new TokenVault(context);tokens.remove();tokens.set(TOKEN);vault=new PersonalDataVault(context);
    }
    @After public void after() throws Exception { tokens.remove(); }
    @Test public void onlyCiphertextPersistsAcrossNewInstancesInNoBackupDirectory() throws Exception {
        PersonalDataVault.OpenResult opened=vault.open(OWNER);assertNull(opened.snapshot);
        vault.replace(OWNER,opened.lease,SNAPSHOT);
        assertEquals(SNAPSHOT,new PersonalDataVault(context).open(OWNER).snapshot);
        File file=new File(context.getNoBackupFilesDir(),"xiaowo_personal_data.v1");
        String raw=new String(Files.readAllBytes(file.toPath()),StandardCharsets.ISO_8859_1);
        assertFalse(raw.contains("synthetic-person"));assertFalse(raw.contains(OWNER));assertFalse(raw.contains(TOKEN));
    }
    @Test public void ownerChangeAndClearRejectLateWritesAcrossInstances() throws Exception {
        PersonalDataVault.OpenResult a=vault.open(OWNER);vault.replace(OWNER,a.lease,SNAPSHOT);
        PersonalDataVault second=new PersonalDataVault(context);
        PersonalDataVault.OpenResult b=second.open(OTHER);assertNull(b.snapshot);
        assertThrows(IllegalStateException.class,()->vault.replace(OWNER,a.lease,SNAPSHOT));
        second.clear();
        assertThrows(IllegalStateException.class,()->vault.replace(OTHER,b.lease,SNAPSHOT));
        assertNull(vault.open(OWNER).snapshot);
    }
    @Test public void tokenRemovalAndRotationInvalidatePersonalDataAndLateWrites() throws Exception {
        PersonalDataVault.OpenResult opened=vault.open(OWNER);vault.replace(OWNER,opened.lease,SNAPSHOT);
        tokens.set(SECOND_TOKEN);
        assertThrows(IllegalStateException.class,()->vault.replace(OWNER,opened.lease,SNAPSHOT));
        PersonalDataVault.OpenResult next=vault.open(OWNER);assertNull(next.snapshot);vault.replace(OWNER,next.lease,SNAPSHOT);
        tokens.remove();
        assertThrows(IllegalStateException.class,()->vault.replace(OWNER,next.lease,SNAPSHOT));
        assertFalse(new File(context.getNoBackupFilesDir(),"xiaowo_personal_data.v1").exists());
        assertThrows(IllegalStateException.class,()->vault.open(OWNER));
    }
    @Test public void corruptCiphertextAndMissingKeyInvalidateTheSnapshot() throws Exception {
        PersonalDataVault.OpenResult opened=vault.open(OWNER);vault.replace(OWNER,opened.lease,SNAPSHOT);
        File file=new File(context.getNoBackupFilesDir(),"xiaowo_personal_data.v1");
        byte[] record=Files.readAllBytes(file.toPath());record[record.length-1]^=1;Files.write(file.toPath(),record);
        assertNull(vault.open(OWNER).snapshot);assertFalse(file.exists());
        opened=vault.open(OWNER);vault.replace(OWNER,opened.lease,SNAPSHOT);
        KeyStore store=KeyStore.getInstance("AndroidKeyStore");store.load(null);store.deleteEntry("xiaowo.mobile.personal-data.v1");
        assertNull(vault.open(OWNER).snapshot);assertFalse(file.exists());
    }
    @Test public void invalidPayloadCannotReplacePreviousSuccessfulSnapshot() throws Exception {
        PersonalDataVault.OpenResult opened=vault.open(OWNER);vault.replace(OWNER,opened.lease,SNAPSHOT);
        assertThrows(IllegalArgumentException.class,()->vault.replace(OWNER,opened.lease,"{\"schema_version\":1,\"resources\":{\"nested\":{\"token\":\"synthetic\"}}}"));
        assertEquals(SNAPSHOT,vault.open(OWNER).snapshot);
    }

    private org.json.JSONObject credentials(String access,String refresh,String revision,String id) throws Exception {
        double now=System.currentTimeMillis()/1000.0;
        org.json.JSONObject principal=new org.json.JSONObject().put("id",id).put("auth_mode","cas").put("authenticated",true).put("profile",new org.json.JSONObject().put("id",id));
        return new org.json.JSONObject().put("schema_version",2).put("session_version",2).put("revision",revision).put("api_base","https://service.example/api/v1").put("owner",CredentialPolicy.owner("https://service.example/api/v1",id)).put("access_token",access).put("refresh_token",refresh).put("expires_at",now+10).put("refresh_expires_at",now+9000).put("refresh_idle_expires_at",now+8000).put("offline_expires_at",now+7000).put("session",new org.json.JSONObject().put("session_version",2).put("principal",principal));
    }
    @Test public void v2AtomicRotationKeepsSameAccountCacheAndRejectsStaleWrites() throws Exception {
        org.json.JSONObject first=credentials(TOKEN,"r".repeat(43),"revision-00000001","SYNTHETIC_A");
        tokens.setRecord(first.toString(),null);String owner=first.getString("owner");PersonalDataVault.OpenResult opened=vault.open(owner);vault.replace(owner,opened.lease,SNAPSHOT);
        org.json.JSONObject next=credentials(SECOND_TOKEN,"s".repeat(43),"revision-00000002","SYNTHETIC_A");
        tokens.setRecord(next.toString(),"revision-00000001");
        assertEquals(next.toString(),new TokenVault(context).getRecord());
        vault.replace(owner,opened.lease,SNAPSHOT);assertEquals(SNAPSHOT,new PersonalDataVault(context).open(owner).snapshot);
        assertThrows(IllegalStateException.class,()->tokens.setRecord(first.toString(),"revision-00000001"));
        assertEquals(SECOND_TOKEN,tokens.get());
        String persisted=context.getSharedPreferences("xiaowo_secure_token",Context.MODE_PRIVATE).getString("ciphertext","");
        assertFalse(persisted.contains(SECOND_TOKEN));assertFalse(persisted.contains("SYNTHETIC_A"));assertFalse(persisted.contains("s".repeat(43)));
    }
    @Test public void v2NativeOwnerBindingPreventsUnregisteredOfflineAccount() throws Exception {
        org.json.JSONObject first=credentials(TOKEN,"r".repeat(43),"revision-00000001","SYNTHETIC_A");tokens.setRecord(first.toString(),null);
        String owner=first.getString("owner");PersonalDataVault.OpenResult opened=vault.open(owner);vault.replace(owner,opened.lease,SNAPSHOT);
        assertThrows(IllegalStateException.class,()->vault.open(OTHER));
        org.json.JSONObject next=credentials(SECOND_TOKEN,"s".repeat(43),"revision-00000002","SYNTHETIC_B");tokens.setRecord(next.toString(),"revision-00000001");
        assertThrows(IllegalStateException.class,()->vault.replace(owner,opened.lease,SNAPSHOT));
        assertNull(vault.open(next.getString("owner")).snapshot);tokens.remove();
        assertThrows(IllegalStateException.class,()->tokens.setRecord(first.toString(),"revision-00000002"));
    }
    @Test public void officialDomainMigrationPreservesEncryptedCacheAndExplicitLogoutDestroysIt() throws Exception {
        String oldBase="https://150.158.32.37/api/v1",domain="https://xn--fiqy8y78zk5k.com/api/v1";
        org.json.JSONObject first=credentials(TOKEN,"r".repeat(43),"revision-00000001","SYNTHETIC_A")
            .put("api_base",oldBase).put("owner",CredentialPolicy.owner(oldBase,"SYNTHETIC_A"))
            .put("pending_request",new org.json.JSONObject().put("kind","refresh").put("request_id","request-00000001"));
        tokens.setRecord(first.toString(),null);
        String owner=first.getString("owner");PersonalDataVault.OpenResult opened=vault.open(owner);vault.replace(owner,opened.lease,SNAPSHOT);
        File cacheFile=new File(context.getNoBackupFilesDir(),"xiaowo_personal_data.v1");byte[] before=Files.readAllBytes(cacheFile.toPath());
        org.json.JSONObject migrated=new org.json.JSONObject(first.toString()).put("api_base",domain).put("revision","revision-00000002");
        tokens.setRecord(migrated.toString(),"revision-00000001");
        assertArrayEquals(before,Files.readAllBytes(cacheFile.toPath()));
        assertEquals(migrated.toString(),new TokenVault(context).getRecord());
        PersonalDataVault.OpenResult restored=new PersonalDataVault(context).open(CredentialPolicy.owner(domain,"SYNTHETIC_A"));
        assertEquals(SNAPSHOT,restored.snapshot);
        assertThrows(IllegalStateException.class,()->tokens.setRecord(first.toString(),"revision-00000001"));
        assertEquals(SNAPSHOT,new PersonalDataVault(context).open(owner).snapshot);
        tokens.remove();assertFalse(cacheFile.exists());
        assertThrows(IllegalStateException.class,()->vault.replace(owner,restored.lease,SNAPSHOT));
        assertThrows(IllegalStateException.class,()->vault.open(CredentialPolicy.owner(oldBase,"SYNTHETIC_A")));
        assertThrows(IllegalStateException.class,()->vault.open(CredentialPolicy.owner(domain,"SYNTHETIC_A")));
    }
}
