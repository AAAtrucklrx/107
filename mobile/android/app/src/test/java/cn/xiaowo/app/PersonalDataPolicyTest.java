package cn.xiaowo.app;

import static org.junit.Assert.*;
import java.util.Collections;
import org.junit.Test;

public class PersonalDataPolicyTest {
    private static String snapshot(String resource) {
        return "{\"schema_version\":1,\"resources\":{\"young\":" + resource + "}}";
    }
    @Test public void acceptsStructuredPersonalDataWithoutCredentials() throws Exception {
        String value=snapshot("{\"fetched_at\":\"2026-10-28\",\"data\":{\"score\":12,\"source\":\"real\",\"name\":\"合成测试\",\"tokenization_count\":2}}");
        assertEquals(value,PersonalDataPolicy.validateSnapshot(value));
    }
    @Test public void rejectsSecretsInNestedObjectsAndArrays() {
        for(String key:new String[]{"token","access_token","Cookie","password","csrf_token","SOURCEID_TGC","SOURCEID_TGT","JSESSIONID","CASTGC","api_key","private_key","authorization","youngToken"}) {
            assertThrows(IllegalArgumentException.class,()->PersonalDataPolicy.validateSnapshot(snapshot("[{\"nested\":{\""+key+"\":\"synthetic-secret\"}}]")));
        }
    }
    @Test public void requiresExactVersionAndObjectResources() {
        for(String value:new String[]{"[]","{}","{\"schema_version\":\"1\",\"resources\":{}}","{\"schema_version\":2,\"resources\":{}}","{\"schema_version\":1,\"resources\":[]}","{\"schema_version\":1,\"resources\":{}} trailing"}) {
            assertThrows(IllegalArgumentException.class,()->PersonalDataPolicy.validateSnapshot(value));
        }
    }
    @Test public void maximumUsesUtf8BytesAndDepthIsBounded() {
        assertThrows(IllegalArgumentException.class,()->PersonalDataPolicy.validateSnapshot(snapshot("{\"text\":\""+String.join("",Collections.nCopies(400000,"蛙"))+"\"}")));
        String nested="0";
        for(int i=0;i<40;i++)nested="{\"data\":"+nested+"}";
        final String deep=nested;
        assertThrows(IllegalArgumentException.class,()->PersonalDataPolicy.validateSnapshot(snapshot(deep)));
    }
    @Test public void ownerIsOpaqueSha256AndCannotBeAPathOrIdentity() {
        assertEquals(String.join("",Collections.nCopies(64,"a")),PersonalDataPolicy.validateOwner(String.join("",Collections.nCopies(64,"a"))));
        for(String owner:new String[]{"PB00000000","../owner","","A".repeat(64)})assertThrows(IllegalArgumentException.class,()->PersonalDataPolicy.validateOwner(owner));
    }
    @Test public void actualYoungModuleKeysAreDisplayDataRatherThanSecrets() throws Exception {
        String value=snapshot("{\"fetched_at\":\"2026-10-28T12:00:00Z\",\"data\":{\"profile\":{\"total_hours\":1.5,\"modules\":[{\"key\":\"virtue\",\"name\":\"德\",\"hours\":1.5,\"score\":0.25}]},\"labels\":[],\"pending_activities\":[],\"sections\":{\"profile\":{\"status\":\"ok\"}}}}");
        assertEquals(value,PersonalDataPolicy.validateSnapshot(value));
    }
    @Test public void completeAccountActivitiesFitExistingEncryptedSnapshotContract() throws Exception {
        String value="{\"schema_version\":1,\"resources\":{\"activities\":{\"fetchedAt\":\"2026-11-05T00:00:00Z\",\"data\":{\"schema_version\":1,\"scope\":\"account\",\"owner\":{\"student_id\":\"SYNTHETIC_A\"},\"complete\":true,\"total\":1,\"items\":[{\"id\":\"1\",\"title\":\"合成讲座\",\"description\":\"摘要\",\"location\":\"合成活动室\"}],\"source\":{\"kind\":\"young_live\"},\"limitations\":[]}}}}";
        assertEquals(value,PersonalDataPolicy.validateSnapshot(value));
        assertThrows(IllegalArgumentException.class,()->PersonalDataPolicy.validateSnapshot(value.replace("\"location\"", "\"cookie\"")));
    }
}
