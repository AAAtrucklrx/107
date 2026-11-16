package cn.xiaowo.app;

import android.app.Service;
import android.content.Intent;
import android.os.Bundle;
import android.os.Handler;
import android.os.IBinder;
import android.os.Looper;
import android.os.Message;
import android.os.Messenger;
import android.os.Process;

/** This offline test app has no network permission and accepts only fixed synthetic fixtures. */
public final class SyntheticVaultService extends Service {
    static final String ACCOUNT = "PB20999999";
    static final String PASSWORD = "  SYNTHETIC_VAULT_TEST_ONLY_密码\\\"!  ";
    static final int SAVE = 1, READ = 2, STOP = 3;
    private final Handler main = new Handler(Looper.getMainLooper());
    private final Messenger endpoint = new Messenger(new Handler(Looper.getMainLooper(), this::receive));
    @Override public IBinder onBind(Intent intent) { return endpoint.getBinder(); }
    private boolean receive(Message message) {
        if (message.sendingUid != Process.myUid() || message.replyTo == null) return true;
        Bundle result = new Bundle(); result.putInt("pid", Process.myPid());
        try {
            SchoolCredentialVault vault = new SchoolCredentialVault(this);
            if (message.what == SAVE) vault.save(ACCOUNT, ACCOUNT.toLowerCase(java.util.Locale.ROOT), PASSWORD);
            else if (message.what != READ && message.what != STOP) throw new IllegalArgumentException();
            if (message.what != STOP) {
                SchoolCredentialVault.Saved saved = new SchoolCredentialVault(this).get();
                result.putBoolean("present", saved != null);
                result.putBoolean("matches", saved != null && ACCOUNT.equals(saved.studentId)
                    && ACCOUNT.toLowerCase(java.util.Locale.ROOT).equals(saved.username) && PASSWORD.equals(saved.password));
            }
            result.putBoolean("ok", true);
        } catch (Exception error) { result.putBoolean("ok", false); }
        Message response = Message.obtain(); response.setData(result);
        try { message.replyTo.send(response); } catch (Exception ignored) {}
        if (message.what == STOP) main.postDelayed(() -> Process.killProcess(Process.myPid()), 100);
        return true;
    }
}
