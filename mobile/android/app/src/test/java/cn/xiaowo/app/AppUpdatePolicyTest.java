package cn.xiaowo.app;

import static org.junit.Assert.*;

import java.io.ByteArrayInputStream;
import java.nio.charset.StandardCharsets;
import org.junit.Test;

public class AppUpdatePolicyTest {
    private static final String ORIGIN = "https://xn--fiqy8y78zk5k.com";
    private static final String APK = ORIGIN + "/downloads/xiaowa-1.3.17-release.apk";
    private static final String ABC_HASH = "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad";

    @Test public void onlyHigherVersionCodesAreUpdates() {
        assertTrue(AppUpdatePolicy.isNewer(25, 26));
        assertFalse(AppUpdatePolicy.isNewer(26, 26));
        assertFalse(AppUpdatePolicy.isNewer(26, 25));
    }

    @Test public void acceptsOnlyDirectHttpsApksOnTheOfficialDownloadPath() {
        assertTrue(AppUpdatePolicy.isApkUrl(APK));
        for (String url : new String[] { null, APK + "?file=other", APK + "#part", APK + "/",
                ORIGIN + "/downloads/../a.apk", ORIGIN + "/downloads/%2e%2e/a.apk",
                ORIGIN + "/downloads/sub/a.apk", ORIGIN + "/downloads/a.zip", ORIGIN + "/download/a.apk",
                "https://xn--fiqy8y78zk5k.com.attacker.test/downloads/a.apk",
                "https://xn--fiqy8y78zk5k.com@attacker.test/downloads/a.apk",
                "https://xn--fiqy8y78zk5k.com:443/downloads/a.apk",
                "http://xn--fiqy8y78zk5k.com/downloads/a.apk" }) {
            assertFalse(url, AppUpdatePolicy.isApkUrl(url));
        }
    }

    @Test public void externalBrowserOnlyOpensTheOfficialSiteOrFilingPage() {
        assertTrue(AppUpdatePolicy.isExternalUrl(APK));
        assertTrue(AppUpdatePolicy.isExternalUrl(ORIGIN + "/"));
        assertTrue(AppUpdatePolicy.isExternalUrl("https://beian.miit.gov.cn/"));
        assertFalse(AppUpdatePolicy.isExternalUrl("https://beian.miit.gov.cn.attacker.test/"));
        assertFalse(AppUpdatePolicy.isExternalUrl("https://someone@beian.miit.gov.cn/"));
        assertFalse(AppUpdatePolicy.isExternalUrl("https://beian.miit.gov.cn:8443/"));
        assertFalse(AppUpdatePolicy.isExternalUrl("javascript:alert(1)"));
    }

    @Test public void rejectsTamperedBytesAndNoncanonicalHashes() throws Exception {
        assertTrue(AppUpdatePolicy.matchesSha256(bytes("abc"), ABC_HASH));
        assertFalse(AppUpdatePolicy.matchesSha256(bytes("abd"), ABC_HASH));
        assertFalse(AppUpdatePolicy.matchesSha256(bytes("abc"), ABC_HASH.toUpperCase(java.util.Locale.ROOT)));
        assertFalse(AppUpdatePolicy.matchesSha256(bytes("abc"), "not-a-hash"));
    }

    private static ByteArrayInputStream bytes(String text) {
        return new ByteArrayInputStream(text.getBytes(StandardCharsets.UTF_8));
    }
}
