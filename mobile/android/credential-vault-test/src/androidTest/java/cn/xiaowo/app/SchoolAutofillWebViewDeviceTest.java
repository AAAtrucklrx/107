package cn.xiaowo.app;

import static org.junit.Assert.*;
import android.content.Context;
import android.content.Intent;
import androidx.test.core.app.ActivityScenario;
import androidx.test.platform.app.InstrumentationRegistry;
import androidx.test.ext.junit.runners.AndroidJUnit4;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicReference;
import org.junit.Test;
import org.junit.runner.RunWith;

@RunWith(AndroidJUnit4.class)
public class SchoolAutofillWebViewDeviceTest {
    @Test public void actualBridgeFillsCapturesAndSubmitsOnlyOnce() throws Exception {
        try (ActivityScenario<SyntheticFormActivity> scenario = launch("automatic")) {
            SyntheticFormActivity activity = installed(scenario);
            assertTrue(activity.event.await(15, TimeUnit.SECONDS));
            assertNull(activity.failure); assertTrue(activity.credentialsMatch);
            assertEquals(1, activity.readyCount); assertEquals(1, activity.submitCount);
            assertEquals("1", evaluate(scenario, "window.submitTotal"));
            scenario.onActivity(a -> {
                SchoolAutofillState.Candidate candidate = a.flow.verified(SyntheticVaultService.ACCOUNT);
                assertNotNull(candidate); assertEquals(SyntheticVaultService.PASSWORD, candidate.password);
                try { a.webView.evaluateJavascript(SchoolAutofillScript.install(a, a.flow.nonce(), true), null); }
                catch (Exception error) { throw new AssertionError(error); }
            });
            assertEquals("1", evaluate(scenario, "window.submitTotal"));
            assertEquals(1, activity.submitCount);
        }
    }
    @Test public void challengeLeavesSubmissionToTheUser() throws Exception {
        try (ActivityScenario<SyntheticFormActivity> scenario = launch("challenge")) {
            SyntheticFormActivity activity = installed(scenario);
            assertTrue(activity.event.await(15, TimeUnit.SECONDS));
            assertEquals(1, activity.interactionCount); assertEquals(0, activity.submitCount); assertEquals(0, activity.captureCount);
            assertEquals("0", evaluate(scenario, "window.submitTotal"));
            assertEquals("\"\"", evaluate(scenario, "document.querySelector('input[type=password]').value"));
        }
    }
    @Test public void unconsentedFormNeverSendsPasswordCapture() throws Exception {
        try (ActivityScenario<SyntheticFormActivity> scenario = launch("no-consent")) {
            SyntheticFormActivity activity = installed(scenario);
            assertTrue(activity.ready.await(10, TimeUnit.SECONDS));
            assertEquals("0", evaluate(scenario, "window.submitTotal"));
            evaluate(scenario, "document.getElementById('nameInput').value='PB20999999';document.querySelector('input[type=password]').value='SYNTHETIC_NO_CONSENT_ONLY';document.getElementById('submitBtn').click();window.xiaowoSchoolLogin.postMessage(JSON.stringify({kind:'test-reply-observed',nonce:window.__xiaowoSchoolAutofill.nonce}))");
            assertTrue(activity.replyObserved.await(10, TimeUnit.SECONDS));
            assertEquals("1", evaluate(scenario, "window.submitTotal")); assertEquals(0, activity.captureCount); assertEquals(0, activity.submitCount);
            scenario.onActivity(a -> assertNull(a.flow.verified(SyntheticVaultService.ACCOUNT)));
        }
    }
    @Test public void foreignOriginReceivesNeitherBridgeNorScriptState() throws Exception {
        try (ActivityScenario<SyntheticFormActivity> scenario = launch("foreign")) {
            SyntheticFormActivity activity = installed(scenario);
            assertEquals("\"undefined\"", evaluate(scenario, "typeof window.xiaowoSchoolLogin"));
            assertEquals("\"undefined\"", evaluate(scenario, "typeof window.__xiaowoSchoolAutofill"));
            assertEquals(0, activity.captureCount); assertEquals(0, activity.submitCount);
        }
    }
    @Test public void sameOriginIframeCannotSupplyCredentials() throws Exception {
        try (ActivityScenario<SyntheticFormActivity> scenario = launch("manual")) {
            SyntheticFormActivity activity = installed(scenario);
            evaluate(scenario, "document.querySelector('iframe').contentWindow.xiaowoSchoolLogin.postMessage(JSON.stringify({kind:'capture',nonce:window.__xiaowoSchoolAutofill.nonce,username:'PB20999999',password:'SYNTHETIC_IFRAME_ONLY'}))");
            assertTrue(activity.rejected.await(10, TimeUnit.SECONDS));
            assertEquals(1, activity.rejectedCount); assertEquals(0, activity.captureCount);
            scenario.onActivity(a -> assertNull(a.flow.verified(SyntheticVaultService.ACCOUNT)));
        }
    }
    @Test public void revokedConsentRejectsAlreadyPendingFillReply() throws Exception {
        try (ActivityScenario<SyntheticFormActivity> scenario = launch("manual")) {
            SyntheticFormActivity activity = installed(scenario);
            assertTrue(activity.ready.await(10, TimeUnit.SECONDS));
            // A second listener confirms WebView delivered the queued reply before we assert it was ignored.
            evaluate(scenario, "window.xiaowoSchoolLogin.addEventListener('message',()=>window.xiaowoSchoolLogin.postMessage(JSON.stringify({kind:'test-reply-observed',nonce:window.__xiaowoSchoolAutofill.nonce})))");
            CountDownLatch revoked = new CountDownLatch(1);
            scenario.onActivity(a -> {
                a.flow.remember(false);
                a.webView.evaluateJavascript(SchoolAutofillScript.remember(a.flow.nonce(), false), ignored -> {
                    try { a.readyReply.postMessage(a.fill()); } catch (Exception error) { throw new AssertionError(error); }
                    revoked.countDown();
                });
            });
            assertTrue(revoked.await(10, TimeUnit.SECONDS)); assertTrue(activity.replyObserved.await(10, TimeUnit.SECONDS));
            assertEquals("0", evaluate(scenario, "window.submitTotal"));
            assertEquals("\"\"", evaluate(scenario, "document.querySelector('input[type=password]').value"));
            assertEquals(0, activity.captureCount); assertEquals(0, activity.submitCount);
        }
    }
    @Test public void javascriptLoginButtonCapturesWithoutNativeFormSubmit() throws Exception {
        try (ActivityScenario<SyntheticFormActivity> scenario = launch("js-button")) {
            SyntheticFormActivity activity = installed(scenario);
            assertTrue(activity.event.await(15, TimeUnit.SECONDS));
            assertEquals("1", evaluate(scenario, "window.submitTotal"));
            assertTrue(activity.credentialsMatch); assertTrue(activity.captureCount > 0);
            scenario.onActivity(a -> assertNotNull(a.flow.verified(SyntheticVaultService.ACCOUNT)));
        }
    }
    @Test public void smsButtonDoesNotCapturePasswordFields() throws Exception {
        try (ActivityScenario<SyntheticFormActivity> scenario = launch("manual")) {
            SyntheticFormActivity activity = installed(scenario);
            assertTrue(activity.ready.await(10, TimeUnit.SECONDS));
            evaluate(scenario, "document.getElementById('nameInput').value='PB20999999';document.querySelector('input[type=password]').value='SYNTHETIC_SMS_BUTTON_ONLY';document.getElementById('smsVerifyBtn').click();window.xiaowoSchoolLogin.postMessage(JSON.stringify({kind:'test-reply-observed',nonce:window.__xiaowoSchoolAutofill.nonce}))");
            assertTrue(activity.replyObserved.await(10, TimeUnit.SECONDS));
            assertEquals(0, activity.captureCount); assertEquals(0, activity.submitCount);
            scenario.onActivity(a -> assertNull(a.flow.verified(SyntheticVaultService.ACCOUNT)));
        }
    }
    @Test public void invisibleNativeWebViewStillCompletesAutomaticFormSubmission() throws Exception {
        try (ActivityScenario<SyntheticFormActivity> scenario = launch("invisible")) {
            SyntheticFormActivity activity = installed(scenario);
            assertTrue("Hidden native WebView must still run the actual DOM/bridge", activity.event.await(15, TimeUnit.SECONDS));
            assertEquals("1", evaluate(scenario, "window.submitTotal")); assertTrue(activity.credentialsMatch);
            assertEquals(1, activity.submitCount);
        }
    }
    @Test public void repeatedSameLoginErrorClearsEverySubmittedCandidate() throws Exception {
        try (ActivityScenario<SyntheticFormActivity> scenario = launch("manual")) {
            SyntheticFormActivity activity = installed(scenario);
            assertTrue(activity.ready.await(10, TimeUnit.SECONDS));
            evaluate(scenario, "document.getElementById('nameInput').value='PB20999999';document.querySelector('input[type=password]').value='SYNTHETIC_WRONG_ONLY';document.getElementById('submitBtn').click();const err=document.createElement('div');err.id='login-error-msg';err.textContent='合成密码错误';document.body.appendChild(err)");
            assertTrue(activity.firstError.await(10, TimeUnit.SECONDS));
            assertTrue(activity.captureCount > 0);
            scenario.onActivity(a -> assertNull(a.flow.verified(SyntheticVaultService.ACCOUNT)));
            int firstCaptures = activity.captureCount;
            evaluate(scenario, "document.getElementById('submitBtn').click()");
            assertTrue(activity.secondError.await(10, TimeUnit.SECONDS));
            assertTrue(activity.captureCount > firstCaptures);
            scenario.onActivity(a -> assertNull(a.flow.verified(SyntheticVaultService.ACCOUNT)));
        }
    }
    private ActivityScenario<SyntheticFormActivity> launch(String mode) {
        Context context = InstrumentationRegistry.getInstrumentation().getTargetContext();
        assertEquals("cn.xiaowo.vaulttest", context.getPackageName());
        return ActivityScenario.launch(new Intent(context, SyntheticFormActivity.class).putExtra("mode", mode));
    }
    private SyntheticFormActivity installed(ActivityScenario<SyntheticFormActivity> scenario) throws Exception {
        AtomicReference<SyntheticFormActivity> activity = new AtomicReference<>(); scenario.onActivity(activity::set);
        assertTrue(activity.get().installed.await(20, TimeUnit.SECONDS)); assertNull(activity.get().failure);
        assertTrue("Device must exercise the actual supported WebMessage bridge", activity.get().bridgeSupported);
        return activity.get();
    }
    private String evaluate(ActivityScenario<SyntheticFormActivity> scenario, String script) throws Exception {
        CountDownLatch done = new CountDownLatch(1); AtomicReference<String> result = new AtomicReference<>();
        scenario.onActivity(a -> a.webView.evaluateJavascript(script, value -> { result.set(value); done.countDown(); }));
        assertTrue(done.await(10, TimeUnit.SECONDS)); return result.get();
    }
}
