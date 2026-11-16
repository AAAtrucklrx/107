"""Normal Catalog SSO for one request's verified school session.

The school's Catalog frontend redirects off-campus users through this exact
service. No password, challenge submission, global cookie jar or vault write is
involved. Cookies remain owned by the existing guarded CAS HTTP session.
"""
from __future__ import annotations

from time import monotonic
from urllib.parse import parse_qs, urlencode, urljoin, urlsplit

import requests

APPLICATION_USER_AGENT = "XiaowaAssistant/1.0"
CLASSROOM_URL = "https://catalog.ustc.edu.cn/query/classroom"
CATALOG_SERVICE = "https://catalog.ustc.edu.cn/ustc_cas_login?next=" + CLASSROOM_URL
CATALOG_LOGIN_URL = "https://passport.ustc.edu.cn/login?" + urlencode({"service": CATALOG_SERVICE})
_ROUTES = {
    "passport.ustc.edu.cn": {"/login"},
    "id.ustc.edu.cn": {"/cas/login"},
    "catalog.ustc.edu.cn": {"/ustc_cas_login", "/query/classroom"},
}
_REDIRECTS = {301, 302, 303, 307, 308}


class CatalogAuthError(Exception):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code, self.message = code, message


def _unavailable() -> CatalogAuthError:
    return CatalogAuthError("CATALOG_AUTH_UNAVAILABLE", "暂时无法连接学校课程目录认证，请稍后重试。")


def _require_login() -> CatalogAuthError:
    return CatalogAuthError("CATALOG_AUTH_REQUIRED", "学校课程目录需要有效的学校会话，请重新登录学校账号。")


def _validate_target(url: str) -> str:
    """Reject redirects outside the observed, official HTTPS SSO routes."""
    try:
        parsed = urlsplit(url)
        if (parsed.scheme != "https" or parsed.port not in (None, 443)
                or parsed.username or parsed.password or parsed.fragment
                or parsed.path not in _ROUTES.get(parsed.hostname, set())):
            raise _unavailable()
        query = parse_qs(parsed.query, keep_blank_values=True)
        if parsed.hostname in {"passport.ustc.edu.cn", "id.ustc.edu.cn"}:
            if query.get("service") != [CATALOG_SERVICE]:
                raise _unavailable()
        elif parsed.path == "/ustc_cas_login":
            if query.get("next") != [CLASSROOM_URL]:
                raise _unavailable()
        elif parsed.query:
            raise _unavailable()
        return parsed.hostname
    except ValueError:
        raise _unavailable() from None


def authorize_catalog(client) -> None:
    """Follow existing SSO cookies once; stop at any interactive school page."""
    session = client.session
    if not client.is_logged_in or not any(
        cookie.name == "SOURCEID_TGC" and cookie.domain.lstrip(".") == "id.ustc.edu.cn"
        and not cookie.is_expired() for cookie in session.cookies
    ):
        raise _require_login()
    deadline = monotonic() + 45
    headers = {"User-Agent": APPLICATION_USER_AGENT, "Accept": "text/html,application/json"}

    def get(url):
        remaining = deadline - monotonic()
        if remaining <= 0:
            raise _unavailable()
        # Session.send is still the original request guard installed by jw_session.
        return session.get(url, headers=headers, timeout=min(15, remaining), allow_redirects=False)

    try:
        target = CATALOG_LOGIN_URL
        for _ in range(8):
            host = _validate_target(target)
            response = get(target)
            if response.status_code in _REDIRECTS:
                location = response.headers.get("Location")
                if not location:
                    raise _unavailable()
                target = urljoin(target, location)
                continue
            if host in {"passport.ustc.edu.cn", "id.ustc.edu.cn"}:
                raise _require_login()
            if response.status_code != 200 or target != CLASSROOM_URL:
                raise _unavailable()
            break
        else:
            raise _unavailable()
        # A 200 SPA shell alone does not prove that the school granted access.
        response = get("https://catalog.ustc.edu.cn/api/restricted")
        if response.status_code == 401:
            raise _require_login()
        if response.status_code != 200:
            raise _unavailable()
        restricted = response.json()
        if not isinstance(restricted, dict) or restricted.get("restricted") is not False:
            raise _require_login()
    except (requests.RequestException, ValueError):
        # Redirect query strings can contain ST tickets. Never expose raw errors.
        raise _unavailable() from None


def catalog_for_client(client):
    """Reuse only within this CAS instance; thread copies own separate instances."""
    from tools.api_client import CatalogAPI

    api = getattr(client, "_xiaowa_catalog_api", None)
    if api is None:
        api = CatalogAPI(session=client.session, authorize=lambda: authorize_catalog(client))
        client._xiaowa_catalog_api = api
    return api
