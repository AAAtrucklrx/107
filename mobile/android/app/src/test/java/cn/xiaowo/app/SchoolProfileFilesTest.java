package cn.xiaowo.app;
import static org.junit.Assert.*;
import java.io.File;
import java.nio.file.Files;
import org.junit.Rule;
import org.junit.Test;
import org.junit.rules.TemporaryFolder;
public class SchoolProfileFilesTest {
    @Rule public TemporaryFolder temp = new TemporaryFolder();
    @Test public void deletesOnlyDedicatedDataAndCache() throws Exception {
        File data=temp.newFolder("data"), cache=temp.newFolder("cache");
        File ordinary=new File(data,"app_webview/Default"); ordinary.mkdirs();
        Files.write(new File(ordinary,"history").toPath(),new byte[]{1});
        File school=new File(data,"app_webview_school_login/Default"); school.mkdirs();
        Files.write(new File(school,"Cookies-wal").toPath(),new byte[]{2});
        new File(cache,"webview_school_login/Cache").mkdirs();
        File huawei=new File(data,"app_hws_webview_school_login/Default");huawei.mkdirs();
        Files.write(new File(huawei,"Cookies").toPath(),new byte[]{3});
        File huaweiDefault=new File(data,"app_hws_webview/Default");huaweiDefault.mkdirs();
        Files.write(new File(huaweiDefault,"history").toPath(),new byte[]{4});
        SchoolProfileFiles.delete(data,cache,false);
        assertTrue(new File(ordinary,"history").isFile());
        assertFalse(new File(data,"app_webview_school_login").exists());
        assertFalse(new File(cache,"webview_school_login").exists());
        assertFalse(new File(data,"app_hws_webview_school_login").exists());
        assertTrue(new File(huaweiDefault,"history").isFile());
    }
    @Test public void refusesToDeleteWhileSchoolProcessLives() throws Exception {
        File data=temp.newFolder("data"), cache=temp.newFolder("cache");
        File school=new File(data,"app_webview_school_login"); school.mkdirs();
        assertThrows(IllegalStateException.class,()->SchoolProfileFiles.delete(data,cache,true));
        assertTrue(school.exists());
    }
    @Test public void neverFollowsNestedSymlinksIntoDefaultProfile() throws Exception {
        File data=temp.newFolder("data"), cache=temp.newFolder("cache");
        File ordinary=new File(data,"app_webview");ordinary.mkdirs();
        Files.write(new File(ordinary,"history").toPath(),new byte[]{1});
        File school=new File(data,"app_webview_school_login");school.mkdirs();
        Files.createSymbolicLink(new File(school,"escape").toPath(),ordinary.toPath());
        SchoolProfileFiles.delete(data,cache,false);
        assertTrue(new File(ordinary,"history").isFile());
        assertFalse(school.exists());
    }
    @Test public void refusesASymlinkAsProfileRoot() throws Exception {
        File data=temp.newFolder("data"), cache=temp.newFolder("cache");
        File ordinary=new File(data,"app_webview");ordinary.mkdirs();
        Files.createSymbolicLink(new File(data,"app_webview_school_login").toPath(),ordinary.toPath());
        assertThrows(java.io.IOException.class,()->SchoolProfileFiles.delete(data,cache,false));
        assertTrue(ordinary.exists());
    }
    @Test public void migratesOldTemporaryProfileOnlyOnceThenPreservesSessionAcrossClose() throws Exception {
        File data=temp.newFolder("data"), cache=temp.newFolder("cache"), state=temp.newFolder("no_backup");
        File school=new File(data,"app_webview_school_login/Default");school.mkdirs();
        File cookie=new File(school,"Cookies");Files.write(cookie.toPath(),new byte[]{1});
        assertTrue(SchoolProfileFiles.finishSession(data,cache,state,false,false));
        assertFalse(cookie.exists());
        school.mkdirs();Files.write(cookie.toPath(),new byte[]{2});
        new File(cache,"webview_school_login/Cache").mkdirs();
        assertFalse(SchoolProfileFiles.finishSession(data,cache,state,false,false));
        assertFalse(SchoolProfileFiles.finishSession(data,cache,state,false,false));
        assertArrayEquals(new byte[]{2},Files.readAllBytes(cookie.toPath()));
        assertTrue(new File(cache,"webview_school_login/Cache").exists());
    }
    @Test public void pendingLogoutSurvivesProcessRestartAndMustClearBeforeReuse() throws Exception {
        File data=temp.newFolder("data"), cache=temp.newFolder("cache"), state=temp.newFolder("no_backup");
        SchoolProfileFiles.finishSession(data,cache,state,false,false);
        File school=new File(data,"app_webview_school_login/Default");school.mkdirs();
        File cookie=new File(school,"Cookies");Files.write(cookie.toPath(),new byte[]{1});
        SchoolProfileFiles.requestCleanup(state);
        assertThrows(IllegalStateException.class,()->SchoolProfileFiles.finishSession(data,cache,state,true,false));
        assertTrue(cookie.exists());
        // New invocation has no in-memory clear flag, but the durable marker still wins.
        assertTrue(SchoolProfileFiles.finishSession(data,cache,state,false,false));
        assertFalse(cookie.exists());
        assertFalse(SchoolProfileFiles.finishSession(data,cache,state,false,false));
    }
    @Test public void explicitLogoutDeletesAllSchoolStoresButKeepsDefaultProfile() throws Exception {
        File data=temp.newFolder("data"), cache=temp.newFolder("cache"), state=temp.newFolder("no_backup");
        SchoolProfileFiles.finishSession(data,cache,state,false,false);
        File school=new File(data,"app_hws_webview_school_login/Default");school.mkdirs();
        Files.write(new File(school,"Cookies-wal").toPath(),new byte[]{1});
        File ordinary=new File(data,"app_webview/Default");ordinary.mkdirs();
        Files.write(new File(ordinary,"history").toPath(),new byte[]{2});
        assertTrue(SchoolProfileFiles.finishSession(data,cache,state,false,true));
        assertFalse(school.exists());
        assertArrayEquals(new byte[]{2},Files.readAllBytes(new File(ordinary,"history").toPath()));
    }
    @Test public void failedLogoutRemainsPendingAndLaterPrepareCannotSkipDeletion() throws Exception {
        File data=temp.newFolder("data"), cache=temp.newFolder("cache"), state=temp.newFolder("no_backup");
        SchoolProfileFiles.finishSession(data,cache,state,false,false);
        File ordinary=new File(data,"app_webview");ordinary.mkdirs();
        File school=new File(data,"app_webview_school_login");
        Files.createSymbolicLink(school.toPath(),ordinary.toPath());
        assertThrows(java.io.IOException.class,()->SchoolProfileFiles.finishSession(data,cache,state,false,true));
        Files.delete(school.toPath());school.mkdirs();
        Files.write(new File(school,"Cookies").toPath(),new byte[]{1});
        assertTrue(SchoolProfileFiles.finishSession(data,cache,state,false,false));
        assertFalse(school.exists());
        assertTrue(ordinary.exists());
    }
}
