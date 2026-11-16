package cn.xiaowo.app;

import android.app.Application;
import android.content.Context;
import android.security.keystore.KeyGenParameterSpec;
import android.security.keystore.KeyPermanentlyInvalidatedException;
import android.security.keystore.KeyProperties;
import android.util.AtomicFile;
import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.FileInputStream;
import java.io.FileOutputStream;
import java.io.IOException;
import java.io.RandomAccessFile;
import java.nio.ByteBuffer;
import java.nio.channels.FileLock;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.security.KeyStore;
import java.util.Arrays;
import javax.crypto.AEADBadTagException;
import javax.crypto.Cipher;
import javax.crypto.KeyGenerator;
import javax.crypto.SecretKey;
import javax.crypto.spec.GCMParameterSpec;

/** School passwords stay in the isolated school process and an independent no-backup ciphertext. */
final class SchoolCredentialVault {
    static final String ALIAS = "xiaowo.mobile.school-credentials.v1";
    static final String FILE = "xiaowo_school_credentials.v1";
    private static final Object PROCESS_LOCK = new Object();
    private static final byte[] MAGIC = new byte[]{'X', 'W', 'S', 'C', 1};
    private static final byte[] AAD = "cn.xiaowo.app:school-credentials:v1".getBytes(StandardCharsets.UTF_8);
    private static final int MAX_RECORD = SchoolCredentialPolicy.MAX_PLAINTEXT_BYTES + 33;
    private final Context context;
    private final AtomicFile file;
    private final File lockFile;

    static final class Saved {
        final String studentId, username, password;
        Saved(String studentId, String username, String password) {
            this.studentId = studentId; this.username = username; this.password = password;
        }
    }

    SchoolCredentialVault(Context context) {
        this.context = context.getApplicationContext();
        File directory = this.context.getNoBackupFilesDir();
        file = new AtomicFile(new File(directory, FILE));
        lockFile = new File(directory, FILE + ".lock");
    }

    /** Presence only: the main app never decrypts the account or password. */
    boolean enabled() throws Exception { return locked(() -> exists()); }

    /** Call only after a successful school login confirms this exact account. */
    void save(String studentId, String username, String password) throws Exception {
        requireSchoolProcess();
        SchoolCredentialPolicy.validate(studentId, username, password);
        locked(() -> {
            SecretKey key = (SecretKey) keyStore().getKey(ALIAS, null);
            if (key == null) {
                KeyGenerator generator = KeyGenerator.getInstance(KeyProperties.KEY_ALGORITHM_AES, "AndroidKeyStore");
                generator.init(new KeyGenParameterSpec.Builder(ALIAS, KeyProperties.PURPOSE_ENCRYPT | KeyProperties.PURPOSE_DECRYPT)
                    .setKeySize(256).setBlockModes(KeyProperties.BLOCK_MODE_GCM)
                    .setEncryptionPaddings(KeyProperties.ENCRYPTION_PADDING_NONE).setRandomizedEncryptionRequired(true).build());
                key = generator.generateKey();
            }
            Cipher cipher = Cipher.getInstance("AES/GCM/NoPadding");
            cipher.init(Cipher.ENCRYPT_MODE, key); cipher.updateAAD(AAD);
            byte[] plaintext = SchoolCredentialPolicy.encode(studentId, username, password);
            byte[] encrypted;
            try { encrypted = cipher.doFinal(plaintext); }
            finally { Arrays.fill(plaintext, (byte) 0); }
            byte[] record = ByteBuffer.allocate(MAGIC.length + cipher.getIV().length + encrypted.length)
                .put(MAGIC).put(cipher.getIV()).put(encrypted).array();
            FileOutputStream output = null;
            try {
                output = file.startWrite(); output.write(record); output.getFD().sync(); file.finishWrite(output); output = null;
                if (!file.getBaseFile().isFile() || new File(file.getBaseFile().getPath() + ".new").exists())
                    throw new IOException("SCHOOL_CREDENTIAL_WRITE_FAILED");
            }
            catch (Exception error) { if (output != null) file.failWrite(output); throw error; }
            return null;
        });
    }

    Saved get() throws Exception {
        requireSchoolProcess();
        return locked(() -> {
            if (!exists()) return null;
            try {
                byte[] record = readRecord();
                if (record.length < 33 || !Arrays.equals(MAGIC, Arrays.copyOfRange(record, 0, MAGIC.length)))
                    throw new InvalidRecord();
                SecretKey key = (SecretKey) keyStore().getKey(ALIAS, null);
                if (key == null) throw new InvalidRecord();
                Cipher cipher = Cipher.getInstance("AES/GCM/NoPadding");
                cipher.init(Cipher.DECRYPT_MODE, key, new GCMParameterSpec(128, Arrays.copyOfRange(record, 5, 17)));
                cipher.updateAAD(AAD);
                byte[] plaintext = cipher.doFinal(Arrays.copyOfRange(record, 17, record.length));
                try {
                    String[] values;
                    try { values = SchoolCredentialPolicy.decode(plaintext); }
                    catch (IOException error) { throw new InvalidRecord(); }
                    return new Saved(values[0], values[1], values[2]);
                } finally { Arrays.fill(plaintext, (byte) 0); }
            } catch (Exception error) {
                if (!isCorruptRecord(error)) throw error;
                forgetLocked();
                return null;
            }
        });
    }

    /** The main process stops the school process before forgetting, preventing a late save. */
    void forget() throws Exception { locked(() -> { forgetLocked(); return null; }); }

    private void requireSchoolProcess() {
        if (!(context.getPackageName() + ":school").equals(Application.getProcessName()))
            throw new SecurityException("SCHOOL_PROCESS_REQUIRED");
    }

    private boolean exists() { return file.getBaseFile().isFile() || new File(file.getBaseFile().getPath() + ".bak").isFile(); }

    private byte[] readRecord() throws IOException, InvalidRecord {
        try (FileInputStream input = file.openRead(); ByteArrayOutputStream bytes = new ByteArrayOutputStream()) {
            byte[] buffer = new byte[1024]; int count;
            while ((count = input.read(buffer)) != -1) {
                if (bytes.size() + count > MAX_RECORD) throw new InvalidRecord();
                bytes.write(buffer, 0, count);
            }
            return bytes.toByteArray();
        }
    }

    private void forgetLocked() throws Exception {
        Exception failure = null;
        try { KeyStore store = keyStore(); if (store.containsAlias(ALIAS)) store.deleteEntry(ALIAS); }
        catch (Exception error) { failure = error; }
        file.delete();
        File base = file.getBaseFile();
        if (base.exists() || new File(base.getPath() + ".new").exists() || new File(base.getPath() + ".bak").exists())
            failure = new IOException("SCHOOL_CREDENTIAL_DELETE_FAILED");
        if (failure != null) throw failure;
    }

    static boolean isCorruptRecord(Exception error) {
        return error instanceof InvalidRecord || error instanceof AEADBadTagException
            || error instanceof KeyPermanentlyInvalidatedException;
    }

    private interface Operation<T> { T run() throws Exception; }
    private <T> T locked(Operation<T> operation) throws Exception {
        synchronized (PROCESS_LOCK) {
            try {
                if (Files.isSymbolicLink(lockFile.toPath()) || Files.isSymbolicLink(file.getBaseFile().toPath()))
                    throw new IOException("SCHOOL_CREDENTIAL_PATH_INVALID");
                try (RandomAccessFile lock = new RandomAccessFile(lockFile, "rw"); FileLock ignored = lock.getChannel().lock()) {
                    return operation.run();
                }
            } catch (Exception error) {
                // Provider, I/O and serialization messages never cross the plugin/UI boundary.
                // Temporary storage failures preserve the previous ciphertext for a later retry.
                throw new IOException("SCHOOL_CREDENTIAL_STORAGE_UNAVAILABLE");
            }
        }
    }

    private static KeyStore keyStore() throws Exception { KeyStore store = KeyStore.getInstance("AndroidKeyStore"); store.load(null); return store; }
    private static final class InvalidRecord extends Exception {}
}
