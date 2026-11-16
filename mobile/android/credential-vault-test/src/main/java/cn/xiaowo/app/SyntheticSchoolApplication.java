package cn.xiaowo.app;

import android.app.Application;
import android.webkit.WebView;

/** Keep the synthetic school and UI WebView profiles separate, as in the real application. */
public final class SyntheticSchoolApplication extends Application {
    @Override public void onCreate() {
        super.onCreate();
        if ((getPackageName() + ":school").equals(Application.getProcessName())) WebView.setDataDirectorySuffix("school_login");
    }
}
