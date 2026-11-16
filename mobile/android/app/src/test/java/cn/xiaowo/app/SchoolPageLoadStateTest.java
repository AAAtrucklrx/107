package cn.xiaowo.app;

import static org.junit.Assert.*;
import org.junit.Test;

public class SchoolPageLoadStateTest {
    @Test public void browserInitializationCanBeSlowWithoutClosingTheWindow() {
        SchoolPageLoadState state = new SchoolPageLoadState();
        assertTrue(state.isSlow(state.generation()));
        assertTrue(state.isSlow(state.generation()));
        assertTrue(state.started("https://school.invalid/login"));
    }

    @Test public void redirectInvalidatesThePreviousTimerAndCompletion() {
        SchoolPageLoadState state = new SchoolPageLoadState();
        state.started("https://school.invalid/first");
        long first = state.generation();
        state.started("https://school.invalid/second");
        assertFalse(state.isSlow(first));
        assertFalse(state.visible("https://school.invalid/first"));
        assertFalse(state.failed("https://school.invalid/first"));
        assertTrue(state.isSlow(state.generation()));
    }

    @Test public void firstVisibleFrameDoesNotPretendResourcesHaveFinishedLoading() {
        SchoolPageLoadState state = new SchoolPageLoadState();
        String page = "https://school.invalid/login";
        state.started(page);
        long waiting = state.generation();
        assertTrue(state.visible(page));
        assertFalse(state.isSlow(waiting));
        assertTrue(state.isSlow(state.generation()));
        assertTrue(state.finished(page));
        assertFalse(state.isSlow(state.generation()));
    }

    @Test public void actualWebViewRedirectCanCompleteWithoutASecondStartedCallback() {
        SchoolPageLoadState state = new SchoolPageLoadState();
        state.started("https://school.invalid/first");
        long first = state.generation();
        assertTrue(state.syncCurrentMainFrame("https://school.invalid/redirected"));
        assertFalse(state.isSlow(first));
        assertTrue(state.finished("https://school.invalid/redirected"));
        state.pause();
        assertFalse(state.syncCurrentMainFrame("https://school.invalid/another"));
    }

    @Test public void redirectedMainFrameFailureCannotBecomeAReadyLanding() {
        SchoolPageLoadState state = new SchoolPageLoadState();
        state.started("https://school.invalid/first");
        String finalUrl = "https://school.invalid/home";
        assertTrue(state.failedCurrentMainFrame(finalUrl, finalUrl));
        assertFalse(state.syncCurrentMainFrame(finalUrl));
        assertFalse(state.finished(finalUrl));
        assertFalse(state.isSlow(state.generation()));
    }

    @Test public void staleAndSubresourceErrorsCannotChangeTheActiveMainFrame() {
        SchoolPageLoadState state = new SchoolPageLoadState();
        String active = "https://school.invalid/login";
        state.started(active);
        long waiting = state.generation();
        assertFalse(state.failedCurrentMainFrame("https://school.invalid/old", active));
        assertFalse(state.failedCurrentMainFrame("https://cdn.invalid/script.js", active));
        assertTrue(state.isSlow(waiting));
        assertTrue(state.finished(active));
    }

    @Test public void failureIsNotErasedByALateFinishButRetryCanLoad() {
        SchoolPageLoadState state = new SchoolPageLoadState();
        String page = "https://school.invalid/login";
        state.started(page);
        assertTrue(state.failed(page));
        assertFalse(state.finished(page));
        assertFalse(state.isSlow(state.generation()));
        assertTrue(state.started(page));
        assertTrue(state.finished(page));
    }

    @Test public void authenticationStatusCannotBeOverwrittenByOldPageCallbacks() {
        SchoolPageLoadState state = new SchoolPageLoadState();
        String page = "https://school.invalid/home";
        state.started(page);
        long waiting = state.generation();
        state.pause();
        assertFalse(state.started(page));
        assertFalse(state.visible(page));
        assertFalse(state.finished(page));
        assertFalse(state.failed(page));
        assertFalse(state.isSlow(waiting));
    }

    @Test public void cancellationInvalidatesEveryDeferredCallback() {
        SchoolPageLoadState state = new SchoolPageLoadState();
        state.started("https://school.invalid/login");
        long waiting = state.generation();
        state.close();
        assertFalse(state.started("https://school.invalid/next"));
        assertFalse(state.visible("https://school.invalid/login"));
        assertFalse(state.finished("https://school.invalid/login"));
        assertFalse(state.failed("https://school.invalid/login"));
        assertFalse(state.isSlow(waiting));
        assertFalse(state.isSlow(state.generation()));
    }
}
