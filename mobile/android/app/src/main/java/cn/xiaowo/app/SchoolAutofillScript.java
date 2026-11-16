package cn.xiaowo.app;

import android.content.Context;
import java.io.InputStream;
import java.io.ByteArrayOutputStream;
import java.nio.charset.StandardCharsets;
import org.json.JSONObject;

/** No credential is interpolated into executable JavaScript; replies carry JSON data. */
final class SchoolAutofillScript {
    private SchoolAutofillScript() {}
    static String install(Context context, String nonce, boolean remember) throws Exception {
        try(InputStream input=context.getResources().openRawResource(R.raw.school_autofill)) {
            ByteArrayOutputStream output=new ByteArrayOutputStream();
            byte[] buffer=new byte[4096];int count;
            while((count=input.read(buffer))!=-1)output.write(buffer,0,count);
            return new String(output.toByteArray(), StandardCharsets.UTF_8)+"("+JSONObject.quote(nonce)+","+remember+");";
        }
    }
    static String remember(String nonce, boolean enabled) {
        return "(()=>{const a=window.__xiaowoSchoolAutofill;if(location.origin==='https://id.ustc.edu.cn'&&location.pathname==='/cas/login'&&!location.hash&&a&&a.nonce==="
            +JSONObject.quote(nonce)+")a.remember("+enabled+");})()";
    }
}
