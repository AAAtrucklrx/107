package cn.xiaowo.app;

/** Main-frame loading feedback only. URLs stay in memory and are cleared on close. */
final class SchoolPageLoadState {
    private enum Phase { INITIALIZING, LOADING, VISIBLE, READY, ERROR, PAUSED, CLOSED }
    private Phase phase = Phase.INITIALIZING;
    private long generation;
    private String mainFrameUrl;

    long generation() { return generation; }
    boolean started(String url) {
        if (phase == Phase.CLOSED || phase == Phase.PAUSED) return false;
        mainFrameUrl = url;
        phase = Phase.LOADING;
        generation++;
        return true;
    }
    private boolean current(String url) {
        return mainFrameUrl != null && mainFrameUrl.equals(url)
            && (phase == Phase.LOADING || phase == Phase.VISIBLE || phase == Phase.READY);
    }
    // Called only after comparing the callback URL with WebView.getUrl(). Some
    // providers coalesce redirect starts; the actual main frame remains authoritative.
    boolean syncCurrentMainFrame(String url) {
        if (url == null || (phase != Phase.LOADING && phase != Phase.VISIBLE && phase != Phase.READY)) return false;
        if (!url.equals(mainFrameUrl)) return started(url);
        return true;
    }
    boolean visible(String url) {
        if (!current(url) || phase == Phase.READY) return false;
        phase = Phase.VISIBLE;
        generation++;
        return true;
    }
    boolean finished(String url) {
        if (!current(url)) return false;
        phase = Phase.READY;
        generation++;
        return true;
    }
    boolean failed(String url) {
        if (!current(url)) return false;
        phase = Phase.ERROR;
        generation++;
        return true;
    }
    boolean failedCurrentMainFrame(String url, String actualUrl) {
        return url != null && url.equals(actualUrl) && syncCurrentMainFrame(url) && failed(url);
    }
    boolean isSlow(long expected) {
        return expected == generation && (phase == Phase.INITIALIZING || phase == Phase.LOADING || phase == Phase.VISIBLE);
    }
    void pause() {
        if (phase == Phase.CLOSED) return;
        phase = Phase.PAUSED;
        generation++;
        mainFrameUrl = null;
    }
    void close() {
        phase = Phase.CLOSED;
        generation++;
        mainFrameUrl = null;
    }
}
