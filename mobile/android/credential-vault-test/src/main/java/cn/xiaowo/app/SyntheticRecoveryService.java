package cn.xiaowo.app;

import android.app.Service;
import android.content.Intent;
import android.graphics.Bitmap;
import android.net.Uri;
import android.net.http.SslError;
import android.os.Bundle;
import android.os.Handler;
import android.os.IBinder;
import android.os.Looper;
import android.os.Message;
import android.os.Messenger;
import android.os.Process;
import android.webkit.CookieManager;
import android.webkit.RenderProcessGoneDetail;
import android.webkit.SslErrorHandler;
import android.webkit.WebResourceError;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import java.io.ByteArrayInputStream;
import java.nio.charset.StandardCharsets;
import java.util.Collections;
import org.json.JSONObject;

/** Runs the production session with only HTTP transport replaced by offline fixtures. */
public final class SyntheticRecoveryService extends Service {
    private static final String LOGIN = "https://id.ustc.edu.cn/cas/login";
    private final Handler main = new Handler(Looper.getMainLooper());
    private final Messenger endpoint = new Messenger(new Handler(Looper.getMainLooper(), this::receive));
    private Messenger reply;
    private SchoolBrowserSession session;
    private Bundle observed;
    private String mode;
    private boolean completed;
    private final Runnable deadline = () -> finish("fixture_timeout");

    @Override public IBinder onBind(Intent intent) { return endpoint.getBinder(); }
    private boolean receive(Message message) {
        if (message.sendingUid != Process.myUid() || message.replyTo == null) return true;
        if (!"cn.xiaowo.vaulttest".equals(getPackageName())) throw new SecurityException("SYNTHETIC_PACKAGE_REQUIRED");
        closeBrowser(); reply = message.replyTo; mode = message.getData().getString("mode", "form");
        completed = false; observed = new Bundle();
        try {
            SchoolCredentialVault vault = new SchoolCredentialVault(this);
            vault.forget();
            if (!mode.equals("sso-no-account") && !mode.equals("no-account") && !mode.startsWith("manual-first-save"))
                vault.save(SyntheticVaultService.ACCOUNT, SyntheticVaultService.ACCOUNT, SyntheticVaultService.PASSWORD);
            observed.putBoolean("vaultInitiallyEnabled", vault.enabled());
            String expected = mode.equals("other-owner") ? "SA20999999" : SyntheticVaultService.ACCOUNT;
            session = new SchoolBrowserSession(getApplicationContext(), !mode.startsWith("manual"), !mode.equals("manual-fill-only"), expected, new SchoolBrowserSession.Listener() {
                @Override public void status(String state, String message) { if (state.equals("success")) observed.putBoolean("statusAccepted", true); }
                @Override public void landed() {
                    observed.putBoolean("landedActive", session != null && session.isActive() && session.view() != null);
                    java.util.Map<String, String> cookies = SchoolPolicy.cookies("https://jw.ustc.edu.cn/",
                        CookieManager.getInstance().getCookie("https://jw.ustc.edu.cn/"), session.isActive());
                    observed.putBoolean("syntheticCookieAvailable", "SYNTHETIC_JW_ONLY".equals(cookies.get("SESSION")) && !cookies.containsKey("unrelated"));
                    // This simulates only the post-verification native status call, never a real identity check.
                    observed.putString("saveResult", session.showStatus("success", "合成身份验证结果", SyntheticVaultService.ACCOUNT));
                    observed.putBoolean("activeAfterStatus", session.isActive());
                    if (mode.startsWith("manual-first-save")) {
                        try {
                            SchoolCredentialVault savedVault = new SchoolCredentialVault(SyntheticRecoveryService.this);
                            observed.putBoolean("vaultSaved", savedVault.enabled());
                            SchoolCredentialVault.Saved saved = savedVault.get();
                            observed.putBoolean("vaultMatches", saved != null
                                && SyntheticVaultService.ACCOUNT.equals(saved.studentId)
                                && SyntheticVaultService.ACCOUNT.equals(saved.username)
                                && SyntheticVaultService.PASSWORD.equals(saved.password));
                        } catch (Exception error) { observed.putString("failure", "SYNTHETIC_VAULT_OBSERVATION_FAILED"); }
                    }
                    finish("landed");
                }
                @Override public void interactionRequired() { finish("interaction_required"); }
                @Override public void unavailable() { finish("unavailable"); }
            });
            WebView browser = session.view();
            if (mode.startsWith("manual")) {
                // This fixture has no window, so supply the viewport a visible manual Activity owns.
                browser.measure(android.view.View.MeasureSpec.makeMeasureSpec(1080, android.view.View.MeasureSpec.EXACTLY),
                    android.view.View.MeasureSpec.makeMeasureSpec(1920, android.view.View.MeasureSpec.EXACTLY));
                browser.layout(0, 0, 1080, 1920);
            }
            observed.putString("provider", WebView.getCurrentWebViewPackage().packageName);
            observed.putBoolean("detached", browser.getParent() == null && browser.getWindowToken() == null);
            // No INTERNET permission; blockNetworkLoads is a second independent network barrier.
            browser.getSettings().setBlockNetworkLoads(true);
            WebViewClient production = browser.getWebViewClient();
            browser.setWebViewClient(new WebViewClient() {
                @Override public WebResourceResponse shouldInterceptRequest(WebView view, WebResourceRequest request) {
                    Uri url = request.getUrl();
                    if ("id.ustc.edu.cn".equals(url.getHost()) && "/cas/login".equals(url.getPath())) return html(page());
                    if ("jw.ustc.edu.cn".equals(url.getHost())) return html("<!doctype html><html><body>synthetic landing<script>document.cookie='SESSION=SYNTHETIC_JW_ONLY; Path=/; Secure';document.cookie='unrelated=SYNTHETIC_IGNORED; Path=/; Secure';</script></body></html>");
                    return new WebResourceResponse("text/plain", "UTF-8", 403, "Offline fixture", Collections.emptyMap(), new ByteArrayInputStream(new byte[0]));
                }
                @Override public void onPageStarted(WebView view, String url, Bitmap icon) { production.onPageStarted(view, url, icon); }
                @Override public void onPageCommitVisible(WebView view, String url) {
                    if (url.startsWith(LOGIN)) observed.putBoolean("loginCommitVisibleObserved", true);
                    production.onPageCommitVisible(view, url);
                }
                @Override public void onPageFinished(WebView view, String url) {
                    if (mode.equals("manual-first-save-before-finish") && url.startsWith(LOGIN)) {
                        if (observed.getBoolean("loginFinishWithheld")) return;
                        // Keep the real start/commit callbacks and bridge; withhold only finish until
                        // after a manual click, modelling an interactive page with loading resources.
                        observed.putBoolean("loginFinishWithheld", true);
                        submitFirstManualBeforeFinish(view, () -> {
                            if (!completed && session != null) production.onPageFinished(view, url);
                        });
                        return;
                    }
                    if (url.startsWith("https://jw.ustc.edu.cn/")) {
                        Uri landed = Uri.parse(url);
                        observed.putBoolean("geometry", "1".equals(landed.getQueryParameter("geometry")));
                        observed.putBoolean("matching", "1".equals(landed.getQueryParameter("matching")));
                        observed.putInt("submissions", "1".equals(landed.getQueryParameter("submissions")) ? 1 : 0);
                        observed.putBoolean("filledWhileDisabled", "1".equals(landed.getQueryParameter("filledWhileDisabled")));
                    }
                    production.onPageFinished(view, url);
                    if (mode.equals("manual-fill-only") && url.startsWith(LOGIN)) observeManual(view);
                    if (mode.equals("manual-first-save") && url.startsWith(LOGIN)) submitFirstManual(view);
                }
                @Override public void onReceivedSslError(WebView view, SslErrorHandler handler, SslError error) { production.onReceivedSslError(view, handler, error); }
                @Override public void onReceivedError(WebView view, WebResourceRequest request, WebResourceError error) { production.onReceivedError(view, request, error); }
                @Override public void onReceivedHttpError(WebView view, WebResourceRequest request, WebResourceResponse response) { production.onReceivedHttpError(view, request, response); }
                @Override public boolean onRenderProcessGone(WebView view, RenderProcessGoneDetail detail) { return production.onRenderProcessGone(view, detail); }
                @Override public boolean shouldOverrideUrlLoading(WebView view, WebResourceRequest request) { return production.shouldOverrideUrlLoading(view, request); }
            });
            if (mode.equals("cancel-late")) {
                session.start();session.close();
                // Provider callbacks queued before cancellation must never revive a closed attempt.
                production.onPageFinished(browser, "https://jw.ustc.edu.cn/synthetic-landing");
                production.onPageCommitVisible(browser, "https://jw.ustc.edu.cn/synthetic-landing");
                production.onRenderProcessGone(browser, null);
                main.post(() -> finish("cancelled"));
                return true;
            }
            main.postDelayed(deadline, 25000);
            CookieManager.getInstance().setCookie(LOGIN, "SYNTHETIC_SSO=" + (mode.startsWith("sso") ? "1" : "0") + "; Path=/; Secure", accepted -> {
                if (!completed && session != null) session.start();
            });
        } catch (Exception error) { observed.putString("failure", error.getClass().getSimpleName()); finish("setup_error"); }
        return true;
    }
    private void observeManual(WebView browser) {
        // Read only synthetic fields; wait for the actual asynchronous native fill reply.
        browser.evaluateJavascript("JSON.stringify({filled:document.querySelector('input[type=password]').value==="
            + JSONObject.quote(SyntheticVaultService.PASSWORD) + "&&document.getElementById('nameInput').value==="
            + JSONObject.quote(SyntheticVaultService.ACCOUNT) + ",submissions:window.submitTotal})", value -> {
                if (completed) return;
                try {
                    JSONObject state = new JSONObject((String) new org.json.JSONTokener(value).nextValue());
                    if (!state.getBoolean("filled")) {main.postDelayed(() -> {if (!completed) observeManual(browser);}, 50);return;}
                    observed.putBoolean("matching", true); observed.putInt("submissions", state.getInt("submissions"));finish("manual_ready");
                } catch (Exception error) {finish("manual_observation_failed");}
            });
    }
    private void submitFirstManual(WebView browser) {
        browser.evaluateJavascript("!!window.__xiaowoSchoolAutofill", installed -> {
            if (completed || session == null) return;
            if (!"true".equals(installed)) { main.postDelayed(() -> { if (!completed) submitFirstManual(browser); }, 25); return; }
            session.setRemember(true);
            browser.evaluateJavascript("document.getElementById('nameInput').value=" + JSONObject.quote(SyntheticVaultService.ACCOUNT)
                + ";document.querySelector('input[type=password]').value=" + JSONObject.quote(SyntheticVaultService.PASSWORD)
                + ";document.getElementById('submitBtn').click();", null);
        });
    }
    private void submitFirstManualBeforeFinish(WebView browser, Runnable finishCallback) {
        browser.evaluateJavascript("JSON.stringify({installed:!!window.__xiaowoSchoolAutofill,visible:"
            + "document.getElementById('nameInput').getClientRects().length>0&&"
            + "document.querySelector('input[type=password]').getClientRects().length>0&&"
            + "document.getElementById('submitBtn').getClientRects().length>0})", value -> {
            if (completed || session == null) return;
            try {
                JSONObject state = new JSONObject((String) new org.json.JSONTokener(value).nextValue());
                observed.putBoolean("autofillInstalledBeforeSubmit", state.getBoolean("installed"));
                observed.putBoolean("formVisibleBeforeSubmit", state.getBoolean("visible"));
            } catch (Exception error) { finish("manual_observation_failed"); return; }
            session.setRemember(true);
            browser.evaluateJavascript("document.getElementById('nameInput').value=" + JSONObject.quote(SyntheticVaultService.ACCOUNT)
                + ";document.querySelector('input[type=password]').value=" + JSONObject.quote(SyntheticVaultService.PASSWORD)
                + ";document.getElementById('submitBtn').click();", ignored -> finishCallback.run());
        });
    }
    private String page() {
        if (mode.startsWith("sso")) return "<!doctype html><html><body><script>if(document.cookie.includes('SYNTHETIC_SSO=1')) location.href='https://jw.ustc.edu.cn/synthetic-landing';</script></body></html>";
        if (mode.equals("js-dialog")) return "<!doctype html><html><body><script>alert('Synthetic school verification');</script></body></html>";
        String challenge = mode.equals("challenge") ? "<input id='smsCode' placeholder='短信验证码'>" : "";
        String action;
        if (mode.equals("password-error")) action = "const error=document.createElement('div');error.id='login-error-msg';error.textContent='合成密码错误';document.body.appendChild(error);";
        else if (mode.equals("post-submit-challenge")) action = "const challenge=document.createElement('input');challenge.id='smsCode';challenge.placeholder='短信验证码';document.body.appendChild(challenge);";
        else action = "location.href='https://jw.ustc.edu.cn/synthetic-landing?geometry='+(geometry?1:0)+'&matching='+(matching?1:0)+'&submissions='+window.submitTotal+'&filledWhileDisabled='+(window.filledWhileDisabled?1:0);";
        String delayButton = mode.equals("delayed-button")
            ? "const button=document.getElementById('submitBtn');button.disabled=true;document.querySelector('input[type=password]').addEventListener('input',()=>{window.filledWhileDisabled=button.disabled;setTimeout(()=>button.disabled=false,100);},{once:true});" : "";
        return "<!doctype html><html><body><form id='fm1' action='/cas/login'><input id='nameInput'><input type='password'>" + challenge
            + "<button id='submitBtn' type='button'>登录</button></form><script>window.submitTotal=0;document.getElementById('submitBtn').onclick=()=>{window.submitTotal++;const u=document.getElementById('nameInput'),p=document.querySelector('input[type=password]');"
            + "const geometry=u.getClientRects().length>0&&p.getClientRects().length>0;"
            + "const matching=u.value===" + JSONObject.quote(SyntheticVaultService.ACCOUNT) + "&&p.value===" + JSONObject.quote(SyntheticVaultService.PASSWORD) + ";"
            + action + "};" + delayButton + "</script></body></html>";
    }
    private WebResourceResponse html(String body) { return new WebResourceResponse("text/html", "UTF-8", new ByteArrayInputStream(body.getBytes(StandardCharsets.UTF_8))); }
    private void finish(String outcome) {
        if (completed || observed == null) return;
        completed = true; observed.putString("outcome", outcome);
        observed.putBoolean("passwordSubmitted", session != null && session.passwordSubmitted());
        closeBrowser();
        Message result = Message.obtain(); result.setData(observed);
        try { reply.send(result); } catch (Exception ignored) {}
    }
    private void closeBrowser() {
        main.removeCallbacksAndMessages(null);
        if (session != null) {
            session.close();
            if (observed != null) observed.putBoolean("closed", !session.isActive() && session.view() == null);
            session = null;
        }
    }
    @Override public void onDestroy() { closeBrowser(); super.onDestroy(); }
}
