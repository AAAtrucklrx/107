package cn.xiaowo.app;

import android.app.Activity;
import android.os.Bundle;
import android.graphics.Color;
import android.os.Handler;
import android.os.Looper;
import android.view.View;
import android.view.ViewGroup;
import android.view.ViewTreeObserver;
import android.view.Window;
import android.view.WindowManager;
import android.webkit.CookieManager;
import android.webkit.WebView;
import android.widget.Button;
import android.widget.CheckBox;
import android.widget.LinearLayout;
import android.widget.ProgressBar;
import android.widget.TextView;
import androidx.core.graphics.Insets;
import androidx.core.view.ViewCompat;
import androidx.core.view.WindowInsetsCompat;

/** Visible school UI; the shared browser session owns navigation and opt-in credentials. */
public final class SchoolLoginActivity extends Activity {
    private final Handler main=new Handler(Looper.getMainLooper());
    private ViewTreeObserver.OnDrawListener firstDraw;
    private LinearLayout content;
    private TextView status;
    private ProgressBar progress;
    private Button retry;
    private Button relogin;
    private CheckBox remember;
    private SchoolBrowserSession browser;
    private boolean closing;

    @Override protected void onCreate(Bundle state) {
        super.onCreate(null);
        if(SchoolSessionService.current==null || !SchoolSessionService.current.hasClient()) {finish();return;}
        try {createWindow();}catch(Exception ignored){closeWindow();}
    }
    boolean isActive() {return !closing && browser!=null && browser.isActive();}
    SchoolBrowserSession browserSession() {return browser;}
    void showStatus(String state,String message,String verifiedStudentId) {
        if(isActive())browser.showStatus(state,message,verifiedStudentId);
    }
    @Override public void onBackPressed() {closeWindow();}
    @Override protected void onSaveInstanceState(Bundle state) {state.clear();}
    private void createWindow() {
        content=new LinearLayout(this);content.setOrientation(LinearLayout.VERTICAL);content.setBackgroundColor(Color.WHITE);
        int padding=(int)(12*getResources().getDisplayMetrics().density);
        LinearLayout toolbar=new LinearLayout(this);toolbar.setPadding(padding,padding,padding,padding);
        toolbar.setGravity(android.view.Gravity.CENTER_VERTICAL);
        TextView title=new TextView(this);title.setText("中国科学技术大学统一认证");title.setTextColor(Color.rgb(35,55,65));title.setTextSize(16);
        toolbar.addView(title,new LinearLayout.LayoutParams(0,ViewGroup.LayoutParams.WRAP_CONTENT,1));
        Button cancel=new Button(this);cancel.setText("取消");cancel.setOnClickListener(view->closeWindow());toolbar.addView(cancel);content.addView(toolbar);
        status=new TextView(this);status.setPadding(padding,padding/2,padding,padding);status.setTextColor(Color.rgb(35,55,65));status.setTextSize(15);content.addView(status);
        remember=new CheckBox(this);remember.setText("在本机保存账号并自动登录");remember.setTextColor(Color.rgb(35,55,65));remember.setTextSize(14);remember.setEnabled(false);content.addView(remember);
        progress=new ProgressBar(this,null,android.R.attr.progressBarStyleHorizontal);progress.setIndeterminate(true);
        content.addView(progress,new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT,padding/3));
        retry=new Button(this);retry.setText("重试");retry.setVisibility(View.GONE);retry.setOnClickListener(view->retryLogin());content.addView(retry);
        relogin=new Button(this);relogin.setText("清除会话重新登录");relogin.setVisibility(View.GONE);relogin.setOnClickListener(view->reloginFresh());content.addView(relogin);
        ViewCompat.setOnApplyWindowInsetsListener(content,(view,windowInsets)->{
            Insets bars=windowInsets.getInsets(WindowInsetsCompat.Type.systemBars() | WindowInsetsCompat.Type.displayCutout());
            view.setPadding(bars.left,bars.top,bars.right,bars.bottom);
            return windowInsets;
        });
        setContentView(content);
        Window window=getWindow();if(window!=null) {window.setSoftInputMode(WindowManager.LayoutParams.SOFT_INPUT_ADJUST_RESIZE);window.setLayout(ViewGroup.LayoutParams.MATCH_PARENT,ViewGroup.LayoutParams.MATCH_PARENT);}
        renderStatus("loading","正在初始化学校浏览器…");
        main.postDelayed(()->{if(!closing && browser==null)renderStatus("loading","学校浏览器初始化较慢，请稍候。也可以取消后重试。");},15000);
        // Paint native controls before the synchronous WebView cold start.
        firstDraw=new ViewTreeObserver.OnDrawListener() {
            private boolean queued;
            @Override public void onDraw() {
                if(queued)return;queued=true;
                main.post(()->{removeFirstDrawListener();if(closing)return;try{createSchoolBrowser();}catch(Exception ignored){
                    if(SchoolSessionService.current!=null)SchoolSessionService.current.failOpen("SCHOOL_OPERATION_FAILED");closeWindow();
                }});
            }
        };
        content.getViewTreeObserver().addOnDrawListener(firstDraw);
    }
    private void createSchoolBrowser() throws Exception {
        // The controller reserves submission once; the school process checks saved consent.
        browser=new SchoolBrowserSession(this,false,getIntent().getBooleanExtra("allowAutoSubmit",false),getIntent().getStringExtra("expectedStudentId"),new SchoolBrowserSession.Listener() {
            @Override public void status(String state,String message) {renderStatus(state,message);}
            @Override public void landed() {
                if(isActive() && SchoolSessionService.current!=null) {
                    Bundle event=new Bundle();event.putString("url","https://jw.ustc.edu.cn/");SchoolSessionService.current.event("landed",event);
                }
            }
            @Override public void interactionRequired() { /* This Activity already presents the school page. */ }
            @Override public void unavailable() {if(!isActive())closeWindow();}
        });
        remember.setChecked(browser.remembering());remember.setEnabled(browser.autofillSupported());
        remember.setOnCheckedChangeListener((button,checked)->{if(isActive())browser.setRemember(checked);});
        content.addView(browser.view(),new LinearLayout.LayoutParams(ViewGroup.LayoutParams.MATCH_PARENT,0,1));
        CookieManager.getInstance().flush();
        SchoolProfileFiles.requireInitialized(getDataDir(),getCacheDir(),WebView.getCurrentWebViewPackage().packageName);
        if(SchoolSessionService.current==null || !SchoolSessionService.current.hasClient()) {closeWindow();return;}
        SchoolSessionService.current.attached(this);
        // The OPEN acknowledgement is issued before any navigation can emit a landed event.
        main.post(()->{if(isActive())browser.start();});
    }
    private void renderStatus(String state,String message) {
        if(closing || status==null)return;
        status.setText(message);progress.setVisibility("loading".equals(state)||"slow".equals(state)?View.VISIBLE:View.GONE);
        boolean importError="error".equals(state) && browser!=null && browser.importFailed();
        retry.setText("slow".equals(state)?"重新加载":importError?"重试验证":"重试");
        retry.setVisibility("error".equals(state)||"slow".equals(state)?View.VISIBLE:View.GONE);
        if(relogin!=null)relogin.setVisibility(importError?View.VISIBLE:View.GONE);
    }
    private void retryLogin() {
        if(!isActive())return;
        if(browser.importFailed()) {
            renderStatus("loading","正在重新验证登录状态…");
            if(SchoolSessionService.current!=null)SchoolSessionService.current.event("retry",new Bundle());
        } else browser.retry();
    }
    private void reloginFresh() {
        if(!isActive())return;
        browser.reloginFresh();
    }
    void closeWindow() {
        if(closing)return;closing=true;main.removeCallbacksAndMessages(null);removeFirstDrawListener();
        if(SchoolSessionService.current!=null)SchoolSessionService.current.windowClosing(this);
        if(browser!=null) {browser.close();browser=null;}
        finish();
    }
    private void removeFirstDrawListener() {
        if(firstDraw!=null && content!=null && content.getViewTreeObserver().isAlive())content.getViewTreeObserver().removeOnDrawListener(firstDraw);
        firstDraw=null;
    }
    @Override protected void onDestroy() {
        closeWindow();if(SchoolSessionService.current!=null)SchoolSessionService.current.detached(this,true);
        super.onDestroy();if(SchoolSessionService.current==null)android.os.Process.killProcess(android.os.Process.myPid());
    }
}
