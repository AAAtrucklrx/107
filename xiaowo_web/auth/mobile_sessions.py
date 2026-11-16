"""Versioned remembered devices; no plaintext identity or refresh credentials."""
from __future__ import annotations

import hashlib
import hmac
import logging
import re
import secrets
import time

from xiaowo_web.auth.models import Principal
from xiaowo_web.errors import ApiError

ACCESS_SECONDS = 12 * 3600
IDLE_SECONDS = 30 * 86400
ABSOLUTE_SECONDS = 90 * 86400
RETRY_SECONDS = 60
_SECRET = re.compile(r'^[A-Za-z0-9_-]{43}$')
_REQUEST = re.compile(r'^[A-Za-z0-9_-]{16,128}$')


def digest(value):
    return hashlib.sha256(value.encode()).hexdigest()


def unauthorized():
    return ApiError(401, 'AUTH_REQUIRED', '设备登录已失效，请重新登录学校账号。')


class RememberedDevices:
    """Mixin sharing MobileAuth's encryption, lock and transaction boundary."""

    def initialize_devices(self, conn):
        conn.executescript('''
          CREATE TABLE IF NOT EXISTS mobile_devices (
            device_id TEXT PRIMARY KEY, owner_hash TEXT NOT NULL, sealed TEXT,
            absolute_expires_at REAL NOT NULL, idle_expires_at REAL NOT NULL,
            revoked INTEGER NOT NULL DEFAULT 0, revision INTEGER NOT NULL DEFAULT 0);
          CREATE INDEX IF NOT EXISTS mobile_device_owner ON mobile_devices(owner_hash);
          CREATE TABLE IF NOT EXISTS mobile_access (
            token_hash TEXT PRIMARY KEY, device_id TEXT NOT NULL, expires_at REAL NOT NULL);
          CREATE INDEX IF NOT EXISTS mobile_access_device ON mobile_access(device_id);
          CREATE TABLE IF NOT EXISTS mobile_refresh (
            token_hash TEXT PRIMARY KEY, device_id TEXT NOT NULL, used_at REAL,
            request_hash TEXT, reply TEXT, retry_until REAL);
          CREATE INDEX IF NOT EXISTS mobile_refresh_device ON mobile_refresh(device_id);
          CREATE TABLE IF NOT EXISTS mobile_upgrades (
            token_hash TEXT PRIMARY KEY, request_hash TEXT NOT NULL,
            device_id TEXT NOT NULL, reply TEXT NOT NULL, expires_at REAL NOT NULL);
        ''')

    def _owner_hash(self, student_id):
        return hmac.new(self.settings.mobile_vault_key.encode(), ('owner:' + student_id).encode(), hashlib.sha256).hexdigest()

    def _active_device(self, conn, device_id):
        row = conn.execute('SELECT * FROM mobile_devices WHERE device_id=?', (device_id,)).fetchone()
        now = time.time()
        if not row or row['revoked'] or min(row['absolute_expires_at'], row['idle_expires_at']) <= now:
            return None
        return row

    def _device_payload(self, row):
        return self._open(row['sealed'], 'device:' + row['device_id']) if row else None

    def _device_principal(self, row, payload):
        sid = payload['principal_id']
        return Principal(sid, 'cas', payload['profile'], sid in self.settings.admin_ids, row['device_id'])

    def _session_view(self, row, payload):
        from xiaowo_web.api.routers.auth import _session_payload
        session = _session_payload(self._device_principal(row, payload), '')
        session['session_version'] = 2
        session['connections'] = payload.get('connections') or {
            'jw': {'status': 'unknown', 'checked_at': None}, 'young': {'status': 'unknown', 'checked_at': None}}
        session['jw_session'] = session['connections']['jw']['status'] == 'connected'
        session['jw_identity'] = {k: payload['profile'].get(k, '') for k in ('student_id', 'name', 'major', 'grade', 'college')}
        return session

    def _issue_pair(self, conn, row, payload):
        now = time.time()
        access, refresh = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
        idle = min(now + IDLE_SECONDS, row['absolute_expires_at'])
        expires = min(now + ACCESS_SECONDS, idle)
        conn.execute('UPDATE mobile_devices SET idle_expires_at=? WHERE device_id=?', (idle, row['device_id']))
        conn.execute('INSERT INTO mobile_access VALUES (?,?,?)', (digest(access), row['device_id'], expires))
        conn.execute('INSERT INTO mobile_refresh(token_hash,device_id) VALUES (?,?)', (digest(refresh), row['device_id']))
        return {'access_token': access, 'token_type': 'Bearer', 'expires_in': max(0, int(expires-now)),
                'expires_at': expires, 'refresh_token': refresh,
                'refresh_expires_at': row['absolute_expires_at'], 'refresh_idle_expires_at': idle,
                'session_version': 2, 'session': self._session_view(row, payload),
                'offline_expires_at': min(now + IDLE_SECONDS, row['absolute_expires_at'])}

    def _insert_device(self, conn, payload):
        now = time.time()
        payload = dict(payload)
        payload['connection_generation'] = payload.get('connection_generation') or secrets.token_urlsafe(18)
        payload['connections'] = {'jw': {'status': 'connected', 'checked_at': now},
                                  'young': {'status': 'unknown', 'checked_at': None}}
        device_id = 'mobile2:' + secrets.token_urlsafe(24)
        conn.execute('INSERT INTO mobile_devices VALUES (?,?,?,?,?,0,0)',
                     (device_id, self._owner_hash(payload['principal_id']), self._seal(payload, 'device:' + device_id),
                      now + ABSOLUTE_SECONDS, now + IDLE_SECONDS))
        row = self._active_device(conn, device_id)
        return self._issue_pair(conn, row, payload)

    def resolve_device(self, token):
        with self._lock, self._connect() as conn:
            access = conn.execute('SELECT * FROM mobile_access WHERE token_hash=?', (digest(token),)).fetchone()
            if not access or access['expires_at'] <= time.time():
                return None
            row = self._active_device(conn, access['device_id'])
            payload = self._device_payload(row)
            if not payload:
                return None
            principal = self._device_principal(row, payload)
            return principal, {**payload, 'session_version': 2, '_device_revision': row['revision']}

    def device_session(self, token):
        with self._lock, self._connect() as conn:
            access = conn.execute('SELECT * FROM mobile_access WHERE token_hash=?', (digest(token),)).fetchone()
            if not access or access['expires_at'] <= time.time():
                raise unauthorized()
            row = self._active_device(conn, access['device_id'])
            payload = self._device_payload(row)
            if not payload:
                raise unauthorized()
            return self._session_view(row, payload)

    def _revoke_device(self, conn, device_id):
        conn.execute('UPDATE mobile_devices SET revoked=1,sealed=NULL,revision=revision+1 WHERE device_id=?', (device_id,))
        conn.execute('UPDATE mobile_refresh SET reply=NULL WHERE device_id=?', (device_id,))
        conn.execute('DELETE FROM mobile_upgrades WHERE device_id=?', (device_id,))

    def refresh_device(self, refresh, request_id):
        if not _SECRET.fullmatch(refresh) or not _REQUEST.fullmatch(request_id):
            raise unauthorized()
        failure = False
        with self._lock, self._connect() as conn:
            conn.execute('BEGIN IMMEDIATE')
            previous = conn.execute('SELECT * FROM mobile_refresh WHERE token_hash=?', (digest(refresh),)).fetchone()
            row = self._active_device(conn, previous['device_id']) if previous else None
            payload = self._device_payload(row)
            if not previous or not payload:
                raise unauthorized()
            if previous['used_at'] is not None:
                if previous['request_hash'] == digest(request_id):
                    if previous['retry_until'] > time.time() and previous['reply']:
                        reply = self._open(previous['reply'], 'retry:' + digest(refresh))
                        if reply:
                            return reply
                    raise unauthorized()
                # Commit revocation before returning the replay error.
                self._revoke_device(conn, row['device_id'])
                failure = True
            else:
                reply = self._issue_pair(conn, row, payload)
                conn.execute('UPDATE mobile_refresh SET used_at=?,request_hash=?,reply=?,retry_until=? WHERE token_hash=?',
                             (time.time(), digest(request_id), self._seal(reply, 'retry:' + digest(refresh)),
                              time.time() + RETRY_SECONDS, digest(refresh)))
        if failure:
            raise unauthorized()
        return reply

    def cached_upgrade(self, token, request_id):
        with self._lock, self._connect() as conn:
            row = conn.execute('SELECT * FROM mobile_upgrades WHERE token_hash=?', (digest(token),)).fetchone()
            if (row and row['request_hash'] == digest(request_id) and row['expires_at'] > time.time()
                    and self._active_device(conn, row['device_id'])):
                return self._open(row['reply'], 'upgrade:' + digest(token))
        return None

    def upgrade_device(self, token, request_id, cookies):
        if not _REQUEST.fullmatch(request_id):
            raise unauthorized()
        cookies = self.validate_cookies(cookies, stored=True)
        with self._lock, self._connect() as conn:
            conn.execute('BEGIN IMMEDIATE')
            old = conn.execute('SELECT * FROM mobile_sessions WHERE token_hash=?', (digest(token),)).fetchone()
            if not old or old['revoked'] or old['expires_at'] <= time.time():
                raise unauthorized()
            payload = self._open(old['sealed'], 'session:' + old['session_id'])
            if not payload or payload.get('auth_mode') != 'cas':
                raise unauthorized()
            payload['cookies'] = cookies
            reply = self._insert_device(conn, payload)
            access = conn.execute('SELECT device_id FROM mobile_access WHERE token_hash=?', (digest(reply['access_token']),)).fetchone()
            conn.execute('UPDATE mobile_sessions SET revoked=1,sealed=NULL WHERE token_hash=?', (digest(token),))
            conn.execute('INSERT INTO mobile_upgrades VALUES (?,?,?,?,?)',
                         (digest(token), digest(request_id), access['device_id'],
                          self._seal(reply, 'upgrade:' + digest(token)), time.time() + RETRY_SECONDS))
            return reply

    def revoke_device(self, token):
        with self._lock, self._connect() as conn:
            row = conn.execute('SELECT device_id FROM mobile_access WHERE token_hash=?', (digest(token),)).fetchone()
            if not row:
                return None
            self._revoke_device(conn, row['device_id'])
            return row['device_id']

    def revoke_all_devices(self, token):
        resolved = self.resolve_device(token)
        if not resolved:
            raise unauthorized()
        principal = resolved[0]
        revoked = []
        with self._lock, self._connect() as conn:
            for row in conn.execute('SELECT device_id FROM mobile_devices WHERE owner_hash=? AND revoked=0', (self._owner_hash(principal.principal_id),)).fetchall():
                self._revoke_device(conn, row['device_id'])
                revoked.append(row['device_id'])
            # Legacy payloads are encrypted; compare only inside the server, never export them.
            for row in conn.execute('SELECT * FROM mobile_sessions WHERE revoked=0').fetchall():
                payload = self._open(row['sealed'], 'session:' + row['session_id'])
                if payload and payload.get('auth_mode') == 'cas' and payload.get('principal_id') == principal.principal_id:
                    conn.execute('UPDATE mobile_sessions SET revoked=1,sealed=NULL WHERE token_hash=?', (row['token_hash'],))
                    revoked.append(row['session_id'])
        return revoked

    def update_connection(self, token, revision, service, status, cookies=None):
        return self.update_connection_snapshot(token, revision, service, status, cookies) is not None

    def update_connection_snapshot(self, token, revision, service, status, cookies=None, *, baseline=None):
        """One transactional re-read may rebase changes to unrelated fields.

        The access token still binds the live device. Cookies, generation,
        identity and the target connection must all match the request baseline
        before accepting a stale revision; a real conflict is never retried.
        """
        if (service not in {'jw', 'young'}
                or status not in {'connected', 'unknown', 'reconnect_required', None}
                or (status is None and cookies is None)):
            return None
        clean = self.validate_cookies(cookies, stored=True) if cookies is not None else None
        with self._lock, self._connect() as conn:
            conn.execute('BEGIN IMMEDIATE')
            access = conn.execute('SELECT * FROM mobile_access WHERE token_hash=?', (digest(token),)).fetchone()
            if not access or access['expires_at'] <= time.time():
                return None
            row = self._active_device(conn, access['device_id'])
            payload = self._device_payload(row)
            if not payload:
                return None
            if baseline is not None and any(payload.get(key) != baseline.get(key)
                                            for key in ('principal_id', 'connection_generation')):
                logging.getLogger(__name__).info('School cookie persistence result=generation_conflict')
                return None
            rebased = row['revision'] != revision
            if rebased and (baseline is None or baseline.get('_device_revision') != revision
                    or self.validate_cookies(payload['cookies'], stored=True) != self.validate_cookies(baseline['cookies'], stored=True)
                    or payload['connections'].get(service) != baseline['connections'].get(service)):
                logging.getLogger(__name__).info('School cookie persistence result=revision_conflict')
                return None
            if status is not None:
                payload['connections'][service] = {'status': status, 'checked_at': time.time()}
            if clean is not None:
                payload['cookies'] = clean
            conn.execute('UPDATE mobile_devices SET sealed=?,revision=revision+1 WHERE device_id=? AND revision=?',
                         (self._seal(payload, 'device:' + row['device_id']), row['device_id'], row['revision']))
            logging.getLogger(__name__).info('School cookie persistence result=%s', 'rebased' if rebased else 'saved')
            return {**payload, '_device_revision': row['revision'] + 1}

    def prune_devices(self, conn, now):
        rows = conn.execute('SELECT device_id FROM mobile_devices WHERE absolute_expires_at<=? OR idle_expires_at<=?', (now, now)).fetchall()
        for row in rows:
            self._revoke_device(conn, row['device_id'])
        # An offline device may still hold an old expired access token when it
        # logs out. Keep its hash→device mapping while refresh remains live, so
        # logout can revoke the whole device without first renewing credentials.
        conn.execute('''DELETE FROM mobile_access WHERE expires_at<? AND
                     device_id NOT IN (SELECT device_id FROM mobile_devices WHERE revoked=0)''', (now - 86400,))
        conn.execute('UPDATE mobile_refresh SET reply=NULL WHERE retry_until<=?', (now,))
        conn.execute('DELETE FROM mobile_upgrades WHERE expires_at<=?', (now,))
        conn.execute('DELETE FROM mobile_refresh WHERE device_id IN (SELECT device_id FROM mobile_devices WHERE revoked=1)')
        conn.execute('DELETE FROM mobile_devices WHERE absolute_expires_at<? OR idle_expires_at<?', (now-86400, now-86400))
