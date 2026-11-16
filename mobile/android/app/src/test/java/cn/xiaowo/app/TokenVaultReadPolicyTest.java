package cn.xiaowo.app;
import static org.junit.Assert.*;
import java.io.IOException;
import java.security.KeyStoreException;
import java.security.GeneralSecurityException;
import javax.crypto.AEADBadTagException;
import org.json.JSONException;
import org.junit.Test;

public class TokenVaultReadPolicyTest {
 @Test public void transientStorageAndKeystoreErrorsMustNotEraseTheOnlyCredentialCopy() {
  assertFalse(TokenVault.isCorruptRecord(new IOException("unavailable")));
  assertFalse(TokenVault.isCorruptRecord(new KeyStoreException("temporarily unavailable")));
  assertFalse(TokenVault.isCorruptRecord(new GeneralSecurityException("provider unavailable")));
 }
 @Test public void confirmedMalformedOrTamperedRecordsAreDiscarded() {
  assertTrue(TokenVault.isCorruptRecord(new IllegalArgumentException("invalid structure")));
  assertTrue(TokenVault.isCorruptRecord(new JSONException("invalid JSON")));
  assertTrue(TokenVault.isCorruptRecord(new AEADBadTagException("tampered")));
  assertTrue(TokenVault.isCorruptRecord(new ClassCastException("invalid preference type")));
 }
}
