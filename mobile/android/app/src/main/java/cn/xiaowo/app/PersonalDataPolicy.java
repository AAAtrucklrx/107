package cn.xiaowo.app;

import java.nio.charset.StandardCharsets;
import java.util.Arrays;
import java.util.HashSet;
import java.util.Iterator;
import java.util.Locale;
import java.util.Set;
import org.json.JSONArray;
import org.json.JSONObject;
import org.json.JSONTokener;

/** Defensive native validation, independent of the frontend's field whitelist. */
final class PersonalDataPolicy {
    static final int MAX_BYTES = 1_048_576;
    private static final Set<String> SENSITIVE_KEYS = new HashSet<>(Arrays.asList(
        "secret", "apikey", "password", "passwd", "pwd", "cookie", "cookies", "setcookie",
        "token", "accesstoken", "refreshtoken", "idtoken", "authtoken", "youngtoken", "sessiontoken",
        "csrf", "csrftoken", "authorization", "bearer", "credentials", "credential", "session",
        "sourceidtgc", "sourceidtgt", "castgc", "jsessionid", "jwsession", "remembertoken", "ticket",
        "codeverifier", "privatekey"
    ));

    static String validateOwner(String owner) {
        if (owner == null || !owner.matches("[0-9a-f]{64}")) throw new IllegalArgumentException("PERSONAL_DATA_INVALID");
        return owner;
    }

    static String validateSnapshot(String value) {
        if (value == null || value.length() > MAX_BYTES || value.getBytes(StandardCharsets.UTF_8).length > MAX_BYTES)
            throw new IllegalArgumentException("PERSONAL_DATA_INVALID");
        try {
            boundedDepth(value);
            JSONTokener parser = new JSONTokener(value);
            Object parsed = parser.nextValue();
            if (!(parsed instanceof JSONObject) || parser.nextClean() != 0) throw new IllegalArgumentException();
            JSONObject root = (JSONObject) parsed;
            Object version = root.opt("schema_version");
            if (!(version instanceof Number) || ((Number) version).doubleValue() != 1.0 || !(root.opt("resources") instanceof JSONObject))
                throw new IllegalArgumentException();
            inspect(root, 0, new int[]{0});
            return value;
        } catch (Exception ignored) { throw new IllegalArgumentException("PERSONAL_DATA_INVALID"); }
    }

    private static void boundedDepth(String value) {
        boolean quoted = false, escaped = false;
        int depth = 0;
        for (int index=0; index<value.length(); index++) {
            char character=value.charAt(index);
            if (quoted) {
                if (escaped) escaped=false;
                else if (character=='\\') escaped=true;
                else if (character=='"') quoted=false;
            } else if (character=='"') quoted=true;
            else if (character=='{' || character=='[') { if (++depth>32) throw new IllegalArgumentException(); }
            else if (character=='}' || character==']') { if (--depth<0) throw new IllegalArgumentException(); }
        }
        if (quoted || depth!=0) throw new IllegalArgumentException();
    }

    private static void inspect(Object value, int depth, int[] count) throws Exception {
        if (depth>32 || ++count[0]>20000) throw new IllegalArgumentException();
        if (value instanceof JSONObject) {
            JSONObject object=(JSONObject)value;
            Iterator<String> keys=object.keys();
            while (keys.hasNext()) {
                String key=keys.next();
                String normalized=key.toLowerCase(Locale.ROOT).replace("_", "").replace("-", "");
                if (SENSITIVE_KEYS.contains(normalized)) throw new IllegalArgumentException();
                inspect(object.get(key),depth+1,count);
            }
        } else if (value instanceof JSONArray) {
            JSONArray array=(JSONArray)value;
            for (int index=0;index<array.length();index++) inspect(array.get(index),depth+1,count);
        }
    }
}
