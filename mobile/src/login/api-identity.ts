const PREVIOUS_API_BASE = 'https://150.158.32.37/api/v1';
const OFFICIAL_API_BASE = 'https://xn--fiqy8y78zk5k.com/api/v1';

/** Only this verified deployment moved; similar hosts and alternate ports are unrelated. */
export function canMigrateApiBase(previous: string, current: string): boolean {
  return previous === PREVIOUS_API_BASE && current === OFFICIAL_API_BASE;
}

/** Keep the existing cache namespace while the actual request endpoint moves to the domain.
 * This avoids a non-atomic rewrite of the independent credential and personal-data vaults.
 * CredentialPolicy.owner on Android must use the same exact namespace mapping.
 */
export async function credentialOwner(apiBase: string, studentId: string): Promise<string> {
  const namespace = apiBase === OFFICIAL_API_BASE ? PREVIOUS_API_BASE : apiBase;
  const digest = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(`${namespace}:cas:${studentId}`));
  return [...new Uint8Array(digest)].map(byte => byte.toString(16).padStart(2, '0')).join('');
}
