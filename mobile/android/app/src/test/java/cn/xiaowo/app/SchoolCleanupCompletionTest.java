package cn.xiaowo.app;

import static org.junit.Assert.*;
import org.junit.Test;

public class SchoolCleanupCompletionTest {
    @Test public void aLatePasswordSaveResultCannotSurviveANewLoginOrDeletion() {
        assertEquals("no_candidate", SchoolProcessClient.currentSaveResult(4,4,"no_candidate"));
        assertNull(SchoolProcessClient.currentSaveResult(4,5,"saved"));
        assertNull(SchoolProcessClient.currentSaveResult(4,5,"storage_failed"));
    }
    @Test public void onlyFixedPasswordSaveResultsCanReachTheMainWebView() {
        assertEquals("not_requested", SchoolProcessClient.currentSaveResult(4,4,"not_requested"));
        assertEquals("saved", SchoolProcessClient.currentSaveResult(4,4,"saved"));
        assertEquals("storage_failed", SchoolProcessClient.currentSaveResult(4,4,"storage_failed"));
        assertNull(SchoolProcessClient.currentSaveResult(4,4,"unexpected private detail"));
        assertNull(SchoolProcessClient.currentSaveResult(4,4,null));
    }
    @Test public void forgettingDuringAnOrdinaryCloseRequiresAnotherWorkerPass() {
        // The file worker captured a preserving close, then the UI accepted forget.
        // Completion cannot acknowledge forget until a new pass observes its generation.
        long closeSnapshot=4;
        long forgetRequest=5;
        assertTrue(SchoolProcessClient.cleanupSuperseded(false,false,closeSnapshot,forgetRequest));
        assertFalse(SchoolProcessClient.cleanupSuperseded(false,false,forgetRequest,forgetRequest));
    }
    @Test public void logoutAlsoUpgradesAnInFlightCloseButOrdinaryCloseDoesNotLoop() {
        assertTrue(SchoolProcessClient.cleanupSuperseded(false,true,3,3));
        assertFalse(SchoolProcessClient.cleanupSuperseded(true,true,3,3));
        assertFalse(SchoolProcessClient.cleanupSuperseded(false,false,3,3));
    }
}
