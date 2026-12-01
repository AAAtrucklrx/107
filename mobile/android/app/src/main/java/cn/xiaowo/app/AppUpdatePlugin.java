package cn.xiaowo.app;

import android.app.Activity;
import android.content.Intent;
import android.content.pm.PackageInfo;
import android.net.Uri;
import android.os.SystemClock;
import android.provider.Settings;
import android.util.Log;
import androidx.core.content.FileProvider;
import com.getcapacitor.JSObject;
import com.getcapacitor.Plugin;
import com.getcapacitor.PluginCall;
import com.getcapacitor.PluginMethod;
import com.getcapacitor.annotation.CapacitorPlugin;
import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.InputStream;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.time.OffsetDateTime;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.atomic.AtomicBoolean;
import javax.net.ssl.HttpsURLConnection;
import org.json.JSONArray;
import org.json.JSONObject;

@CapacitorPlugin(name = "AppUpdate")
public class AppUpdatePlugin extends Plugin {
    private static final String TAG = "XiaowoAppUpdate";
    private static final String MIME_APK = "application/vnd.android.package-archive";
    private static final int TIMEOUT_MS = 10_000;
    private static final int MAX_MANIFEST_BYTES = 64 * 1024;
    private static final long MAX_APK_BYTES = 512L * 1024 * 1024;
    private final ExecutorService worker = Executors.newSingleThreadExecutor();
    private final AtomicBoolean installing = new AtomicBoolean();

    @PluginMethod
    public void getAppInfo(PluginCall call) {
        try {
            call.resolve(appInfo(installedPackage()));
        } catch (Exception error) {
            call.reject("Could not read the installed version", "APP_INFO_FAILED");
        }
    }

    @PluginMethod
    public void checkUpdate(PluginCall call) {
        worker.execute(() -> {
            try {
                PackageInfo current = installedPackage();
                HttpsURLConnection connection = connection(
                    AppUpdatePolicy.DOWNLOADS + "latest.json?t=" + System.currentTimeMillis(), "application/json");
                long deadline = SystemClock.elapsedRealtime() + TIMEOUT_MS;
                JSONObject latest;
                try {
                    requireOk(connection);
                    try (InputStream in = connection.getInputStream(); ByteArrayOutputStream out = new ByteArrayOutputStream()) {
                        byte[] buffer = new byte[4096];
                        for (int read; (read = in.read(buffer)) != -1;) {
                            if (out.size() + read > MAX_MANIFEST_BYTES || SystemClock.elapsedRealtime() > deadline) {
                                throw new IOException("Update manifest exceeded its size or time limit");
                            }
                            out.write(buffer, 0, read);
                        }
                        latest = new JSONObject(new String(out.toByteArray(), StandardCharsets.UTF_8));
                    }
                } finally {
                    connection.disconnect();
                }
                long remote = validateManifest(latest);
                JSObject result = new JSObject();
                result.put("current", appInfo(current));
                result.put("latest", latest);
                result.put("updateAvailable", AppUpdatePolicy.isNewer(current.getLongVersionCode(), remote));
                Log.i(TAG, "Checked official manifest, installed=" + current.getLongVersionCode() + ", latest=" + remote);
                call.resolve(result);
            } catch (Exception error) {
                call.reject("Could not check for an app update", "UPDATE_CHECK_FAILED");
            }
        });
    }

    @PluginMethod
    public void downloadAndInstall(PluginCall call) {
        String url = call.getString("apkUrl");
        String sha256 = call.getString("sha256");
        Object rawVersion = call.getData().opt("versionCode");
        long version = rawVersion instanceof Integer || rawVersion instanceof Long ? ((Number) rawVersion).longValue() : 0;
        if (!AppUpdatePolicy.isApkUrl(url) || !AppUpdatePolicy.isSha256(sha256) || version <= 0) {
            call.reject("Invalid update details", "INVALID_UPDATE");
            return;
        }
        if (!installing.compareAndSet(false, true)) {
            call.reject("An update is already in progress", "UPDATE_BUSY");
            return;
        }
        worker.execute(() -> {
            final File apk;
            try {
                if (!AppUpdatePolicy.isNewer(installedPackage().getLongVersionCode(), version)) {
                    call.reject("The update is not newer than this installation", "INVALID_UPDATE");
                    installing.set(false);
                    return;
                }
                progress(version, 0);
                apk = verifiedApk(url, sha256, version);
                progress(version, 100);
                Log.i(TAG, "Verified APK SHA-256 for versionCode=" + version);
            } catch (Exception error) {
                call.reject("Could not download or verify the app update", "UPDATE_DOWNLOAD_FAILED");
                installing.set(false);
                return;
            }
            launchInstaller(call, apk);
        });
    }

    @PluginMethod
    public void openInstallSettings(PluginCall call) {
        Intent intent = new Intent(Settings.ACTION_MANAGE_UNKNOWN_APP_SOURCES,
            Uri.fromParts("package", getContext().getPackageName(), null));
        openIntent(call, intent);
    }

    @PluginMethod
    public void openExternalUrl(PluginCall call) {
        String url = call.getString("url");
        if (!AppUpdatePolicy.isExternalUrl(url)) {
            call.reject("External address is not allowed", "INVALID_EXTERNAL_URL");
            return;
        }
        openIntent(call, new Intent(Intent.ACTION_VIEW, Uri.parse(url)).addCategory(Intent.CATEGORY_BROWSABLE));
    }

    private void openIntent(PluginCall call, Intent intent) {
        Activity activity = getActivity();
        activity.runOnUiThread(() -> {
            try {
                activity.startActivity(intent);
                call.resolve();
            } catch (RuntimeException unavailable) {
                call.reject("Android could not open the requested screen", "EXTERNAL_ACTIVITY_UNAVAILABLE");
            }
        });
    }

    private void launchInstaller(PluginCall call, File apk) {
        Activity activity = getActivity();
        activity.runOnUiThread(() -> {
            try {
                JSObject result = new JSObject();
                if (!activity.getPackageManager().canRequestPackageInstalls()) {
                    result.put("status", "permissionRequired");
                } else {
                    Uri uri = FileProvider.getUriForFile(activity, activity.getPackageName() + ".fileprovider", apk);
                    Intent intent = new Intent(Intent.ACTION_VIEW)
                        .setDataAndType(uri, MIME_APK)
                        .addFlags(Intent.FLAG_GRANT_READ_URI_PERMISSION | Intent.FLAG_ACTIVITY_NEW_TASK);
                    activity.startActivity(intent);
                    result.put("status", "installerLaunched");
                }
                installing.set(false);
                call.resolve(result);
            } catch (RuntimeException unavailable) {
                installing.set(false);
                call.reject("Android could not open the package installer", "INSTALLER_UNAVAILABLE");
            }
        });
    }

    private File verifiedApk(String url, String sha256, long version) throws IOException {
        File directory = new File(getContext().getCacheDir(), "updates");
        if (!directory.isDirectory() && !directory.mkdirs()) throw new IOException("Cannot create update cache");
        File apk = new File(directory, "update-" + version + "-" + sha256 + ".apk");
        File partial = new File(directory, "partial-" + apk.getName());
        File[] stale = directory.listFiles((dir, name) -> name.endsWith(".apk"));
        if (stale == null) throw new IOException("Cannot list update cache");
        for (File file : stale) {
            if (!file.equals(apk) && !file.delete()) throw new IOException("Cannot clear previous APK");
        }
        if (apk.isFile()) {
            if (matchesApk(apk, sha256, version)) return apk;
            if (!apk.delete()) throw new IOException("Cannot remove invalid cached APK");
        }
        try {
            download(url, partial, version);
            if (!matchesApk(partial, sha256, version)) throw new IOException("APK checksum or identity is invalid");
            if (!partial.renameTo(apk)) throw new IOException("Cannot finalize verified APK");
            return apk;
        } finally {
            if (partial.exists() && !partial.delete()) Log.w(TAG, "Could not remove partial APK");
        }
    }

    private boolean matchesApk(File apk, String sha256, long version) throws IOException {
        try (InputStream in = new FileInputStream(apk)) {
            if (!AppUpdatePolicy.matchesSha256(in, sha256)) return false;
        }
        PackageInfo candidate = getContext().getPackageManager().getPackageArchiveInfo(apk.getAbsolutePath(), 0);
        return candidate != null && getContext().getPackageName().equals(candidate.packageName)
            && candidate.getLongVersionCode() == version;
    }

    private void download(String url, File partial, long version) throws IOException {
        HttpsURLConnection connection = connection(url, MIME_APK);
        try {
            requireOk(connection);
            long length = connection.getContentLengthLong();
            if (length > MAX_APK_BYTES) throw new IOException("APK is too large");
            try (InputStream in = connection.getInputStream(); FileOutputStream out = new FileOutputStream(partial)) {
                byte[] buffer = new byte[64 * 1024];
                long received = 0;
                int lastPercent = 0;
                for (int read; (read = in.read(buffer)) != -1;) {
                    received += read;
                    if (received > MAX_APK_BYTES || Thread.currentThread().isInterrupted()) {
                        throw new IOException("APK exceeds the size limit or download cancelled");
                    }
                    out.write(buffer, 0, read);
                    if (length > 0) {
                        int percent = (int) Math.min(99, received * 100 / length);
                        if (percent != lastPercent) {
                            lastPercent = percent;
                            progress(version, percent);
                        }
                    }
                }
                if (length >= 0 && received != length) throw new IOException("Incomplete APK");
            }
        } finally {
            connection.disconnect();
        }
    }

    private void progress(long version, int percent) {
        JSObject data = new JSObject();
        data.put("versionCode", version);
        data.put("percent", percent);
        notifyListeners("downloadProgress", data);
    }

    private PackageInfo installedPackage() throws android.content.pm.PackageManager.NameNotFoundException {
        return getContext().getPackageManager().getPackageInfo(getContext().getPackageName(), 0);
    }

    private static JSObject appInfo(PackageInfo info) {
        JSObject result = new JSObject();
        result.put("versionName", info.versionName);
        result.put("versionCode", info.getLongVersionCode());
        return result;
    }

    private static long validateManifest(JSONObject data) throws Exception {
        String name = data.getString("versionName");
        String apk = data.getString("fileName");
        String url = data.getString("apkUrl");
        if (!name.matches("[0-9]+\\.[0-9]+\\.[0-9]+") || !apk.equals("xiaowa-" + name + "-release.apk")
                || !AppUpdatePolicy.isApkUrl(url) || !url.equals(AppUpdatePolicy.DOWNLOADS + apk)
                || !AppUpdatePolicy.isSha256(data.getString("sha256")) || positiveInteger(data, "size") > MAX_APK_BYTES) {
            throw new IOException("Invalid update manifest");
        }
        OffsetDateTime.parse(data.getString("publishedAt"));
        JSONArray notes = data.getJSONArray("releaseNotes");
        for (int index = 0; index < notes.length(); index++) {
            if (!(notes.get(index) instanceof String text) || text.trim().isEmpty()) throw new IOException("Invalid update note");
        }
        return positiveInteger(data, "versionCode");
    }

    private static long positiveInteger(JSONObject data, String key) throws Exception {
        Object value = data.get(key);
        if ((value instanceof Integer || value instanceof Long) && ((Number) value).longValue() > 0) {
            return ((Number) value).longValue();
        }
        throw new IOException("Invalid update manifest integer");
    }

    private static HttpsURLConnection connection(String url, String accept) throws IOException {
        HttpsURLConnection connection = (HttpsURLConnection) new URL(url).openConnection();
        connection.setConnectTimeout(TIMEOUT_MS);
        connection.setReadTimeout(TIMEOUT_MS);
        connection.setInstanceFollowRedirects(false);
        connection.setUseCaches(false);
        connection.setRequestProperty("Accept", accept);
        connection.setRequestProperty("Cache-Control", "no-cache");
        connection.setRequestProperty("Accept-Encoding", "identity");
        return connection;
    }

    private static void requireOk(HttpsURLConnection connection) throws IOException {
        if (connection.getResponseCode() != HttpsURLConnection.HTTP_OK) throw new IOException("Update server request failed");
    }

    @Override protected void handleOnDestroy() {
        worker.shutdownNow();
    }
}
