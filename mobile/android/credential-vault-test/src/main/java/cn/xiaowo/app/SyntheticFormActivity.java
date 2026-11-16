package cn.xiaowo.app;

import android.app.Activity;
import android.os.Bundle;
import android.webkit.WebResourceRequest;
import android.webkit.WebResourceResponse;
import android.webkit.WebView;
import android.webkit.WebViewClient;
import androidx.webkit.WebViewCompat;
import androidx.webkit.WebViewFeature;
import androidx.webkit.JavaScriptReplyProxy;
import java.io.ByteArrayInputStream;
import java.nio.charset.StandardCharsets;
import java.util.Collections;
import java.util.concurrent.CountDownLatch;
import org.json.JSONObject;

/** Offline fixture for the production script and message policy; never contacts a real school page. */
public final class SyntheticFormActivity extends Activity {
    static final String LOGIN = "https://id.ustc.edu.cn/cas/login";
    final CountDownLatch installed = new CountDownLatch(1), event = new CountDownLatch(1), rejected = new CountDownLatch(1),
        ready = new CountDownLatch(1), replyObserved = new CountDownLatch(1), firstError = new CountDownLatch(1), secondError = new CountDownLatch(1);
    WebView webView;
    SchoolAutofillState flow;
    volatile int readyCount, captureCount, submitCount, interactionCount, rejectedCount, errorCount;
    volatile boolean credentialsMatch, bridgeSupported;
    volatile String failure;
    JavaScriptReplyProxy readyReply;
    private String mode, nonce;

    @Override public void onCreate(Bundle saved) {
        super.onCreate(saved);
        mode = getIntent().getStringExtra("mode");
        if (mode == null) mode = "automatic";
        boolean remember = !"no-consent".equals(mode);
        flow = new SchoolAutofillState(true, remember, SyntheticVaultService.ACCOUNT);
        webView = new WebView(this);
        webView.getSettings().setJavaScriptEnabled(true);
        webView.getSettings().setAllowFileAccess(false);
        webView.getSettings().setAllowContentAccess(false);
        webView.getSettings().setBlockNetworkLoads(true);
        setContentView(webView);
        if ("invisible".equals(mode)) webView.setVisibility(android.view.View.INVISIBLE);
        bridgeSupported = WebViewFeature.isFeatureSupported(WebViewFeature.WEB_MESSAGE_LISTENER);
        if (bridgeSupported) WebViewCompat.addWebMessageListener(webView, "xiaowoSchoolLogin",
            Collections.singleton("https://id.ustc.edu.cn"), (view, message, origin, mainFrame, reply) -> {
                try {
                    JSONObject data = new JSONObject(message.getData());
                    if (!flow.accepts(origin.toString(), mainFrame, view.getUrl(), data.optString("nonce"))) {
                        rejectedCount++; rejected.countDown(); return;
                    }
                    switch (data.optString("kind")) {
                        case "ready":
                            readyCount++; readyReply = reply; ready.countDown();
                            if (!"manual".equals(mode)) {
                                reply.postMessage(fill()); reply.postMessage(fill()); // The page must consume only once.
                            }
                            break;
                        case "capture":
                            captureCount++;
                            credentialsMatch = SyntheticVaultService.ACCOUNT.equals(data.optString("username"))
                                && SyntheticVaultService.PASSWORD.equals(data.optString("password"));
                            flow.capture(data.optString("username"), data.optString("password"));
                            break;
                        case "submitted": submitCount++; event.countDown(); break;
                        case "interaction": interactionCount++; flow.stopAutomatic(); event.countDown(); break;
                        case "error":
                            flow.rejectSubmission(); errorCount++; firstError.countDown();
                            if (errorCount >= 2) secondError.countDown();
                            event.countDown(); break;
                        case "test-reply-observed": replyObserved.countDown(); break;
                    }
                } catch (Exception error) { failure = "SYNTHETIC_BRIDGE_FAILED"; event.countDown(); }
            });
        webView.setWebViewClient(new WebViewClient() {
            @Override public WebResourceResponse shouldInterceptRequest(WebView view, WebResourceRequest request) {
                String path = request.getUrl().getPath();
                if ("/cas/login".equals(path)) return html(form());
                if ("/iframe-probe".equals(path)) return html("<!doctype html><html><body>synthetic frame</body></html>");
                return new WebResourceResponse("text/plain", "UTF-8", 403, "Offline fixture", Collections.emptyMap(), new ByteArrayInputStream(new byte[0]));
            }
            @Override public void onPageFinished(WebView view, String url) {
                if (!url.equals(view.getUrl())) return;
                try {
                    nonce = flow.navigate(url);
                    view.evaluateJavascript(SchoolAutofillScript.install(SyntheticFormActivity.this, nonce, remember), ignored -> installed.countDown());
                } catch (Exception error) { failure = "SYNTHETIC_INSTALL_FAILED"; installed.countDown(); }
            }
        });
        webView.loadUrl("foreign".equals(mode) ? "https://example.invalid/cas/login" : LOGIN);
    }

    private WebResourceResponse html(String body) {
        return new WebResourceResponse("text/html", "UTF-8", new ByteArrayInputStream(body.getBytes(StandardCharsets.UTF_8)));
    }
    String fill() throws Exception {
        return new JSONObject().put("kind", "fill").put("nonce", nonce)
            .put("username", SyntheticVaultService.ACCOUNT).put("password", SyntheticVaultService.PASSWORD)
            .put("submit", true).toString();
    }
    private String form() {
        String challenge = "challenge".equals(mode) ? "<input id='smsCode' placeholder='短信验证码'>" : "";
        String buttonType = "js-button".equals(mode) ? "button" : "submit";
        String jsButton = "js-button".equals(mode) ? "document.getElementById('submitBtn').onclick=()=>{window.submitTotal++;};" : "";
        return "<!doctype html><html><body><form id='fm1' action='/cas/login'><input id='nameInput'><input type='password'>"
            + challenge + "<button id='submitBtn' type='" + buttonType + "'>登录</button><button id='smsVerifyBtn' type='button'>短信验证</button></form><iframe src='/iframe-probe'></iframe>"
            + "<script>window.submitTotal=0;document.querySelector('form').addEventListener('submit',e=>{e.preventDefault();window.submitTotal++;});"
            + jsButton + "</script></body></html>";
    }
    @Override protected void onDestroy() { flow.close(); if (webView != null) { webView.stopLoading(); webView.destroy(); } super.onDestroy(); }
}
