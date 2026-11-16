"""Persist only allowlisted rotating school credentials for a live device version."""
import logging
import threading
from copy import deepcopy


def essential_cookies(client, baseline=None):
    """Keep exact scopes; resolve aliases only with a unique observed rotation.

    A restored host cookie and a response's dotted-domain cookie can coexist in
    requests. The pre-request snapshot identifies the changed variant, without
    relying on jar iteration order or merging unrelated paths/domains.
    """
    from xiaowo_web.auth.mobile import _ALLOWED_COOKIES
    from xiaowo_web.errors import ApiError
    jar = [
        {'name': c.name, 'value': c.value, 'domain': c.domain, 'path': c.path,
         'expires': c.expires, 'secure': c.secure, 'host_only': not c.domain_specified}
        for c in client.session.cookies
        if c.name in _ALLOWED_COOKIES.get(c.domain.removeprefix('.'), set())
    ]
    groups = {}
    for cookie in jar:
        key = (cookie['domain'].removeprefix('.'), cookie['path'], cookie['name'])
        groups.setdefault(key, []).append(cookie)
    selected, obsolete = [], []
    for variants in groups.values():
        if len(variants) == 1:
            selected.extend(variants)
            continue
        changed = [c for c in variants if baseline is not None and c not in baseline]
        if len(changed) != 1:
            raise ApiError(400, 'INVALID_COOKIES', '学校会话包含冲突的项目。')
        selected.extend(changed)
        obsolete.extend(c for c in variants if c != changed[0])
    # Remove obsolete aliases together, so a later report cannot mistake them
    # for another rotation after advancing its baseline.
    for cookie in obsolete:
        client.session.cookies.clear(cookie['domain'], cookie['path'], cookie['name'])
    return sorted(selected, key=lambda c: (c['domain'].removeprefix('.'), c['path'], c['name']))


def attach_connection_reporter(client, service, token, payload):
    if payload.get('session_version') != 2:
        return
    client._xiaowo_connection_revision = payload['_device_revision']
    client._xiaowo_connection_initial_cookies = essential_cookies(client)
    lock = threading.Lock()
    # Shared only by this request and its worker clones. Preserve the exact
    # state baseline for each submitted revision, including after a safe rebase.
    baselines = {payload['_device_revision']: deepcopy(payload)}

    def report(source, *, connection=None):
        with lock:
            revision = source._xiaowo_connection_revision
            saved = source._xiaowo_connection_initial_cookies
            try:
                jar = essential_cookies(source, saved)
            except Exception:
                logging.getLogger(__name__).warning('School cookie persistence result=invalid_cookies')
                return False
            changed = jar != saved
            statuses = dict(getattr(source, '_xiaowo_connection_statuses', {}))
            if connection is not None:
                statuses[connection[0]] = connection[1]
            if changed and not statuses:
                statuses['jw'] = None  # Cookie-only: no connection conclusion.
            for name, status in statuses.items():
                try:
                    baseline = baselines.get(revision)
                    if baseline is None:
                        return False
                    updated = service.update_connection_snapshot(
                        token, revision, name, status, jar if changed else None, baseline=baseline)
                    if updated is None:
                        return False  # Revoked/expired or conflicting; never revive it.
                except Exception:
                    logging.getLogger(__name__).warning('School cookie persistence result=write_failed')
                    return False
                revision = updated['_device_revision']
                baselines[revision] = updated
                source._xiaowo_connection_revision = revision
                changed = False
                source._xiaowo_connection_initial_cookies = jar
            source._xiaowo_connection_statuses = {}
            return True

    client._xiaowo_connection_report = report
