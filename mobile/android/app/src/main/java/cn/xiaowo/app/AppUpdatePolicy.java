package cn.xiaowo.app;

import java.io.IOException;
import java.io.InputStream;
import java.net.URI;
import java.net.URISyntaxException;
import java.security.MessageDigest;
import java.security.NoSuchAlgorithmException;
import java.util.regex.Pattern;

final class AppUpdatePolicy {
    static final String HOST = "xn--fiqy8y78zk5k.com";
    static final String DOWNLOADS = "https://" + HOST + "/downloads/";
    private static final String FILING_HOST = "beian.miit.gov.cn";
    private static final Pattern APK_PATH = Pattern.compile("/downloads/[A-Za-z0-9][A-Za-z0-9._-]*\\.apk");
    private static final Pattern SHA256 = Pattern.compile("[a-f0-9]{64}");

    private AppUpdatePolicy() {}

    static boolean isNewer(long current, long candidate) {
        return current > 0 && candidate > current;
    }

    static boolean isApkUrl(String value) {
        URI uri = httpsUri(value);
        return uri != null && HOST.equals(uri.getRawAuthority()) && uri.getRawQuery() == null
            && uri.getRawFragment() == null && APK_PATH.matcher(uri.getRawPath()).matches();
    }

    static boolean isExternalUrl(String value) {
        URI uri = httpsUri(value);
        return uri != null && (HOST.equals(uri.getRawAuthority()) || FILING_HOST.equals(uri.getRawAuthority()));
    }

    private static URI httpsUri(String value) {
        if (value == null) return null;
        try {
            URI uri = new URI(value);
            return "https".equals(uri.getScheme()) && uri.getHost() != null ? uri : null;
        } catch (URISyntaxException invalid) {
            return null;
        }
    }

    static boolean isSha256(String value) {
        return value != null && SHA256.matcher(value).matches();
    }

    static boolean matchesSha256(InputStream input, String expected) throws IOException {
        if (!isSha256(expected)) return false;
        byte[] expectedBytes = new byte[32];
        for (int i = 0; i < expectedBytes.length; i++) {
            expectedBytes[i] = (byte) Integer.parseInt(expected.substring(i * 2, i * 2 + 2), 16);
        }
        final MessageDigest digest;
        try {
            digest = MessageDigest.getInstance("SHA-256");
        } catch (NoSuchAlgorithmException unavailable) {
            throw new IllegalStateException("SHA-256 unavailable", unavailable);
        }
        byte[] buffer = new byte[64 * 1024];
        for (int read; (read = input.read(buffer)) != -1;) digest.update(buffer, 0, read);
        return MessageDigest.isEqual(digest.digest(), expectedBytes);
    }
}
