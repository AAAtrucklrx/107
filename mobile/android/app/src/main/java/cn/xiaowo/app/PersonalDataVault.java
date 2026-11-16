package cn.xiaowo.app;

import android.content.Context;
import android.security.keystore.KeyGenParameterSpec;
import android.security.keystore.KeyProperties;
import android.util.AtomicFile;
import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.nio.ByteBuffer;
import java.nio.charset.CodingErrorAction;
import java.nio.charset.StandardCharsets;
import java.security.GeneralSecurityException;
import java.security.KeyStore;
import java.util.Arrays;
import java.util.UUID;
import javax.crypto.Cipher;
import javax.crypto.KeyGenerator;
import javax.crypto.SecretKey;
import javax.crypto.spec.GCMParameterSpec;

/** One account's encrypted display data. Credentials only bind an in-memory lease. */
final class PersonalDataVault {
    // Every vault and token plugin instance shares this lock; no opposite lock order is permitted.
    static final Object LOCK = new Object();
    private static final String ALIAS = "xiaowo.mobile.personal-data.v1";
    private static final String FILE = "xiaowo_personal_data.v1";
    private static final byte[] MAGIC = new byte[]{'X','W','P','D',1};
    private static final byte[] AAD = "cn.xiaowo.app:personal-data:v1".getBytes(StandardCharsets.UTF_8);
    private static final int MAX_RECORD = PersonalDataPolicy.MAX_BYTES + 65 + 5 + 12 + 16;
    private static String activeOwner, activeLease, activeToken;
    private final Context context;
    private final AtomicFile file;

    static final class OpenResult {
        final String lease, snapshot;
        OpenResult(String lease,String snapshot) { this.lease=lease;this.snapshot=snapshot; }
    }
    private static final class Record {
        final String owner,snapshot;
        Record(String owner,String snapshot) { this.owner=owner;this.snapshot=snapshot; }
    }

    PersonalDataVault(Context context) {
        this.context=context.getApplicationContext();
        this.file=new AtomicFile(new File(this.context.getNoBackupFilesDir(),FILE));
    }

    OpenResult open(String owner) throws Exception {
        PersonalDataPolicy.validateOwner(owner);
        synchronized (LOCK) {
            String token=new TokenVault(context).cacheBinding(owner);
            if (token==null) { clearLocked(context);throw new IllegalStateException("PERSONAL_DATA_STALE"); }
            Record record=readLocked();
            if ((activeOwner!=null && !activeOwner.equals(owner)) || (record!=null && !record.owner.equals(owner))) {
                clearLocked(context);record=null;
            }
            activeOwner=owner;activeLease=UUID.randomUUID().toString();activeToken=token;
            return new OpenResult(activeLease,record==null?null:record.snapshot);
        }
    }

    void replace(String owner,String lease,String snapshot) throws Exception {
        PersonalDataPolicy.validateOwner(owner);
        PersonalDataPolicy.validateSnapshot(snapshot);
        synchronized (LOCK) {
            String token=new TokenVault(context).cacheBinding(owner);
            if (lease==null || !lease.equals(activeLease) || !owner.equals(activeOwner) || token==null || !token.equals(activeToken))
                throw new IllegalStateException("PERSONAL_DATA_STALE");
            KeyStore store=keyStore();
            SecretKey key=(SecretKey)store.getKey(ALIAS,null);
            if (key==null) {
                KeyGenerator generator=KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES,"AndroidKeyStore");
                generator.init(new KeyGenParameterSpec.Builder(ALIAS,KeyProperties.PURPOSE_ENCRYPT|KeyProperties.PURPOSE_DECRYPT)
                    .setKeySize(256).setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                    .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE).setRandomizedEncryptionRequired(true).build());
                key=generator.generateKey();
            }
            Cipher cipher=Cipher.getInstance("AES/GCM/NoPadding");
            cipher.init(Cipher.ENCRYPT_MODE,key);cipher.updateAAD(AAD);
            byte[] plaintext=(owner+"\n"+snapshot).getBytes(StandardCharsets.UTF_8);
            byte[] encrypted;
            try { encrypted=cipher.doFinal(plaintext); }
            finally { Arrays.fill(plaintext,(byte)0); }
            byte[] record=ByteBuffer.allocate(MAGIC.length+cipher.getIV().length+encrypted.length)
                .put(MAGIC).put(cipher.getIV()).put(encrypted).array();
            FileOutputStream output=null;
            try {
                output=file.startWrite();output.write(record);file.finishWrite(output);
            } catch (Exception error) { if(output!=null)file.failWrite(output);throw error; }
        }
    }

    void clear() throws Exception { synchronized (LOCK) { clearLocked(context); } }

    static void clearLocked(Context context) throws Exception {
        // Revoke the lease before attempting any I/O, even if deletion fails.
        activeOwner=null;activeLease=null;activeToken=null;
        Exception failure=null;
        try {
            KeyStore store=keyStore();
            if(store.containsAlias(ALIAS))store.deleteEntry(ALIAS);
        } catch(Exception error) { failure=error; }
        File base=new File(context.getNoBackupFilesDir(),FILE);
        new AtomicFile(base).delete();
        if(base.exists() || new File(base.getPath()+".new").exists() || new File(base.getPath()+".bak").exists())
            failure=new IOException("PERSONAL_DATA_CLEAR_FAILED");
        if(failure!=null)throw failure;
    }

    private Record readLocked() throws Exception {
        File base=file.getBaseFile();
        if(!base.exists() && !new File(base.getPath()+".bak").exists())return null;
        try {
            byte[] record;
            try(FileInputStream input=file.openRead();ByteArrayOutputStream output=new ByteArrayOutputStream()) {
                byte[] buffer=new byte[8192];int count;
                while((count=input.read(buffer))!=-1) {
                    if(output.size()+count>MAX_RECORD)throw new GeneralSecurityException("INVALID_RECORD");
                    output.write(buffer,0,count);
                }
                record=output.toByteArray();
            }
            if(record.length<33 || !Arrays.equals(MAGIC,Arrays.copyOfRange(record,0,5)))throw new GeneralSecurityException("INVALID_RECORD");
            SecretKey key=(SecretKey)keyStore().getKey(ALIAS,null);
            if(key==null)throw new GeneralSecurityException("KEY_MISSING");
            Cipher cipher=Cipher.getInstance("AES/GCM/NoPadding");
            cipher.init(Cipher.DECRYPT_MODE,key,new GCMParameterSpec(128,Arrays.copyOfRange(record,5,17)));cipher.updateAAD(AAD);
            byte[] plaintext=cipher.doFinal(Arrays.copyOfRange(record,17,record.length));
            String value;
            try {
                value=StandardCharsets.UTF_8.newDecoder().onMalformedInput(CodingErrorAction.REPORT)
                    .onUnmappableCharacter(CodingErrorAction.REPORT).decode(ByteBuffer.wrap(plaintext)).toString();
            } finally { Arrays.fill(plaintext,(byte)0); }
            if(value.length()<65 || value.charAt(64)!='\n')throw new GeneralSecurityException("INVALID_RECORD");
            return new Record(PersonalDataPolicy.validateOwner(value.substring(0,64)),PersonalDataPolicy.validateSnapshot(value.substring(65)));
        } catch(Exception ignored) { clearLocked(context);return null; }
    }

    private static KeyStore keyStore() throws Exception {
        KeyStore store=KeyStore.getInstance("AndroidKeyStore");store.load(null);return store;
    }
}
