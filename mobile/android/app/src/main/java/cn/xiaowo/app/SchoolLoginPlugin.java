package cn.xiaowo.app;

import android.os.Bundle;
import com.getcapacitor.JSObject;
import com.getcapacitor.Plugin;
import com.getcapacitor.PluginCall;
import com.getcapacitor.PluginMethod;
import com.getcapacitor.annotation.CapacitorPlugin;

@CapacitorPlugin(name="SchoolLogin")
public final class SchoolLoginPlugin extends Plugin {
    private SchoolProcessClient client;
    @Override public void load() {
        client=SchoolProcessClient.attach(getActivity(),(name,data)->{
            JSObject event=new JSObject();
            if("landed".equals(name)) event.put("url","https://jw.ustc.edu.cn/");
            notifyListeners(name,event);
        });
        client.close((ignored,error)->{});
    }
    SchoolProcessClient client() { return client; }
    @PluginMethod public void open(PluginCall call) {
        client.open(Boolean.TRUE.equals(call.getBoolean("automatic",false)),Boolean.TRUE.equals(call.getBoolean("allowAutoSubmit",false)),call.getString("expectedStudentId"),(data,error)->complete(call,error));
    }
    @PluginMethod public void recover(PluginCall call) {
        client.recover(call.getString("expectedStudentId"),(data,error)->{
            if(error!=null) {complete(call,error);return;}
            String outcome=data==null?"":data.getString("outcome","");
            if(!(outcome.equals("landed") || outcome.equals("interaction_required") || outcome.equals("unavailable") || outcome.equals("not_started"))) {
                complete(call,"INVALID_RECOVERY_RESULT");return;
            }
            JSObject result=new JSObject();result.put("outcome",outcome);
            result.put("passwordSubmitted",data.getBoolean("passwordSubmitted",true));call.resolve(result);
        });
    }
    @PluginMethod public void savedAccount(PluginCall call) {
        client.savedAccount((data,error)->{
            if(error!=null) {complete(call,error);return;}
            JSObject result=new JSObject();result.put("enabled",data.getBoolean("enabled",false));
            if(data.containsKey("saveResult"))result.put("saveResult",data.getString("saveResult"));
            call.resolve(result);
        });
    }
    @PluginMethod public void forgetSavedAccount(PluginCall call) {client.forgetSavedAccount((data,error)->complete(call,error));}
    @PluginMethod public void showStatus(PluginCall call) {
        client.status(call.getString("state",""),call.getString("message",""),call.getString("verifiedStudentId"),(data,error)->complete(call,error));
    }
    @PluginMethod public void close(PluginCall call) { client.close((data,error)->complete(call,error)); }
    @PluginMethod public void cleanup(PluginCall call) { client.cleanup((data,error)->complete(call,error)); }
    private void complete(PluginCall call,String error) {
        if(error==null) call.resolve();
        else call.reject("学校浏览器暂未准备好或退出清理未完成，请重试",error);
    }
    @Override protected void handleOnDestroy() {
        if(client!=null) {client.close((data,error)->{});client.release(getActivity());}
    }
}
