package cn.xiaowo.app;

import android.annotation.SuppressLint;
import android.content.Context;
import android.net.http.SslError;
import android.os.Handler;
import android.os.Looper;
import android.util.Log;
import android.view.View;
import android.view.ViewGroup;
import android.webkit.ConsoleMessage;
import android.webkit.CookieManager;
import android.webkit.JsPromptResult;
import android.webkit.JsResult;
import android.webkit.PermissionRequest;
import android.webkit.SslErrorHandler;
import android.webkit.WebChromeClient;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebSettings;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import androidx.webkit.WebViewCompat;
import androidx.webkit.WebViewFeature;
import java.util.Collections;
import org.json.JSONObject;

/** One school browser, hosted either by the existing login Activity or its bound service. */
final class SchoolBrowserSession {
    interface Listener {
        void status(String state, String message);
        void landed();
        void interactionRequired();
        void unavailable();
    }
    static final long RECOVERY_TIMEOUT_MS = 20_000;
    private final Context context;
    private final boolean automatic;
    private final Listener listener;
    private final LoginSession session = new LoginSession();
    private final SchoolPageLoadState pageLoad = new SchoolPageLoadState();
    private final Handler main = new Handler(Looper.getMainLooper());
    private final SchoolAutofillState autofill;
    private final long attempt;
    private SchoolCredentialVault.Saved savedAccount;
    private WebView browser;
    private Runnable slowNotice, deadline;
    private boolean started, closed, terminal, pageFailed, importFailure, submitted;
    private boolean autofillSupported;

    SchoolBrowserSession(Context context, boolean automatic, String expectedStudentId, Listener listener) {
        this.context=context; this.automatic=automatic; this.listener=listener;
        try { savedAccount=new SchoolCredentialVault(context).get(); } catch(Exception ignored) { savedAccount=null; }
        autofill=new SchoolAutofillState(automatic,savedAccount!=null,expectedStudentId);
        attempt=session.begin();session.activate(attempt);
        try { createBrowser(); } catch(RuntimeException error) {close();throw error;}
    }
    WebView view() { return browser; }
    boolean isActive() { return !closed && session.isActive(); }
    boolean remembering() { return autofill.remembering(); }
    boolean autofillSupported() { return autofillSupported; }
    // True also covers an in-flight submit reply whose JS acknowledgement has not arrived.
    boolean passwordSubmitted() { return submitted; }
    void start() {
        if(!isActive() || started) return;
        started=true;
        if(automatic) {deadline=()->unavailable("学校连接恢复超时，请稍后重试。");main.postDelayed(deadline,RECOVERY_TIMEOUT_MS);}
        status("loading",automatic?"正在恢复学校连接…":"正在连接学校登录页…");
        browser.loadUrl(SchoolPolicy.LOGIN_URL);
    }
    void setRemember(boolean enabled) {
        if(!isActive()) return;
        autofill.remember(enabled && autofillSupported);
        Log.i("SchoolAutofill","stage=consent result="+(enabled?(autofillSupported?"enabled":"unsupported"):"disabled"));
        if(!enabled) {
            savedAccount=null;
            try {new SchoolCredentialVault(context).forget();}
            catch(Exception ignored) {status("error","未能移除已保存账号，请返回「我的」重试删除。");}
        }
        if(SchoolPolicy.allowedAutofillPage(browser.getUrl()))
            browser.evaluateJavascript(SchoolAutofillScript.remember(autofill.nonce(),autofill.remembering()),null);
    }
    String showStatus(String state, String message, String verifiedStudentId) {
        if(!isActive()) return null;
        pageLoad.pause();cancelTimers();importFailure="error".equals(state);
        String saveResult=null;
        if("success".equals(state)) {
            saveResult=autofill.remembering()?"no_candidate":"not_requested";
            SchoolAutofillState.Candidate candidate=autofill.verified(verifiedStudentId);
            if(candidate!=null) {
                try {new SchoolCredentialVault(context).save(verifiedStudentId,candidate.username,candidate.password);saveResult="saved";}
                catch(Exception ignored) {saveResult="storage_failed";}
            }
            if("saved".equals(saveResult)) message+="\n账号密码已加密保存在本机，密码自动填充已开启。";
            else if("storage_failed".equals(saveResult)) message+="\n本次密码保存失败，可在下次学校登录时重试保存。";
            else if("no_candidate".equals(saveResult)) message+="\n本次未保存新的密码，可在下次学校密码登录时重试保存。";
            else message+="\n本次未开启密码自动填充。";
            Log.i("SchoolAutofill","stage=save result="+saveResult);
            savedAccount=null;
        }
        if(importFailure)autofill.stopAutomatic();
        status(state,message);
        if(!automatic)browser.setVisibility(importFailure?View.VISIBLE:View.INVISIBLE);
        return saveResult;
    }
    boolean importFailed() { return importFailure; }
    void retry() {
        if(!isActive() || automatic) return;
        cancelTimers();browser.stopLoading();pageFailed=false;importFailure=false;session.retry();
        browser.setVisibility(View.VISIBLE);browser.loadUrl(SchoolPolicy.LOGIN_URL);
    }

    @SuppressLint("SetJavaScriptEnabled")
    private void createBrowser() {
        browser=new WebView(context);
        browser.setImportantForAutofill(View.IMPORTANT_FOR_AUTOFILL_NO_EXCLUDE_DESCENDANTS);
        WebSettings settings=browser.getSettings();
        settings.setJavaScriptEnabled(true);settings.setDomStorageEnabled(true);
        settings.setAllowFileAccess(false);settings.setAllowContentAccess(false);
        settings.setAllowFileAccessFromFileURLs(false);settings.setAllowUniversalAccessFromFileURLs(false);
        settings.setMixedContentMode(WebSettings.MIXED_CONTENT_NEVER_ALLOW);
        settings.setCacheMode(WebSettings.LOAD_DEFAULT);settings.setSaveFormData(false);
        settings.setSupportMultipleWindows(false);settings.setJavaScriptCanOpenWindowsAutomatically(true);
        settings.setMediaPlaybackRequiresUserGesture(true);settings.setSafeBrowsingEnabled(true);
        CookieManager.getInstance().setAcceptCookie(true);CookieManager.getInstance().setAcceptThirdPartyCookies(browser,false);
        configureAutofill();
        browser.setWebChromeClient(new WebChromeClient() {
            @Override public boolean onConsoleMessage(ConsoleMessage message) {return true;}
            @Override public void onPermissionRequest(PermissionRequest request) {request.deny();}
            @Override public void onGeolocationPermissionsShowPrompt(String origin, android.webkit.GeolocationPermissions.Callback callback) {callback.invoke(origin,false,false);}
            @Override public boolean onShowFileChooser(WebView view,android.webkit.ValueCallback<android.net.Uri[]> callback,FileChooserParams params) {
                callback.onReceiveValue(null);if(automatic)interaction("请在学校页面完成验证。");return true;
            }
            @Override public boolean onJsAlert(WebView view,String url,String message,JsResult result) {
                if(!automatic)return super.onJsAlert(view,url,message,result);
                result.cancel();interaction("请在学校页面完成验证。");return true;
            }
            @Override public boolean onJsConfirm(WebView view,String url,String message,JsResult result) {
                if(!automatic)return super.onJsConfirm(view,url,message,result);
                result.cancel();interaction("请在学校页面完成验证。");return true;
            }
            @Override public boolean onJsPrompt(WebView view,String url,String message,String value,JsPromptResult result) {
                if(!automatic)return super.onJsPrompt(view,url,message,value,result);
                result.cancel();interaction("请在学校页面完成验证。");return true;
            }
        });
        browser.setWebViewClient(new WebViewClient() {
            @Override public void onPageStarted(WebView view,String url,android.graphics.Bitmap icon) {
                if(!session.current(attempt) || closed || terminal) {view.stopLoading();return;}
                autofill.navigate(url);if(!pageLoad.started(url))return;
                pageFailed=false;status("loading",automatic?"正在恢复学校连接…":"正在连接学校登录页…");scheduleSlowNotice();
            }
            @Override public void onPageCommitVisible(WebView view,String url) {
                if(!isActive() || terminal || pageFailed || !currentMainFrame(view,url) || !pageLoad.visible(url))return;
                status("loading","学校页面已响应，正在加载登录内容…");scheduleSlowNotice();
            }
            @Override public void onPageFinished(WebView view,String url) {
                if(!isActive() || terminal || pageFailed || !currentMainFrame(view,url) || !pageLoad.finished(url))return;
                cancelSlowNotice();
                status(automatic?"loading":"ready",automatic?"正在恢复学校连接…":"请在学校页面完成验证；保存账号仅在本机生效。");
                if(SchoolPolicy.isLanding(url) && session.land(attempt)) {
                    terminal=true;cancelTimers();pageLoad.pause();view.stopLoading();
                    status("loading","正在验证教务登录状态…");listener.landed();
                } else if(SchoolPolicy.allowedAutofillPage(url)) {
                    if(!autofillSupported) {interaction("自动填充暂不可用，请在学校页面完成登录。");return;}
                    try {
                        view.evaluateJavascript(SchoolAutofillScript.install(context,autofill.nonce(),autofill.remembering()),null);
                        Log.i("SchoolAutofill","stage=script result=dispatched");
                    }
                    catch(Exception ignored) {Log.i("SchoolAutofill","stage=script result=failed");interaction("自动填充暂不可用，请在学校页面完成登录。");}
                } else if(!automatic || !SchoolPolicy.allowedCookieUrl(url)) {
                    interaction("请在学校页面完成验证。");
                }
                // A school-owned intermediate page can finish before its JS SSO redirect.
                // Allow that redirect to settle within the existing bounded deadline.
            }
            @Override public void onReceivedSslError(WebView view,SslErrorHandler handler,SslError error) {
                handler.cancel();pageError(view,error.getUrl(),"学校网站安全连接校验失败，请稍后重试。");
            }
            @Override public void onReceivedError(WebView view,WebResourceRequest request,WebResourceError error) {
                if(request.isForMainFrame())pageError(view,request.getUrl().toString(),"学校登录页面加载失败，请检查网络后重试。");
            }
            @Override public void onReceivedHttpError(WebView view,WebResourceRequest request,WebResourceResponse response) {
                if(request.isForMainFrame() && response.getStatusCode()>=400)pageError(view,request.getUrl().toString(),"学校登录页面暂时不可用，请稍后重试。");
            }
            @Override public boolean onRenderProcessGone(WebView view,android.webkit.RenderProcessGoneDetail detail) {
                if(isActive()) {close();listener.unavailable();}return true;
            }
        });
        if(automatic) {
            // Detached WebViews still need a viewport for the school's DOM geometry checks.
            int width=Math.max(360,context.getResources().getDisplayMetrics().widthPixels);
            int height=Math.max(640,context.getResources().getDisplayMetrics().heightPixels);
            browser.measure(View.MeasureSpec.makeMeasureSpec(width,View.MeasureSpec.EXACTLY),View.MeasureSpec.makeMeasureSpec(height,View.MeasureSpec.EXACTLY));
            browser.layout(0,0,width,height);
        }
    }
    private void configureAutofill() {
        autofillSupported=WebViewFeature.isFeatureSupported(WebViewFeature.WEB_MESSAGE_LISTENER);
        if(!autofillSupported) {autofill.remember(false);Log.i("SchoolAutofill","stage=consent result=unsupported");return;}
        WebViewCompat.addWebMessageListener(browser,"xiaowoSchoolLogin",Collections.singleton("https://id.ustc.edu.cn"),
            (view,message,origin,isMainFrame,reply)->{
                if(!isActive() || terminal || view!=browser) {Log.i("SchoolAutofill","stage=callback result=context_rejected");return;}
                if(message.getData()==null || message.getData().length()>12000)return;
                try {
                    JSONObject payload=new JSONObject(message.getData());
                    String kind=payload.optString("kind");
                    if("capture".equals(kind))Log.i("SchoolAutofill","stage=capture result=received");
                    if(!autofill.accepts(origin.toString(),isMainFrame,view.getUrl(),payload.optString("nonce"))) {
                        if("capture".equals(kind))Log.i("SchoolAutofill","stage=capture result=context_rejected");
                        return;
                    }
                    switch(kind) {
                        case "capture":autofill.capture(payload.optString("username"),payload.optString("password"));break;
                        case "interaction":interaction("请在学校页面完成验证码或检查账号密码；本次不再自动提交。");break;
                        case "error":autofill.rejectSubmission();Log.i("SchoolAutofill","stage=candidate result=cleared_login_error");interaction("学校登录未通过，请检查账号密码；本次不再自动提交。");break;
                        case "ready":
                            Log.i("SchoolAutofill","stage=ready result=received");
                            if(savedAccount!=null && autofill.offer(savedAccount.studentId)) {
                                JSONObject fill=new JSONObject();fill.put("kind","fill");fill.put("nonce",autofill.nonce());
                                fill.put("username",savedAccount.username);fill.put("password",savedAccount.password);
                                boolean submit=autofill.automatic();fill.put("submit",submit);
                                if(submit)submitted=true; // Mark before crossing threads, including a lost JS acknowledgement.
                                reply.postMessage(fill.toString());
                            } else if(automatic)interaction("请在学校页面完成登录。");
                            break;
                        case "submitted":submitted=true;status("loading","已填入本机保存的账号，正在连接学校…");break;
                        default:break;
                    }
                } catch(Exception ignored) {interaction("自动填充暂不可用，请在学校页面完成登录。");}
            });
    }
    private boolean currentMainFrame(WebView view,String url) {return url!=null && url.equals(view.getUrl()) && pageLoad.syncCurrentMainFrame(url);}
    private void pageError(WebView view,String url,String message) {
        if(!isActive() || terminal || !pageLoad.failedCurrentMainFrame(url,view.getUrl()))return;
        pageFailed=true;importFailure=false;unavailable(message);
    }
    private void interaction(String message) {
        if(!isActive() || terminal)return;
        autofill.stopAutomatic();cancelTimers();status("ready",message);
        if(automatic) {terminal=true;listener.interactionRequired();}
        else browser.setVisibility(View.VISIBLE);
    }
    private void unavailable(String message) {
        if(!isActive() || terminal)return;
        autofill.stopAutomatic();cancelTimers();status("error",message);
        if(automatic) {terminal=true;listener.unavailable();}
        else browser.setVisibility(View.VISIBLE);
    }
    private void status(String state,String message) {if(isActive())listener.status(state,message);}
    private void scheduleSlowNotice() {
        cancelSlowNotice();if(automatic)return;
        long generation=pageLoad.generation();
        slowNotice=()->{if(isActive() && pageLoad.isSlow(generation))status("slow","学校页面加载较慢，可以继续等待或重新加载。");};
        main.postDelayed(slowNotice,15000);
    }
    private void cancelSlowNotice() {if(slowNotice!=null)main.removeCallbacks(slowNotice);slowNotice=null;}
    private void cancelTimers() {cancelSlowNotice();if(deadline!=null)main.removeCallbacks(deadline);deadline=null;}
    void close() {
        if(closed)return;
        closed=true;session.end();autofill.close();savedAccount=null;pageLoad.close();cancelTimers();
        main.removeCallbacksAndMessages(null);
        if(browser!=null) {
            WebView doomed=browser;browser=null;
            try {CookieManager.getInstance().flush();}catch(Exception ignored){}
            doomed.stopLoading();doomed.setWebViewClient(new WebViewClient());doomed.setWebChromeClient(null);
            doomed.getSettings().setJavaScriptEnabled(false);
            if(doomed.getParent() instanceof ViewGroup)((ViewGroup)doomed.getParent()).removeView(doomed);
            doomed.removeAllViews();doomed.destroy();
        }
    }
}
