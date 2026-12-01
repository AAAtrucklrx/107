package cn.xiaowo.app;

import static org.junit.Assert.*;
import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import android.content.ServiceConnection;
import android.content.pm.PackageManager;
import android.os.Bundle;
import android.os.Handler;
import android.os.IBinder;
import android.os.Looper;
import android.os.Message;
import android.os.Messenger;
import androidx.test.platform.app.InstrumentationRegistry;
import androidx.test.ext.junit.runners.AndroidJUnit4;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicReference;
import org.junit.Test;
import org.junit.runner.RunWith;

@RunWith(AndroidJUnit4.class)
public class SchoolRecoveryWebViewDeviceTest {
    @Test public void enabledRecoveryReusesSyntheticSchoolStateWithoutSubmittingPassword() throws Exception {
        Bundle result = run("sso");
        assertEquals(result.toString(), "landed", result.getString("outcome"));
        assertTrue("A landing must retain the session for the backend identity exchange", result.getBoolean("landedActive"));
        assertTrue(result.getBoolean("syntheticCookieAvailable"));
        assertTrue(result.getBoolean("statusAccepted"));
        assertTrue(result.getBoolean("activeAfterStatus"));
        assertEquals(0, result.getInt("submissions"));
        assertFalse(result.getBoolean("passwordSubmitted"));
    }
    @Test public void savedSchoolCookiesWithoutAutoLoginConsentReconnectWithoutPassword() throws Exception {
        Bundle result = run("sso-no-account");
        assertEquals(result.toString(), "landed", result.getString("outcome"));
        assertTrue(result.getBoolean("landedActive"));
        assertEquals(0, result.getInt("submissions"));
        assertFalse(result.getBoolean("passwordSubmitted"));
    }
    @Test public void cancelledSessionRejectsLateLandingAndRendererCallbacks() throws Exception {
        Bundle result = run("cancel-late");
        assertEquals(result.toString(), "cancelled", result.getString("outcome"));
        assertFalse(result.getBoolean("landedActive"));
        assertFalse(result.getBoolean("passwordSubmitted"));
    }
    @Test public void detachedServiceBrowserUsesRealDomBridgeAndJavascriptLoginButton() throws Exception {
        Bundle result = run("form");
        assertEquals(result.toString(), "landed", result.getString("outcome"));
        assertTrue("DOM geometry must remain usable without a window", result.getBoolean("geometry"));
        assertTrue("The actual script must fill both synthetic fields", result.getBoolean("matching"));
        assertEquals(1, result.getInt("submissions"));
        assertTrue(result.getBoolean("passwordSubmitted"));
    }
    @Test public void realWebViewFillsWhileButtonDisabledAndSubmitsOnlyAfterEnabled() throws Exception {
        Bundle result = run("delayed-button");
        assertEquals(result.toString(), "landed", result.getString("outcome"));
        assertTrue("Filling must precede submit readiness", result.getBoolean("filledWhileDisabled"));
        assertTrue(result.getBoolean("matching"));
        assertEquals(1, result.getInt("submissions"));
    }
    @Test public void detachedServiceBrowserStopsAtChallengeWithoutSubmitting() throws Exception {
        Bundle result = run("challenge");
        assertEquals(result.toString(), "interaction_required", result.getString("outcome"));
        assertEquals(0, result.getInt("submissions"));
        assertFalse(result.getBoolean("passwordSubmitted"));
    }
    @Test public void missingSavedAccountRequestsInteractionInsteadOfSubmitting() throws Exception {
        Bundle result = run("no-account");
        assertEquals(result.toString(), "interaction_required", result.getString("outcome"));
        assertFalse(result.getBoolean("passwordSubmitted"));
    }
    @Test public void differentOwnerNeverReceivesSavedPassword() throws Exception {
        Bundle result = run("other-owner");
        assertEquals(result.toString(), "interaction_required", result.getString("outcome"));
        assertFalse(result.getBoolean("passwordSubmitted"));
    }
    @Test public void incorrectPasswordStopsAfterOneAutomaticAttempt() throws Exception {
        Bundle result = run("password-error");
        assertEquals(result.toString(), "interaction_required", result.getString("outcome"));
        assertTrue(result.getBoolean("passwordSubmitted"));
    }
    @Test public void challengeAfterSubmissionPreservesAttemptBudgetBeforeClosing() throws Exception {
        Bundle result = run("post-submit-challenge");
        assertEquals(result.toString(), "interaction_required", result.getString("outcome"));
        assertTrue(result.getBoolean("passwordSubmitted"));
    }
    @Test public void manualSessionFillsSavedAccountWithoutAutomaticSubmission() throws Exception {
        Bundle result = run("manual-fill-only");
        assertEquals(result.toString(), "manual_ready", result.getString("outcome"));
        assertTrue(result.getBoolean("matching"));
        assertEquals(0, result.getInt("submissions"));
        assertFalse(result.getBoolean("passwordSubmitted"));
    }
    @Test public void authorizedManualSessionSubmitsSavedAccountOnce() throws Exception {
        Bundle result = run("manual");
        assertEquals(result.toString(), "landed", result.getString("outcome"));
        assertTrue(result.getBoolean("matching"));
        assertEquals(1, result.getInt("submissions"));
        assertTrue(result.getBoolean("passwordSubmitted"));
    }
    @Test public void firstManualPasswordLoginSavesAfterOptInAndImmediateNavigation() throws Exception {
        Bundle result = run("manual-first-save");
        assertEquals(result.toString(), "landed", result.getString("outcome"));
        assertFalse("The test must start without an existing account", result.getBoolean("vaultInitiallyEnabled"));
        assertTrue("The actual fields must contain the synthetic values", result.getBoolean("matching"));
        assertEquals(1, result.getInt("submissions"));
        assertTrue("Backend-verified first manual login must create the local record", result.getBoolean("vaultSaved"));
        assertTrue("The saved record must belong to this submitted synthetic login", result.getBoolean("vaultMatches"));
    }
    @Test public void firstManualPasswordLoginBeforePageFinishedStillSavesAfterOptIn() throws Exception {
        Bundle result = run("manual-first-save-before-finish");
        assertEquals(result.toString(), "landed", result.getString("outcome"));
        assertFalse("The test must start without an existing account", result.getBoolean("vaultInitiallyEnabled"));
        assertTrue("The production finish callback must still be pending at the manual click", result.getBoolean("loginFinishWithheld"));
        assertTrue("The user must already have a visible, usable form", result.getBoolean("formVisibleBeforeSubmit"));
        assertTrue("The actual fields must contain the synthetic values", result.getBoolean("matching"));
        assertEquals(1, result.getInt("submissions"));
        assertTrue("Opted-in visible form submission before resource loading finishes must save: " + result,
            result.getBoolean("vaultSaved"));
        assertTrue("The saved record must belong to this submitted synthetic login", result.getBoolean("vaultMatches"));
    }
    @Test public void javascriptDialogRequiresInteractionWithoutAWindow() throws Exception {
        Bundle result = run("js-dialog");
        assertEquals(result.toString(), "interaction_required", result.getString("outcome"));
        assertFalse(result.getBoolean("passwordSubmitted"));
    }
    private Bundle run(String mode) throws Exception {
        Context context = InstrumentationRegistry.getInstrumentation().getTargetContext();
        assertEquals("cn.xiaowo.vaulttest", context.getPackageName());
        assertEquals("Fixture must have no network permission", PackageManager.PERMISSION_DENIED,
            context.checkSelfPermission("android.permission.INTERNET"));
        CountDownLatch done = new CountDownLatch(1);
        AtomicReference<Bundle> result = new AtomicReference<>();
        Messenger receiver = new Messenger(new Handler(Looper.getMainLooper(), message -> { result.set(message.getData()); done.countDown(); return true; }));
        ServiceConnection connection = new ServiceConnection() {
            @Override public void onServiceConnected(ComponentName name, IBinder binder) {
                Message message = Message.obtain(); Bundle args = new Bundle(); args.putString("mode", mode); message.setData(args); message.replyTo = receiver;
                try { new Messenger(binder).send(message); } catch (Exception error) { done.countDown(); }
            }
            @Override public void onServiceDisconnected(ComponentName name) { done.countDown(); }
        };
        assertTrue(context.bindService(new Intent(context, SyntheticRecoveryService.class), connection, Context.BIND_AUTO_CREATE));
        try {
            assertTrue("Offline browser recovery timed out", done.await(30, TimeUnit.SECONDS));
            assertNotNull("Synthetic school process exited", result.get());
            assertTrue("No Activity or window may own this browser", result.get().getBoolean("detached"));
            assertTrue("Recovery must destroy its browser before replying", result.get().getBoolean("closed"));
            return result.get();
        } finally { context.unbindService(connection); }
    }
}
