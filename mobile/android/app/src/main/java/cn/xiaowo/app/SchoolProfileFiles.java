package cn.xiaowo.app;

import java.io.File;
import java.io.FileOutputStream;
import java.io.IOException;
import java.nio.file.Files;
import java.nio.file.LinkOption;

/** Only Chromium's fixed suffix directories are eligible; never follow a filesystem link. */
final class SchoolProfileFiles {
    static final String SUFFIX = "school_login";
    private static final String READY = "xiaowo_school_profile_persistent_v1";
    private static final String DELETE_PENDING = "xiaowo_school_profile_delete_pending";
    private static final String CREDENTIALS_DELETE_PENDING = "xiaowo_school_credentials_delete_pending";
    /** Record logout before closing the browser so a crash cannot resurrect its session. */
    static void requestCleanup(File stateDir) throws IOException { marker(stateDir, DELETE_PENDING); }
    static boolean cleanupRequested(File stateDir) { return new File(stateDir,DELETE_PENDING).exists(); }
    static void requestCredentialsCleanup(File stateDir) throws IOException {marker(stateDir,CREDENTIALS_DELETE_PENDING);}
    static boolean credentialsCleanupRequested(File stateDir) {return new File(stateDir,CREDENTIALS_DELETE_PENDING).exists();}
    static void finishCredentialsCleanup(File stateDir) throws IOException {Files.deleteIfExists(new File(stateDir,CREDENTIALS_DELETE_PENDING).toPath());}

    /** Called only after Binder death and process absence; returns whether files were deleted. */
    static boolean finishSession(File dataDir, File cacheDir, File stateDir, boolean schoolProcessAlive, boolean clear) throws Exception {
        if (schoolProcessAlive) throw new IllegalStateException("SCHOOL_PROCESS_ALIVE");
        File ready = new File(stateDir, READY), pending = new File(stateDir, DELETE_PENDING);
        if (clear) requestCleanup(stateDir);
        // A pre-upgrade temporary browser may have been interrupted before cleanup.
        // Migrate that profile once, before accepting persistent school sessions.
        boolean deleting = clear || !ready.isFile() || pending.exists();
        if (deleting) {
            delete(dataDir, cacheDir, false);
            marker(stateDir, READY);
            Files.deleteIfExists(pending.toPath());
        }
        return deleting;
    }

    private static void marker(File stateDir, String name) throws IOException {
        if ((!stateDir.isDirectory() && !stateDir.mkdirs()) || Files.isSymbolicLink(stateDir.toPath()))
            throw new IOException("PROFILE_STATE_UNAVAILABLE");
        File target = new File(stateDir, name);
        if (Files.isSymbolicLink(target.toPath())) throw new IOException("PROFILE_STATE_INVALID");
        try (FileOutputStream output = new FileOutputStream(target)) { output.write(1); output.getFD().sync(); }
    }
    static void delete(File dataDir, File cacheDir, boolean schoolProcessAlive) throws Exception {
        if (schoolProcessAlive) throw new IllegalStateException("SCHOOL_PROCESS_ALIVE");
        File data = new File(dataDir, "app_webview_" + SUFFIX);
        // Huawei 114 honors the suffix but stores its actual Chromium profile under this additional root.
        File huawei = new File(dataDir, "app_hws_webview_" + SUFFIX);
        File cache = new File(cacheDir, "webview_" + SUFFIX);
        validateRoot(data, dataDir);
        validateRoot(huawei,dataDir);
        validateRoot(cache, cacheDir);
        remove(data);
        remove(huawei);
        remove(cache);
        if (Files.exists(data.toPath(), LinkOption.NOFOLLOW_LINKS) || Files.exists(huawei.toPath(), LinkOption.NOFOLLOW_LINKS) || Files.exists(cache.toPath(), LinkOption.NOFOLLOW_LINKS))
            throw new IOException("PROFILE_REMAINED");
    }
    static void requireInitialized(File dataDir,File cacheDir,String provider) throws IOException {
        File data=new File(dataDir,"app_webview_"+SUFFIX), cache=new File(cacheDir,"webview_"+SUFFIX);
        validateRoot(data,dataDir);validateRoot(cache,cacheDir);
        if(!data.isDirectory() || !cache.isDirectory()) throw new IOException("PROFILE_PATH_UNSUPPORTED");
        File huawei=new File(dataDir,"app_hws_webview_"+SUFFIX);
        validateRoot(huawei,dataDir);
        if("com.huawei.webview".equals(provider) && !huawei.isDirectory()) throw new IOException("PROFILE_PATH_UNSUPPORTED");
    }
    private static void validateRoot(File root, File parent) throws IOException {
        if (Files.isSymbolicLink(root.toPath()) || !root.getCanonicalFile().getParentFile().equals(parent.getCanonicalFile()))
            throw new IOException("PROFILE_PATH_INVALID");
    }
    private static void remove(File file) throws IOException {
        if (!Files.exists(file.toPath(), LinkOption.NOFOLLOW_LINKS)) return;
        if (Files.isSymbolicLink(file.toPath())) { Files.delete(file.toPath()); return; }
        if (file.isDirectory()) {
            File[] children = file.listFiles();
            if (children == null) throw new IOException("PROFILE_UNREADABLE");
            for (File child : children) remove(child);
        }
        Files.delete(file.toPath());
    }
}
