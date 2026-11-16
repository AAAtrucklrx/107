package cn.xiaowo.app;

import java.io.ByteArrayInputStream;
import java.io.ByteArrayOutputStream;
import java.io.DataInputStream;
import java.io.DataOutputStream;
import java.io.IOException;
import java.nio.ByteBuffer;
import java.nio.charset.CodingErrorAction;
import java.nio.charset.StandardCharsets;
import java.util.Arrays;

/** Bounded serialization and identity checks, shared by the vault and its offline tests. */
final class SchoolCredentialPolicy {
    static final int MAX_PLAINTEXT_BYTES = 16_912;
    private SchoolCredentialPolicy() {}

    static void validate(String studentId, String username, String password) {
        if (studentId == null || username == null || password == null
            || !studentId.matches("[A-Za-z0-9]{1,128}")
            || !username.matches("[A-Za-z0-9]{1,128}")
            || !studentId.equalsIgnoreCase(username)
            || password.isEmpty() || password.length() > 4096 || password.indexOf('\0') >= 0
            || !StandardCharsets.UTF_8.newEncoder().canEncode(password)) {
            throw new IllegalArgumentException("INVALID_SCHOOL_CREDENTIALS");
        }
    }

    static byte[] encode(String studentId, String username, String password) throws IOException {
        validate(studentId, username, password);
        ByteArrayOutputStream bytes = new ByteArrayOutputStream();
        try (DataOutputStream output = new DataOutputStream(bytes)) {
            write(output, studentId); write(output, username); write(output, password);
        }
        return bytes.toByteArray();
    }

    static String[] decode(byte[] plaintext) throws IOException {
        if (plaintext.length > MAX_PLAINTEXT_BYTES) throw new IOException("INVALID_SCHOOL_RECORD");
        try (DataInputStream input = new DataInputStream(new ByteArrayInputStream(plaintext))) {
            String studentId = read(input, 128), username = read(input, 128), password = read(input, 16_384);
            if (input.available() != 0) throw new IOException("INVALID_SCHOOL_RECORD");
            validate(studentId, username, password);
            return new String[]{studentId, username, password};
        } catch (IllegalArgumentException error) {
            throw new IOException("INVALID_SCHOOL_RECORD");
        }
    }

    private static void write(DataOutputStream output, String value) throws IOException {
        byte[] encoded = value.getBytes(StandardCharsets.UTF_8);
        try { output.writeInt(encoded.length); output.write(encoded); }
        finally { Arrays.fill(encoded, (byte) 0); }
    }

    private static String read(DataInputStream input, int maximum) throws IOException {
        int length = input.readInt();
        if (length <= 0 || length > maximum || length > input.available()) throw new IOException("INVALID_SCHOOL_RECORD");
        byte[] encoded = new byte[length];
        try {
            input.readFully(encoded);
            return StandardCharsets.UTF_8.newDecoder().onMalformedInput(CodingErrorAction.REPORT)
                .onUnmappableCharacter(CodingErrorAction.REPORT).decode(ByteBuffer.wrap(encoded)).toString();
        } finally { Arrays.fill(encoded, (byte) 0); }
    }
}
