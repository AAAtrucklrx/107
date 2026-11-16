package cn.xiaowo.app;

import static org.junit.Assert.*;
import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import android.content.ServiceConnection;
import android.os.Bundle;
import android.os.Handler;
import android.os.IBinder;
import android.os.Looper;
import android.os.Message;
import android.os.Messenger;
import androidx.test.platform.app.InstrumentationRegistry;
import androidx.test.ext.junit.runners.AndroidJUnit4;
import java.io.File;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.security.KeyStore;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicReference;
import org.junit.After;
import org.junit.Before;
import org.junit.Test;
import org.junit.runner.RunWith;

@RunWith(AndroidJUnit4.class)
public class SchoolCredentialVaultDeviceTest {
    private Context context;
    private SchoolCredentialVault vault;
    @Before public void before() throws Exception {
        context = InstrumentationRegistry.getInstrumentation().getTargetContext();
        // Abort before touching any storage if the test configuration ever targets the real app.
        assertEquals("cn.xiaowo.vaulttest", context.getPackageName());
        vault = new SchoolCredentialVault(context); vault.forget();
    }
    @After public void after() throws Exception { if (vault != null) vault.forget(); }

    @Test public void encryptsBothFieldsAndSurvivesSchoolProcessRestart() throws Exception {
        assertFalse(vault.enabled());
        Bundle saved = request(SyntheticVaultService.SAVE, false);
        assertTrue(saved.getBoolean("matches")); assertTrue(vault.enabled());
        byte[] ciphertext = Files.readAllBytes(record().toPath());
        String raw = new String(ciphertext, StandardCharsets.ISO_8859_1);
        assertFalse(raw.contains(SyntheticVaultService.ACCOUNT));
        assertFalse(raw.contains("SYNTHETIC_VAULT_TEST_ONLY"));
        request(SyntheticVaultService.STOP, true);
        Bundle reopened = request(SyntheticVaultService.READ, false);
        assertNotEquals(saved.getInt("pid"), reopened.getInt("pid"));
        assertTrue(reopened.getBoolean("matches"));
        request(SyntheticVaultService.SAVE, false);
        assertFalse(java.util.Arrays.equals(ciphertext, Files.readAllBytes(record().toPath())));
        request(SyntheticVaultService.STOP, true);
        vault.forget(); vault.forget(); assertFalse(vault.enabled());
        assertFalse(request(SyntheticVaultService.READ, false).getBoolean("present"));
    }

    @Test public void mainProcessCannotReadOrWritePasswords() {
        assertThrows(SecurityException.class, () -> vault.get());
        assertThrows(SecurityException.class, () -> vault.save(SyntheticVaultService.ACCOUNT, SyntheticVaultService.ACCOUNT, SyntheticVaultService.PASSWORD));
    }

    @Test public void tamperingFailsClosedAndRemovesRecord() throws Exception {
        request(SyntheticVaultService.SAVE, false);
        byte[] bytes = Files.readAllBytes(record().toPath()); bytes[bytes.length - 1] ^= 1;
        Files.write(record().toPath(), bytes);
        assertFalse(request(SyntheticVaultService.READ, false).getBoolean("present"));
        assertFalse(vault.enabled());
    }

    @Test public void missingKeyFailsClosedAndCanSaveAgain() throws Exception {
        request(SyntheticVaultService.SAVE, false);
        KeyStore store = KeyStore.getInstance("AndroidKeyStore"); store.load(null); store.deleteEntry(SchoolCredentialVault.ALIAS);
        assertFalse(request(SyntheticVaultService.READ, false).getBoolean("present"));
        assertFalse(vault.enabled());
        assertTrue(request(SyntheticVaultService.SAVE, false).getBoolean("matches"));
    }

    @Test public void interruptedAtomicWriteRecoversPreviousCiphertext() throws Exception {
        request(SyntheticVaultService.SAVE, false);
        File backup = new File(record().getPath() + ".bak");
        Files.move(record().toPath(), backup.toPath());
        assertTrue(vault.enabled());
        assertTrue(request(SyntheticVaultService.READ, false).getBoolean("matches"));
        assertTrue(record().isFile()); assertFalse(backup.exists());
    }

    @Test public void temporaryStorageFailurePreservesSavedCredentials() throws Exception {
        request(SyntheticVaultService.SAVE, false);
        byte[] previous = Files.readAllBytes(record().toPath());
        File lock = new File(record().getPath() + ".lock");
        Files.delete(lock.toPath()); assertTrue(lock.mkdir());
        try {
            Exception failure = assertThrows(java.io.IOException.class, () -> vault.enabled());
            assertEquals("SCHOOL_CREDENTIAL_STORAGE_UNAVAILABLE", failure.getMessage());
            assertArrayEquals(previous, Files.readAllBytes(record().toPath()));
        } finally { Files.delete(lock.toPath()); }
        assertTrue(request(SyntheticVaultService.READ, false).getBoolean("matches"));
    }

    private File record() { return new File(context.getNoBackupFilesDir(), SchoolCredentialVault.FILE); }
    private Bundle request(int operation, boolean expectDeath) throws Exception {
        CountDownLatch done = new CountDownLatch(1), died = new CountDownLatch(1);
        AtomicReference<Bundle> result = new AtomicReference<>();
        Messenger receiver = new Messenger(new Handler(Looper.getMainLooper(), message -> { result.set(message.getData()); done.countDown(); return true; }));
        ServiceConnection connection = new ServiceConnection() {
            @Override public void onServiceConnected(ComponentName name, IBinder binder) {
                Message message = Message.obtain(null, operation); message.replyTo = receiver;
                try { binder.linkToDeath(died::countDown, 0); new Messenger(binder).send(message); }
                catch (Exception error) { done.countDown(); }
            }
            @Override public void onServiceDisconnected(ComponentName name) { died.countDown(); }
        };
        assertTrue(context.bindService(new Intent(context, SyntheticVaultService.class), connection, Context.BIND_AUTO_CREATE));
        try {
            assertTrue("Synthetic operation timed out", done.await(20, TimeUnit.SECONDS));
            assertNotNull(result.get()); assertTrue("Synthetic operation failed", result.get().getBoolean("ok"));
            if (expectDeath) assertTrue("School process did not exit", died.await(10, TimeUnit.SECONDS));
            return result.get();
        } finally { context.unbindService(connection); }
    }
}
