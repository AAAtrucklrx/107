package cn.xiaowo.app;

import com.getcapacitor.JSObject;
import com.getcapacitor.Plugin;
import com.getcapacitor.PluginCall;
import com.getcapacitor.PluginMethod;
import com.getcapacitor.annotation.CapacitorPlugin;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import org.json.JSONObject;

@CapacitorPlugin(name="PersonalData")
public final class PersonalDataPlugin extends Plugin {
    private final ExecutorService worker=Executors.newSingleThreadExecutor();
    private PersonalDataVault vault;
    @Override public void load() { vault=new PersonalDataVault(getContext()); }
    @PluginMethod public void open(PluginCall call) {
        String owner=call.getString("owner");
        worker.execute(()->{
            try {
                PersonalDataVault.OpenResult opened=vault.open(owner);
                JSObject result=new JSObject();result.put("lease",opened.lease);result.put("snapshot",opened.snapshot==null?JSONObject.NULL:opened.snapshot);
                call.resolve(result);
            } catch(Exception error) { reject(call,error); }
        });
    }
    @PluginMethod public void replace(PluginCall call) {
        String owner=call.getString("owner"),lease=call.getString("lease"),snapshot=call.getString("snapshot");
        worker.execute(()->{
            try { vault.replace(owner,lease,snapshot);call.resolve(); }
            catch(Exception error) { reject(call,error); }
        });
    }
    @PluginMethod public void clear(PluginCall call) {
        worker.execute(()->{
            try { vault.clear();call.resolve(); }
            catch(Exception error) { reject(call,error); }
        });
    }
    private void reject(PluginCall call,Exception error) {
        if(error instanceof IllegalStateException)call.reject("个人数据缓存会话已更新，请重新读取。","PERSONAL_DATA_STALE");
        else if(error instanceof IllegalArgumentException)call.reject("个人数据缓存格式无效，未保存。","PERSONAL_DATA_INVALID");
        else call.reject("无法访问安全个人数据缓存，请重试。","PERSONAL_DATA_STORAGE_FAILED");
    }
    @Override protected void handleOnDestroy() { worker.shutdown(); }
}
