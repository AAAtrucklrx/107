package cn.xiaowo.app;

import android.app.Activity;
import android.app.ActivityManager;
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
import android.os.Process;
import android.util.Log;
import java.util.ArrayList;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;

/** Owns the process lifetime. Ordinary closes preserve the dedicated school profile. */
final class SchoolProcessClient {
    interface Result { void complete(Bundle value, String error); }
    interface Events { void emit(String name, Bundle value); }
    private static SchoolProcessClient instance;
    static synchronized SchoolProcessClient attach(Activity activity,Events events) {
        if(instance==null) instance=new SchoolProcessClient(activity,events);
        else {instance.activity=new java.lang.ref.WeakReference<>(activity);instance.events=events;}
        return instance;
    }
    private java.lang.ref.WeakReference<Activity> activity;
    private final Context context;
    private Events events;
    private final Handler main=new Handler(Looper.getMainLooper());
    private final ExecutorService files=Executors.newSingleThreadExecutor();
    private final Map<Integer,Result> pending=new HashMap<>();
    private final List<Result> cleanupWaiters=new ArrayList<>();
    private final Messenger receiver=new Messenger(new Handler(Looper.getMainLooper(),this::receive));
    private Messenger remote;
    private IBinder binder;
    private int pid;
    private int nextId;
    private long generation;
    private long connectionGeneration;
    private long credentialsClearGeneration;
    // Recent result only; the vault's actual presence remains the source of enabled state.
    private String lastSaveResult;
    private boolean bound;
    private boolean active;
    private boolean opening;
    private boolean automaticSession;
    private boolean cleaning;
    private boolean clearRequested;
    private boolean deathObserved;
    private Result connectResult;
    private Result shutdownResult;
    private boolean awaitingDeath;
    private ServiceConnection connection;
    SchoolProcessClient(Activity activity, Events events) {
        this.activity=new java.lang.ref.WeakReference<>(activity);this.context=activity.getApplicationContext();this.events=events;
    }
    void release(Activity owner) {if(activity.get()==owner) {activity.clear();events=(name,data)->{};}}
    boolean isActive() { return active && !cleaning; }
    void open(Result result) { open(false,false,null,result); }
    void open(boolean automatic, boolean allowAutoSubmit, String expectedStudentId, Result result) {
        final Result outcome=once(result);
        main.post(()->{
            if(expectedStudentId!=null && !expectedStudentId.matches("[A-Za-z0-9]{1,128}")) {outcome.complete(null,"INVALID_IDENTITY");return;}
            if(opening || active || cleaning) { outcome.complete(null,"LOGIN_BUSY");return; }
            opening=true;lastSaveResult=null;
            final long attempt=++generation;
            cleanupInternal((ignored,error)->{
                if(attempt!=generation) {outcome.complete(null,"LOGIN_CANCELLED");return;}
                if(error!=null) { opening=false;outcome.complete(null,error);return; }
                connect((ready,connectionError)->{
                    if(attempt!=generation) {
                        outcome.complete(null,"LOGIN_CANCELLED");
                        if(cleaning) {if(connectionError==null) closeRemote();else finishCleanup(connectionError);}
                        else cleanupInternal((a,b)->{});
                        return;
                    }
                    if(connectionError!=null) { opening=false;outcome.complete(null,connectionError);cleanupInternal((a,b)->{});return; }
                    request(SchoolProtocol.OPEN,new Bundle(),(data,openError)->{
                        if(attempt!=generation) {outcome.complete(null,"LOGIN_CANCELLED");return;}
                        opening=false;active=openError==null;outcome.complete(data,openError);
                        if(openError!=null) cleanupInternal((a,b)->{});
                    });
                    try {
                        Activity owner=activity.get();
                        // Recheck after the asynchronous close/bind, before launching over another app.
                        if(owner==null || owner.isFinishing() || owner.isDestroyed() || !owner.hasWindowFocus())
                            throw new IllegalStateException();
                        Intent intent=new Intent(owner,SchoolLoginActivity.class);
                        intent.putExtra("automatic",automatic);intent.putExtra("expectedStudentId",expectedStudentId);
                        intent.putExtra("allowAutoSubmit",allowAutoSubmit);
                        owner.startActivityForResult(intent, 7103);
                    }
                    catch(Exception ignoredLaunch) {
                        opening=false;outcome.complete(null,"LOGIN_OPEN_FAILED");
                        request(SchoolProtocol.ABORT_LAUNCH,new Bundle(),(a,b)->cleanupInternal((x,y)->{}));
                    }
                });
            });
        });
    }
    /** Silent recovery uses the existing bound school process without opening an Activity. */
    void recover(String expectedStudentId,Result result) {
        final Result outcome=once(result);
        main.post(()->{
            if(expectedStudentId==null || !expectedStudentId.matches("[A-Za-z0-9]{1,128}")) {outcome.complete(null,"INVALID_IDENTITY");return;}
            if(opening || active || cleaning || !foreground()) {outcome.complete(recoveryResult("not_started",false),null);return;}
            opening=true;lastSaveResult=null;
            final long attempt=++generation;
            cleanupInternal((ignored,error)->{
                if(attempt!=generation) {outcome.complete(recoveryResult("not_started",false),null);return;}
                // RECOVER has not been sent: a failed preserving cleanup cannot
                // have submitted this attempt's password. A later event may retry.
                if(error!=null) {opening=false;outcome.complete(recoveryResult("not_started",false),null);return;}
                automaticSession=true;
                connect((ready,connectionError)->{
                    if(attempt!=generation) {
                        outcome.complete(recoveryResult("not_started",false),null);
                        if(cleaning) {if(connectionError==null)closeRemote();else finishCleanup(connectionError);}
                        else cleanupInternal((a,b)->{});
                        return;
                    }
                    if(connectionError!=null || !foreground()) {
                        opening=false;
                        cleanupInternal((a,closeError)->outcome.complete(recoveryResult("not_started",false),null));
                        return;
                    }
                    Bundle args=new Bundle();args.putString("expectedStudentId",expectedStudentId);
                    request(SchoolProtocol.RECOVER,args,(data,recoverError)->{
                        if(attempt!=generation) {
                            // CLOSE resolves a pending recovery with its actual submission boundary.
                            if(recoverError!=null)outcome.complete(null,recoverError);
                            else {
                                boolean submitted=data==null || data.getBoolean("passwordSubmitted",true);
                                outcome.complete(recoveryResult(submitted?"unavailable":"not_started",submitted),null);
                            }
                            return;
                        }
                        opening=false;
                        String state=data==null?"":data.getString("outcome","");
                        if(recoverError==null && "landed".equals(state)) {
                            active=true;outcome.complete(data,null);return;
                        }
                        active=false;
                        cleanupInternal((a,closeError)->outcome.complete(data,closeError!=null?closeError:recoverError));
                    },SchoolBrowserSession.RECOVERY_TIMEOUT_MS+15_000);
                });
            });
        });
    }
    private boolean foreground() {
        Activity owner=activity.get();
        return owner!=null && !owner.isFinishing() && !owner.isDestroyed() && owner.hasWindowFocus();
    }
    private static Bundle recoveryResult(String outcome,boolean submitted) {
        Log.i("SchoolRecovery","stage=request result="+outcome+" submitted="+submitted);
        Bundle data=new Bundle();data.putString("outcome",outcome);data.putBoolean("passwordSubmitted",submitted);return data;
    }
    void cookies(String url, Result result) {
        main.post(()->{
            if(!isActive()) {result.complete(null,"LOGIN_NOT_ACTIVE");return;}
            if(!SchoolPolicy.allowedCookieUrl(url)) {result.complete(null,"URL_NOT_ALLOWED");return;}
            final long attempt=generation;
            Bundle data=new Bundle();data.putString("url",url);
            request(SchoolProtocol.COOKIES,data,(cookies,error)->{
                if(attempt!=generation || !isActive()) result.complete(null,"LOGIN_CANCELLED");
                else result.complete(cookies,error);
            });
        });
    }
    void status(String state,String text,Result result) {status(state,text,null,result);}
    void status(String state,String text,String verifiedStudentId,Result result) {
        main.post(()->{
            if(!isActive()) {result.complete(null,"LOGIN_NOT_ACTIVE");return;}
            Bundle data=new Bundle();data.putString("state",state);data.putString("message",text);
            if(verifiedStudentId!=null)data.putString("verifiedStudentId",verifiedStudentId);
            final long attempt=generation;
            request(SchoolProtocol.STATUS,data,(response,error)->{
                if(error==null && "success".equals(state) && attempt==generation)
                    lastSaveResult=currentSaveResult(attempt,generation,response==null?null:response.getString("saveResult"));
                result.complete(response,error);
            });
        });
    }
    static String currentSaveResult(long requestGeneration,long currentGeneration,String result) {
        if(requestGeneration!=currentGeneration)return null;
        return "not_requested".equals(result) || "no_candidate".equals(result)
            || "saved".equals(result) || "storage_failed".equals(result) ? result : null;
    }
    void savedAccount(Result result) {
        files.execute(()->{
            Bundle data=new Bundle();String error=null;
            try {data.putBoolean("enabled",!SchoolProfileFiles.credentialsCleanupRequested(context.getNoBackupFilesDir())
                && !SchoolProfileFiles.cleanupRequested(context.getNoBackupFilesDir()) && new SchoolCredentialVault(context).enabled());}
            catch(Exception ignored) {error="CREDENTIALS_UNAVAILABLE";}
            String outcome=error;main.post(()->{
                if(lastSaveResult!=null)data.putString("saveResult",lastSaveResult);
                result.complete(data,outcome);
            });
        });
    }
    void forgetSavedAccount(Result result) {
        main.post(()->{
            lastSaveResult=null;
            boolean notify=opening || active;
            ++generation;opening=false;
            ++credentialsClearGeneration;
            try {SchoolProfileFiles.requestCredentialsCleanup(context.getNoBackupFilesDir());}
            catch(Exception ignored) {result.complete(null,"CREDENTIALS_CLEANUP_FAILED");return;}
            if(notify)events.emit("cancelled",new Bundle());
            cleanupInternal(result);
        });
    }
    void cleanup(Result result) {
        main.post(()->{
            lastSaveResult=null;
            ++generation;opening=false;clearRequested=true;
            try { SchoolProfileFiles.requestCleanup(context.getNoBackupFilesDir()); }
            catch(Exception ignored) {result.complete(null,"PROFILE_CLEANUP_FAILED");cleanupInternal((a,b)->{});return;}
            cleanupInternal(result);
        });
    }
    void close(Result result) { main.post(()->{++generation;opening=false;cleanupInternal(result);}); }
    private void cleanupInternal(Result result) {
        if(Looper.myLooper()!=Looper.getMainLooper()) {main.post(()->cleanupInternal(result));return;}
        cleanupWaiters.add(result);
        if(cleaning) return;
        cleaning=true;active=false;
        if(remote!=null && binder!=null && binder.isBinderAlive()) {closeRemote();return;}
        if(bound && remote==null) return; // Existing connect callback will close after cancellation.
        List<Integer> live=schoolPids(context);
        if(live==null) {finishCleanup("PROCESS_STATE_UNKNOWN");return;}
        if(!live.isEmpty()) {
            connect((data,error)->{if(error!=null) finishCleanup(error);else closeRemote();});
        } else finishProfile();
    }
    private void closeRemote() {
        shutdownResult=(data,error)->{
            if(error!=null) {finishCleanup(error);return;}
            // CLOSE is acknowledged after the school browser is destroyed (and Activity.onDestroy for visible login).
            try {Activity owner=activity.get();if(owner!=null)owner.finishActivity(7103);}catch(Exception ignored){}
            detach();
            context.stopService(new Intent(context,SchoolSessionService.class));
            List<Integer> live=schoolPids(context);
            if(live==null || pid<=0) {finishCleanup("PROCESS_STATE_UNKNOWN");return;}
            if(live.contains(pid)) Process.killProcess(pid);
            awaitDeath(System.currentTimeMillis()+10000);
        };
        request(SchoolProtocol.CLOSE,new Bundle(),shutdownResult);
    }
    private void awaitDeath(long deadline) {
        awaitingDeath=true;
        List<Integer> live=schoolPids(context);
        if(live==null) {finishCleanup("PROCESS_STATE_UNKNOWN");return;}
        boolean binderDead=deathObserved || binder==null || !binder.isBinderAlive();
        boolean pidGone=pid==0 || !new java.io.File("/proc/"+pid).exists();
        if(binderDead && pidGone && live.isEmpty()) {finishProfile();return;}
        if(System.currentTimeMillis()>=deadline) {finishCleanup("PROCESS_EXIT_TIMEOUT");return;}
        main.postDelayed(()->awaitDeath(deadline),100);
    }
    private void finishProfile() {
        final boolean clear = clearRequested;
        final long credentialDeletion=credentialsClearGeneration;
        files.execute(()->{
            String error=null;
            try {
                List<Integer> live=schoolPids(context);
                if(live==null) throw new IllegalStateException();
                if(!live.isEmpty())throw new IllegalStateException("SCHOOL_PROCESS_ALIVE");
                // Delete credentials before acknowledging either persistent deletion marker.
                // A crash/failure leaves the marker for startup cleanup, so an old password cannot revive.
                if(clear || SchoolProfileFiles.cleanupRequested(context.getNoBackupFilesDir())
                    || SchoolProfileFiles.credentialsCleanupRequested(context.getNoBackupFilesDir())) {
                    new SchoolCredentialVault(context).forget();
                    SchoolProfileFiles.finishCredentialsCleanup(context.getNoBackupFilesDir());
                }
                SchoolProfileFiles.finishSession(context.getDataDir(),context.getCacheDir(),context.getNoBackupFilesDir(),!live.isEmpty(),clear);
            } catch(Exception ignored) {error="PROFILE_CLEANUP_FAILED";}
            String outcome=error;main.post(()->{
                // Logout can arrive while a preserving close is already finishing.
                // Do not resolve that logout until its stronger deletion is complete.
                if(outcome==null && (cleanupSuperseded(clear,clearRequested,credentialDeletion,credentialsClearGeneration)
                    || SchoolProfileFiles.credentialsCleanupRequested(context.getNoBackupFilesDir()))) {finishProfile();return;}
                finishCleanup(outcome);
            });
        });
    }
    static boolean cleanupSuperseded(boolean capturedClear,boolean currentClear,long capturedCredentials,long currentCredentials) {
        return (currentClear && !capturedClear) || capturedCredentials!=currentCredentials;
    }
    private void finishCleanup(String error) {
        cleaning=false;awaitingDeath=false;shutdownResult=null;
        if(error==null) detach();
        if(error==null) {remote=null;binder=null;pid=0;deathObserved=false;clearRequested=false;automaticSession=false;}
        List<Result> callbacks=new ArrayList<>(cleanupWaiters);cleanupWaiters.clear();
        for(Result callback:callbacks) callback.complete(new Bundle(),error);
    }
    private void connect(Result result) {
        if(bound || connectResult!=null) {result.complete(null,"SERVICE_BUSY");return;}
        connectResult=result;
        final long token=++connectionGeneration;
        connection=new ServiceConnection() {
            @Override public void onServiceConnected(ComponentName name,IBinder service) {
                if(token!=connectionGeneration) return;
                binder=service;remote=new Messenger(service);deathObserved=false;
                try {service.linkToDeath(()->main.post(()->{if(binder==service)died();}),0);}
                catch(Exception ignored) {died();return;}
                request(SchoolProtocol.HELLO,new Bundle(),(data,error)->{
                    if(token!=connectionGeneration) return;
                    if(error!=null) {finishConnection(error);return;}
                    int reported=data.getInt("pid",0);
                    List<Integer> live=schoolPids(context);
                    if(reported==Process.myPid() || live==null || !live.contains(reported)) {finishConnection("PROCESS_ID_INVALID");return;}
                    pid=reported;finishConnection(null);
                });
            }
            @Override public void onServiceDisconnected(ComponentName name) {if(token==connectionGeneration)died();}
            @Override public void onBindingDied(ComponentName name) {if(token==connectionGeneration)died();}
            @Override public void onNullBinding(ComponentName name) {if(token==connectionGeneration)finishConnection("SERVICE_UNAVAILABLE");}
        };
        try {
            bound=context.bindService(new Intent(context,SchoolSessionService.class),connection,Context.BIND_AUTO_CREATE);
            if(!bound) finishConnection("SERVICE_UNAVAILABLE");
            else main.postDelayed(()->{if(token==connectionGeneration && connectResult==result)finishConnection("SERVICE_TIMEOUT");},10000);
        } catch(Exception ignored) {finishConnection("SERVICE_UNAVAILABLE");}
    }
    private void finishConnection(String error) {
        Result callback=connectResult;connectResult=null;
        if(error!=null) detach();
        if(callback!=null) callback.complete(new Bundle(),error);
    }
    private void detach() {
        if(bound) {++connectionGeneration;try {context.unbindService(connection);}catch(Exception ignored){}bound=false;}
    }
    private void request(int command,Bundle data,Result result) {request(command,data,result,10_000);}
    private void request(int command,Bundle data,Result result,long timeoutMs) {
        if(remote==null) {result.complete(null,"SERVICE_UNAVAILABLE");return;}
        int request=++nextId;pending.put(request,result);
        Message message=Message.obtain(null,command);message.arg1=request;message.replyTo=receiver;message.setData(data);
        try {remote.send(message);}catch(Exception ignored){pending.remove(request);result.complete(null,"SERVICE_UNAVAILABLE");return;}
        main.postDelayed(()->{Result timed=pending.remove(request);if(timed!=null)timed.complete(null,"SCHOOL_REQUEST_TIMEOUT");},timeoutMs);
    }
    private boolean receive(Message message) {
        if(message.sendingUid!=Process.myUid()) return true;
        Bundle data=message.getData();
        if(message.what==SchoolProtocol.RESULT) {
            Result callback=pending.remove(message.arg1);
            if(callback!=null) callback.complete(data.getBundle("result"),data.getString("error"));
        } else if(message.what==SchoolProtocol.EVENT) {
            String event=data.getString("event","");
            if(event.equals("cancelled")) {
                active=false;close((ignored,error)->{});events.emit("cancelled",new Bundle());
            } else if(isActive() && (event.equals("landed") || event.equals("retry"))) events.emit(event,data);
        }
        return true;
    }
    private void died() {
        deathObserved=true;
        detach();
        if(cleaning) {
            Result connecting=connectResult;connectResult=null;
            if(connecting!=null) cleanupWaiters.add((data,error)->connecting.complete(null,"SCHOOL_PROCESS_EXITED"));
            Integer closeId=null;
            for(Map.Entry<Integer,Result> item:pending.entrySet()) if(item.getValue()==shutdownResult) closeId=item.getKey();
            if(closeId!=null) {Result callback=pending.remove(closeId);callback.complete(new Bundle(),null);}
            List<Result> interrupted=new ArrayList<>(pending.values());pending.clear();
            for(Result callback:interrupted)callback.complete(null,"SCHOOL_PROCESS_EXITED");
            if(!awaitingDeath) awaitDeath(System.currentTimeMillis()+10000);
            return;
        }
        boolean wasActive=active || opening, wasAutomatic=automaticSession;active=false;opening=false;
        if(wasActive && wasAutomatic)Log.i("SchoolRecovery","stage=process result=unavailable submission=unknown");
        finishConnection("SCHOOL_PROCESS_EXITED");
        List<Result> callbacks=new ArrayList<>(pending.values());pending.clear();
        for(Result callback:callbacks) callback.complete(null,"SCHOOL_PROCESS_EXITED");
        cleanupInternal((ignored,error)->{});
        if(wasActive && !wasAutomatic) events.emit("cancelled",new Bundle());
    }
    private static Result once(Result result) {
        java.util.concurrent.atomic.AtomicBoolean completed=new java.util.concurrent.atomic.AtomicBoolean();
        return (data,error)->{if(completed.compareAndSet(false,true))result.complete(data,error);};
    }
    static List<Integer> schoolPids(Context context) {
        ActivityManager manager=(ActivityManager)context.getSystemService(Context.ACTIVITY_SERVICE);
        if(manager==null) return null;
        List<ActivityManager.RunningAppProcessInfo> processes=manager.getRunningAppProcesses();
        if(processes==null) return null;
        List<Integer> result=new ArrayList<>();
        for(ActivityManager.RunningAppProcessInfo process:processes)
            if(process.uid==Process.myUid() && (context.getPackageName()+":school").equals(process.processName)) result.add(process.pid);
        return result;
    }
}
