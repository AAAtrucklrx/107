package cn.xiaowo.app;

import static org.junit.Assert.*;
import org.junit.Test;

public class SchoolAutofillStateTest {
    private static final String LOGIN = "https://id.ustc.edu.cn/cas/login?service=school";
    @Test public void automaticRecoveryRequiresValidSavedConsentForTheExpectedOwner() {
        SchoolAutofillState state = new SchoolAutofillState(true, true, "PB123456");
        assertFalse(state.canRecover(null));
        assertFalse(state.canRecover("SA654321"));
        assertTrue(state.canRecover("pb123456"));
        state.remember(false);
        assertFalse(state.canRecover("PB123456"));
        state.close();
        assertFalse(state.canRecover("PB123456"));
        assertFalse(new SchoolAutofillState(true, false, "PB123456").canRecover("PB123456"));
    }
    @Test public void onlyCurrentMainFrameCanProvideCredentials() {
        SchoolAutofillState state = new SchoolAutofillState(false, true, "PB123456");
        String nonce = state.navigate(LOGIN);
        assertFalse(state.accepts("https://evil.invalid", true, LOGIN, nonce));
        assertFalse(state.accepts("https://id.ustc.edu.cn", false, LOGIN, nonce));
        assertFalse(state.accepts("https://id.ustc.edu.cn", true, "https://id.ustc.edu.cn/gate/other", nonce));
        assertTrue(state.accepts("https://id.ustc.edu.cn", true, LOGIN, nonce));
        state.navigate(LOGIN);
        assertFalse(state.accepts("https://id.ustc.edu.cn", true, LOGIN, nonce));
        state.close();
        assertFalse(state.accepts("https://id.ustc.edu.cn", true, LOGIN, state.nonce()));
    }
    @Test public void firstLoginRequiresOptInAndVerifiedSameAccount() {
        SchoolAutofillState state = new SchoolAutofillState(false, false, null);
        state.capture("PB123456", " synthetic password ");
        assertNull(state.verified("PB123456"));
        state.remember(true);
        state.capture("pb123456", " synthetic password ");
        assertNull(state.verified("SA654321"));
        state.capture(" pb123456 ", " synthetic password ");
        SchoolAutofillState.Candidate saved = state.verified("PB123456");
        assertNotNull(saved); assertEquals("pb123456", saved.username);
        assertEquals(" synthetic password ", saved.password);
        assertNull(state.verified("PB123456"));
    }
    @Test public void aCommittedCasRedirectReplacesThePreviousDocumentNonce() {
        SchoolAutofillState state = new SchoolAutofillState(true, true, "PB123456");
        String initial = state.navigate(SchoolPolicy.LOGIN_URL);
        String cas = state.syncDocument(LOGIN);
        assertNotEquals(initial, cas);
        assertEquals(cas, state.syncDocument(LOGIN));
        assertFalse(state.accepts("https://id.ustc.edu.cn", true, LOGIN, initial));
        assertTrue(state.accepts("https://id.ustc.edu.cn", true, LOGIN, cas));
    }
    @Test public void uncheckAndCloseDestroyPendingCapture() {
        SchoolAutofillState state = new SchoolAutofillState(false, true, null);
        state.capture("PB123456", "secret"); state.remember(false); state.remember(true);
        assertNull(state.verified("PB123456"));
        state.capture("PB123456", "secret"); state.close();
        assertNull(state.verified("PB123456"));
    }
    @Test public void aRejectedPasswordCannotBeSavedAfterAnotherAuthenticationMethodSucceeds() {
        SchoolAutofillState state=new SchoolAutofillState(true,true,"PB123456");
        state.capture("PB123456","wrong password");state.rejectSubmission();
        assertNull(state.verified("PB123456"));
        assertFalse(state.automatic());
        state.capture("PB123456","corrected password");
        assertEquals("corrected password",state.verified("PB123456").password);
    }
    @Test public void anInteractiveChallengePreservesOnlyTheSubmittedPassword() {
        SchoolAutofillState state=new SchoolAutofillState(true,true,"PB123456");
        state.capture("PB123456","submitted password");state.stopAutomatic();
        assertEquals("submitted password",state.verified("PB123456").password);
    }
    @Test public void optOutRevokesAPendingAutomaticOfferEvenIfCheckedAgain() {
        SchoolAutofillState state=new SchoolAutofillState(true,true,"PB123456");
        state.remember(false);state.remember(true);
        assertFalse(state.offer("PB123456"));assertFalse(state.automatic());
    }
    @Test public void reconnectCannotFillOrSaveAnotherAccount() {
        SchoolAutofillState state = new SchoolAutofillState(true, true, "PB123456");
        assertFalse(state.offer("SA654321"));
        state.capture("SA654321", "secret");
        assertNull(state.verified("SA654321"));
        assertTrue(state.offer("pb123456"));
        assertTrue(state.automatic());
        assertFalse(state.offer("PB123456"));
    }
    @Test public void interactionStopsAutomaticSubmissionAcrossReloads() {
        SchoolAutofillState state = new SchoolAutofillState(true, true, "PB123456");
        state.navigate(LOGIN); state.stopAutomatic(); state.navigate(LOGIN);
        assertFalse(state.automatic());
        assertTrue(state.offer("PB123456"));
        assertFalse(state.automatic());
    }
    @Test public void originAndPathMatchingRejectEncodedOrAmbiguousVariants() {
        assertTrue(SchoolPolicy.allowedAutofillPage(LOGIN));
        assertTrue(SchoolPolicy.allowedAutofillPage("https://id.ustc.edu.cn:443/cas/login"));
        for(String url : new String[]{"http://id.ustc.edu.cn/cas/login", "https://id.ustc.edu.cn/cas/login/", "https://id.ustc.edu.cn/cas/%6Cogin", "https://user@id.ustc.edu.cn/cas/login", "https://id.ustc.edu.cn.evil.invalid/cas/login", "https://id.ustc.edu.cn:444/cas/login", "https://id.ustc.edu.cn/cas/login#wrong"})
            assertFalse(url, SchoolPolicy.allowedAutofillPage(url));
    }
}
