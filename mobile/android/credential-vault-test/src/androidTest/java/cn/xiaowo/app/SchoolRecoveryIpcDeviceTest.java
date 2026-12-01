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
import androidx.test.ext.junit.runners.AndroidJUnit4;
import androidx.test.platform.app.InstrumentationRegistry;
import java.util.Map;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.LinkedBlockingQueue;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicInteger;
import org.junit.Test;
import org.junit.runner.RunWith;

/** Actual production Binder service; INTERNET permission is absent, so only failure/cancellation paths are tested. */
@RunWith(AndroidJUnit4.class)
public class SchoolRecoveryIpcDeviceTest {
    @Test public void invalidIdentityIsRejectedWithoutCreatingAnActiveSession() throws Exception {
        try (Channel channel = new Channel()) {
            Bundle invalid = new Bundle(); invalid.putString("expectedStudentId", "not/an/identity");
            channel.send(1, SchoolProtocol.RECOVER, invalid);
            assertEquals("INVALID_IDENTITY", channel.await(1).getString("error"));
            assertUnavailableAfterClose(channel, 2);
            channel.assertOneReplyEach(1, 2, 3);
        }
    }
    @Test public void closeResolvesPendingRecoveryOnceAndDeniesSubsequentCookieAndStatusAccess() throws Exception {
        try (Channel channel = new Channel()) {
            channel.send(1, SchoolProtocol.RECOVER, identity());
            channel.send(2, SchoolProtocol.CLOSE, new Bundle());
            Bundle recovery = channel.await(1);
            assertNull(recovery.getString("error"));
            assertTrue("Only cancellation, unavailable network or missing local consent is possible", stopped(recovery));
            assertFalse(recovery.getBundle("result").getBoolean("passwordSubmitted"));
            assertNull(channel.await(2).getString("error"));
            assertUnavailableAfterClose(channel, 3);
            channel.assertOneReplyEach(1, 2, 3, 4);
        }
    }
    @Test public void parallelRecoverDoesNotCreateASecondSchoolBrowser() throws Exception {
        try (Channel channel = new Channel()) {
            channel.send(1, SchoolProtocol.RECOVER, identity());
            channel.send(2, SchoolProtocol.RECOVER, identity());
            channel.send(3, SchoolProtocol.CLOSE, new Bundle());
            Bundle second = channel.await(2);
            assertNull(second.getString("error"));
            String outcome = second.getBundle("result").getString("outcome");
            if (!"not_started".equals(outcome)) {
                // A provider may reject a no-permission request synchronously before the duplicate is handled.
                // Such a new attempt is legal only after the previous one completed and released the browser.
                assertTrue("unavailable".equals(outcome) || "interaction_required".equals(outcome));
                assertTrue("A second attempt must not finish before the first is released", channel.order(1) < channel.order(2));
            }
            assertFalse(second.getBundle("result").getBoolean("passwordSubmitted"));
            assertTrue(stopped(channel.await(1)));
            assertNull(channel.await(3).getString("error"));
            channel.assertOneReplyEach(1, 2, 3);
        }
    }
    @Test public void pendingManualOpenBlocksRecoveryUntilExplicitCancellation() throws Exception {
        try (Channel channel = new Channel()) {
            // No Activity is launched: OPEN remains pending until ABORT_LAUNCH.
            channel.send(1, SchoolProtocol.OPEN, new Bundle());
            channel.send(2, SchoolProtocol.RECOVER, identity());
            assertEquals("not_started", channel.await(2).getBundle("result").getString("outcome"));
            channel.send(3, SchoolProtocol.ABORT_LAUNCH, new Bundle());
            assertEquals("LOGIN_OPEN_FAILED", channel.await(1).getString("error"));
            assertNull(channel.await(3).getString("error"));
            channel.send(4, SchoolProtocol.CLOSE, new Bundle());
            assertNull(channel.await(4).getString("error"));
            channel.assertOneReplyEach(1, 2, 3, 4);
        }
    }
    private static Bundle identity() { Bundle data = new Bundle(); data.putString("expectedStudentId", SyntheticVaultService.ACCOUNT); return data; }
    private static boolean stopped(Bundle envelope) {
        Bundle result = envelope.getBundle("result");
        return result != null && ("not_started".equals(result.getString("outcome")) || "unavailable".equals(result.getString("outcome")) || "interaction_required".equals(result.getString("outcome")));
    }
    private static void assertUnavailableAfterClose(Channel channel, int firstId) throws Exception {
        Bundle cookies = new Bundle(); cookies.putString("url", "https://jw.ustc.edu.cn/");
        channel.send(firstId, SchoolProtocol.COOKIES, cookies);
        assertEquals("LOGIN_NOT_ACTIVE", channel.await(firstId).getString("error"));
        Bundle status = new Bundle(); status.putString("state", "success"); status.putString("message", "合成状态");
        status.putString("verifiedStudentId", SyntheticVaultService.ACCOUNT);
        channel.send(firstId + 1, SchoolProtocol.STATUS, status);
        assertEquals("LOGIN_NOT_ACTIVE", channel.await(firstId + 1).getString("error"));
    }
    private static final class Channel implements AutoCloseable {
        private final Context context = InstrumentationRegistry.getInstrumentation().getTargetContext();
        private final CountDownLatch connected = new CountDownLatch(1), died = new CountDownLatch(1);
        private final LinkedBlockingQueue<Integer> arrivals = new LinkedBlockingQueue<>();
        private final Map<Integer, Bundle> replies = new ConcurrentHashMap<>();
        private final Map<Integer, AtomicInteger> counts = new ConcurrentHashMap<>();
        private final Map<Integer, Integer> replyOrder = new ConcurrentHashMap<>();
        private final AtomicInteger sequence = new AtomicInteger();
        private final AtomicInteger events = new AtomicInteger();
        private Messenger remote;
        private final Messenger receiver = new Messenger(new Handler(Looper.getMainLooper(), message -> {
            if (message.what == SchoolProtocol.RESULT) {
                counts.computeIfAbsent(message.arg1, ignored -> new AtomicInteger()).incrementAndGet();
                replyOrder.putIfAbsent(message.arg1, sequence.incrementAndGet());
                replies.putIfAbsent(message.arg1, new Bundle(message.getData())); arrivals.offer(message.arg1);
            } else if (message.what == SchoolProtocol.EVENT) events.incrementAndGet();
            return true;
        }));
        private final ServiceConnection connection = new ServiceConnection() {
            @Override public void onServiceConnected(ComponentName name, IBinder binder) {
                remote = new Messenger(binder);
                try {binder.linkToDeath(died::countDown, 0);}catch(Exception error){died.countDown();}
                connected.countDown();
            }
            @Override public void onServiceDisconnected(ComponentName name) {died.countDown();}
        };
        Channel() throws Exception {
            assertEquals("cn.xiaowo.vaulttest", context.getPackageName());
            assertEquals(PackageManager.PERMISSION_DENIED, context.checkSelfPermission("android.permission.INTERNET"));
            assertTrue(context.bindService(new Intent(context, SchoolSessionService.class), connection, Context.BIND_AUTO_CREATE));
            assertTrue("Production school service did not bind", connected.await(15, TimeUnit.SECONDS));
        }
        void send(int id, int command, Bundle data) throws Exception {
            Message request = Message.obtain(null, command); request.arg1 = id; request.replyTo = receiver; request.setData(data); remote.send(request);
        }
        Bundle await(int id) throws Exception {
            long deadline = System.nanoTime() + TimeUnit.SECONDS.toNanos(25);
            while (!replies.containsKey(id)) {
                long remaining = deadline - System.nanoTime();
                assertTrue("IPC result missing for request " + id, remaining > 0 && arrivals.poll(remaining, TimeUnit.NANOSECONDS) != null);
            }
            return replies.get(id);
        }
        int order(int id) {return replyOrder.getOrDefault(id, Integer.MAX_VALUE);}
        void assertOneReplyEach(int... ids) throws Exception {
            // Let error callbacks already queued by the blocked network drain after CLOSE.
            new CountDownLatch(1).await(400, TimeUnit.MILLISECONDS);
            for (int id : ids) assertEquals("Request must complete once: " + id, 1, counts.get(id).get());
            assertEquals("Silent recovery must not emit a parallel landed/cancelled event", 0, events.get());
        }
        @Override public void close() throws Exception {
            context.unbindService(connection);
            assertTrue("Isolated school service must exit after losing its client", died.await(10, TimeUnit.SECONDS));
        }
    }
}
