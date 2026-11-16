"""Reuse an existing school SSO through normal HTTPS redirects only.

A password, SMS or interactive challenge page is returned to the user; this
module never submits forms or manufactures a school ticket.
"""
from time import monotonic
from urllib.parse import quote, urljoin, urlsplit

SERVICE = 'https://jw.ustc.edu.cn/ucas-sso/login'
START = 'https://id.ustc.edu.cn/cas/login?service=' + quote(SERVICE, safe='')
REDIRECTS = {301, 302, 303, 307, 308}
SUCCESS_GATE = ('id.ustc.edu.cn', '/gate/cas-success')
LOGIN_ROUTES = frozenset({
    ('id.ustc.edu.cn', '/cas/login'), ('passport.ustc.edu.cn', '/login'),
    ('jw.ustc.edu.cn', '/ucas-sso/login'), ('jw.ustc.edu.cn', '/login'),
    SUCCESS_GATE,
})
RESTORE_ROUTES = LOGIN_ROUTES | {('jw.ustc.edu.cn', '/home'), ('jw.ustc.edu.cn', '/')}


def reconnect(client):
    from services.cas_client import _school_result
    from xiaowo_web.auth.mobile_connections import essential_cookies
    started = monotonic()
    status = 0
    def finish(result, reason):
        return _school_result(client, 'reconnect', result, reason, started, status)

    client._probe_unavailable = False
    if not client.student_id or not any(
        c.name == 'SOURCEID_TGC' and c.domain.lstrip('.') == 'id.ustc.edu.cn' and not c.is_expired()
        for c in client.session.cookies
    ):
        return finish('reconnect_required', 'missing_sso')
    deadline = started + 20
    target = START
    try:
        baseline = essential_cookies(client, getattr(client, '_xiaowo_connection_initial_cookies', None))
        for _ in range(8):
            try:
                parsed = urlsplit(target)
                allowed = not (parsed.scheme != 'https' or parsed.port not in (443, None) or parsed.username
                    or parsed.password or parsed.fragment or any(c in target for c in '\r\n\t')
                    or (parsed.hostname, parsed.path) not in RESTORE_ROUTES)
            except ValueError:
                return finish('unavailable', 'invalid_redirect')
            if not allowed:
                return finish('unavailable', 'unexpected_redirect')
            remaining = deadline - monotonic()
            if remaining <= 0:
                return finish('unavailable', 'deadline')
            response = client.session.get(target, timeout=min(10, remaining), allow_redirects=False)
            status = response.status_code
            baseline = essential_cookies(client, baseline)
            if response.status_code in REDIRECTS:
                location = response.headers.get('Location')
                if not location:
                    return finish('unavailable', 'missing_location')
                try:
                    target = urljoin(target, location)
                except ValueError:
                    return finish('unavailable', 'invalid_redirect')
                continue
            if response.status_code != 200:
                return finish('reconnect_required' if status in (401, 403) else 'unavailable',
                              'auth_status' if status in (401, 403) else 'upstream_status')
            if (parsed.hostname, parsed.path) == SUCCESS_GATE:
                # The portal landing page is not proof of a JW session. Continue
                # through our fixed service, then verify the protected endpoint
                # and owner below; never navigate a URL supplied by its query.
                target = SERVICE
                continue
            if parsed.hostname != 'jw.ustc.edu.cn' or parsed.path not in ('/home', '/'):
                return finish('reconnect_required', 'interactive_login')
            if not client.probe_jw_session():
                return finish('unavailable' if client._probe_unavailable else 'reconnect_required', 'probe_failed')
            baseline = essential_cookies(client, baseline)
            profile = client._fetch_grade_profile() or {}
            observed_id = str((profile.get('stdGradeRank') or {}).get('studentCode') or '').upper()
            if not observed_id:
                return finish('unavailable', 'identity_unavailable')
            if observed_id != client.student_id.upper():
                return finish('reconnect_required', 'identity_mismatch')
            client._logged_in = True
            return finish('connected', 'connected')
    except Exception:
        return finish('unavailable', 'upstream_exception')
    return finish('unavailable', 'redirect_limit')
