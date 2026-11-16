package cn.xiaowo.app;

import static org.junit.Assert.*;
import java.io.IOException;
import java.nio.ByteBuffer;
import java.util.Arrays;
import org.junit.Test;

public class SchoolCredentialPolicyTest {
    @Test public void verifiesAccountWithoutChangingPassword() throws Exception {
        String password = "  synthetic 密码\\\"!  ";
        assertArrayEquals(new String[]{"PB20999999", "pb20999999", password},
            SchoolCredentialPolicy.decode(SchoolCredentialPolicy.encode("PB20999999", "pb20999999", password)));
    }
    @Test public void rejectsWrongAccountAndUnboundedInput() {
        for (String username : new String[]{"PB20000000", " PB20999999", "PB20999999@ustc.edu.cn", "PB20999999\n", ""})
            assertThrows(IllegalArgumentException.class, () -> SchoolCredentialPolicy.validate("PB20999999", username, "synthetic"));
        assertThrows(IllegalArgumentException.class, () -> SchoolCredentialPolicy.validate("PB20999999", "PB20999999", ""));
        assertThrows(IllegalArgumentException.class, () -> SchoolCredentialPolicy.validate("PB20999999", "PB20999999", "a".repeat(4097)));
        assertThrows(IllegalArgumentException.class, () -> SchoolCredentialPolicy.validate("PB20999999", "PB20999999", "a\0b"));
        assertThrows(IllegalArgumentException.class, () -> SchoolCredentialPolicy.validate("PB20999999", "PB20999999", "a\uD800b"));
    }
    @Test public void rejectsTruncationExtraBytesAndHostileLengths() throws Exception {
        byte[] encoded = SchoolCredentialPolicy.encode("PB20999999", "PB20999999", "synthetic");
        assertThrows(IOException.class, () -> SchoolCredentialPolicy.decode(Arrays.copyOf(encoded, encoded.length - 1)));
        assertThrows(IOException.class, () -> SchoolCredentialPolicy.decode(Arrays.copyOf(encoded, encoded.length + 1)));
        assertThrows(IOException.class, () -> SchoolCredentialPolicy.decode(ByteBuffer.allocate(4).putInt(Integer.MAX_VALUE).array()));
        assertThrows(IOException.class, () -> SchoolCredentialPolicy.decode(new byte[SchoolCredentialPolicy.MAX_PLAINTEXT_BYTES + 1]));
    }
    @Test public void storageFailureIsNotEvidenceOfBadCredentials() {
        assertFalse(SchoolCredentialVault.isCorruptRecord(new IOException("temporary failure")));
        assertFalse(SchoolCredentialVault.isCorruptRecord(new java.security.KeyStoreException("temporary failure")));
        assertTrue(SchoolCredentialVault.isCorruptRecord(new javax.crypto.AEADBadTagException("tampered")));
    }
    @Test public void rejectsInvalidUtf8RatherThanChangingThePassword() {
        byte[] bytes = ByteBuffer.allocate(16).putInt(1).put((byte) 'A').putInt(1).put((byte) 'a')
            .putInt(2).put((byte) 0xC3).put((byte) 0x28).array();
        assertThrows(IOException.class, () -> SchoolCredentialPolicy.decode(bytes));
    }
}
