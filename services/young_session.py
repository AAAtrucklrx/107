"""Young SSO and activity data owned by one verified CAS client instance.

Only the school's observed HTTPS ticket flow is followed. Credentials, tokens,
activity caches and detail caches never enter global configuration or storage.
"""
from __future__ import annotations

import base64
import json
from time import monotonic, time
from urllib.parse import parse_qs, urlencode, urljoin, urlsplit

import requests
from Crypto.Cipher import AES

from services.young_client import EncryptedHttpProvider, YOUNG_BASE
from services.jw_session import mark_connection

APPLICATION_USER_AGENT = "XiaowaAssistant/1.0"
YOUNG_SERVICE = "https://young.ustc.edu.cn/login/sc-wisdom-group-learning/"
YOUNG_LOGIN_URL = "https://passport.ustc.edu.cn/login?" + urlencode({"service": YOUNG_SERVICE})
_REDIRECTS = {301, 302, 303, 307, 308}
_READ_PATHS = {
    "/mobile/item/enrolmentList", "/mobile/item/endList", "/mobile/item/queryItemById",
    "/paramdesign/scMyInfo/info", "/paramdesign/scMyLabel/allLabel",
    "/paramdesign/scLabel/queryListLabel", "/personal/scExperience/tobeInvolvedList",
}


class YoungSessionError(RuntimeError):
    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code, self.message = code, message


def _required():
    return YoungSessionError("YOUNG_AUTH_REQUIRED", "青春科大需要有效的学校会话，请重新登录学校账号。")


def _unavailable():
    return YoungSessionError("YOUNG_UNAVAILABLE", "青春科大暂时无法连接，请稍后重试。")


def _target(url: str):
    """Only the observed login routes and exact fixed service are accepted."""
    try:
        parsed = urlsplit(url)
        if (any(char in url for char in "\r\n\t") or parsed.scheme != "https"
                or parsed.port not in (None, 443) or parsed.username or parsed.password
                or parsed.fragment):
            raise _unavailable()
        query = parse_qs(parsed.query, keep_blank_values=True)
        if ((parsed.hostname, parsed.path) in {
                ("passport.ustc.edu.cn", "/login"), ("id.ustc.edu.cn", "/cas/login")}
                and query == {"service": [YOUNG_SERVICE]}):
            return None
        if (parsed.hostname == "young.ustc.edu.cn" and parsed.path == "/login/sc-wisdom-group-learning/"
                and set(query) == {"ticket"} and len(query["ticket"]) == 1 and query["ticket"][0]):
            return query["ticket"][0]
        raise _unavailable()
    except ValueError:
        raise _unavailable() from None


class _SessionProvider(EncryptedHttpProvider):
    def __init__(self, token, owner):
        super().__init__(token)
        self.owner = owner

    def _get(self, path, payload=None):
        if path not in _READ_PATHS:
            raise _unavailable()
        stamp = int(time() * 1000)
        plain = {**(payload or {}), "_t": stamp}
        params = {"_t": stamp, "requestParams": self._encrypt(json.dumps(plain, ensure_ascii=False))}
        response = self.owner._request(YOUNG_BASE + path, params=params, token=self.token)
        try:
            value = response.json()
        except ValueError:
            raise _unavailable() from None
        # Only the school's documented exact token-expiry marker proves that
        # authentication is invalid. Business failures and malformed JSON must
        # not discard successful personal sections or trigger a new login.
        if (isinstance(value, dict) and value.get("success") is False
                and value.get("message") == "Token失效"):
            self.owner._provider = None
            raise _required()
        if not isinstance(value, dict) or value.get("success") is not True:
            raise _unavailable()
        return value


class YoungRequestService:
    def __init__(self, client):
        self.client = client
        self.session = client.session
        self.student_id = client.student_id
        self._provider = None
        self._deadline = None
        self.activity_cache = {"ts": 0.0, "acts": None, "err": ""}
        self.detail_cache = {}

    def check_access(self):
        try:
            guard = getattr(self.session, "_xiaowo_access_guard", None)
            if guard is not None:
                guard()
            if (not self.client.is_logged_in or not self.student_id
                    or self.client.student_id != self.student_id or self.client.session is not self.session):
                raise _required()
        except Exception:
            self._provider = None
            self.activity_cache.update(ts=0.0, acts=None, err="")
            self.detail_cache.clear()
            raise _required() from None

    def begin_query(self):
        self.check_access()
        self._deadline = monotonic() + 30

    def _request(self, url, *, params=None, token=None, allow_sso_redirect=False):
        self.check_access()
        if self._deadline is None:
            self.begin_query()
        remaining = self._deadline - monotonic()
        if remaining <= 0:
            raise YoungSessionError("YOUNG_TIMEOUT", "青春科大查询超时，请稍后重试。")
        headers = {"User-Agent": APPLICATION_USER_AGENT, "Accept": "application/json,text/html"}
        if token is not None:
            # A per-request header; never attach this token to the CAS session headers.
            headers["X-Access-Token"] = token
        try:
            response = self.session.get(url, params=params, headers=headers,
                                        timeout=min(15, remaining), allow_redirects=False)
        except requests.RequestException:
            raise _unavailable() from None
        self.check_access()
        if monotonic() >= self._deadline:
            raise YoungSessionError("YOUNG_TIMEOUT", "青春科大查询超时，请稍后重试。")
        if response.status_code in (401, 403):
            self._provider = None
            raise _required()
        if response.status_code in _REDIRECTS and allow_sso_redirect and token is None:
            return response
        if response.status_code != 200:
            raise _unavailable()
        return response

    def _authorize(self):
        self.check_access()
        if not any(cookie.name == "SOURCEID_TGC" and cookie.domain.lstrip(".") == "id.ustc.edu.cn"
                   and not cookie.is_expired() for cookie in self.session.cookies):
            raise _required()
        target = YOUNG_LOGIN_URL
        for _ in range(8):
            ticket = _target(target)
            if ticket:
                break
            response = self._request(target, allow_sso_redirect=True)
            if response.status_code not in _REDIRECTS:
                # A login/challenge page requires the user's normal browser interaction.
                raise _required()
            location = response.headers.get("Location")
            if not location:
                raise _unavailable()
            target = urljoin(target, location)
        else:
            raise _unavailable()
        stamp = int(time() * 1000)
        plain = json.dumps({"ticket": ticket, "service": YOUNG_SERVICE, "_t": stamp},
                           ensure_ascii=False, separators=(",", ":")).encode()
        plain += b"\x00" * ((16 - len(plain) % 16) % 16)
        # Public SPA's pre-login transport constants, not user secrets or passwords.
        cipher = AES.new(b"Dt9d2GJURVJfzFuP", AES.MODE_CBC, iv=b"kPBNkx0sSO3aIBaK")
        encrypted = base64.b64encode(cipher.encrypt(plain)).decode("ascii")
        response = self._request(YOUNG_BASE + "/cas/client/checkSsoLogin",
                                 params={"_t": stamp, "requestParams": encrypted})
        try:
            value = response.json()
        except ValueError:
            raise _unavailable() from None
        result = value.get("result") if isinstance(value, dict) else None
        user = result.get("userInfo") if isinstance(result, dict) else None
        token = result.get("token") if isinstance(result, dict) else None
        if (not isinstance(value, dict) or value.get("success") is not True
                or not isinstance(user, dict) or user.get("username") != self.student_id
                or not isinstance(token, str) or not 32 <= len(token) <= 4096 or not token.isascii()):
            raise _required()
        self.check_access()
        self._provider = _SessionProvider(token, self)
        mark_connection(self.client, "young", "connected")

    def _get_provider(self):
        self.check_access()
        if self._provider is None:
            self._authorize()
        return self._provider

    def fetch_enrolment_activities(self, page_size=50):
        try:
            return self._get_provider().fetch_enrolment_activities(page_size)
        except YoungSessionError as exc:
            if exc.code in {"YOUNG_AUTH_REQUIRED", "YOUNG_IDENTITY_MISMATCH"}:
                mark_connection(self.client, "young", "reconnect_required")
            raise
        except Exception:
            raise _unavailable() from None

    def fetch_item_detail(self, item_id):
        try:
            return self._get_provider().fetch_item_detail(item_id)
        except YoungSessionError as exc:
            if exc.code in {"YOUNG_AUTH_REQUIRED", "YOUNG_IDENTITY_MISMATCH"}:
                mark_connection(self.client, "young", "reconnect_required")
            raise
        except Exception:
            raise _unavailable() from None

    def fetch_my_profile(self):
        try:
            profile = self._get_provider().fetch_my_profile()
            if profile.get("username") != self.student_id:
                self._provider = None
                raise YoungSessionError("YOUNG_IDENTITY_MISMATCH", "青春科大档案与当前登录账号不一致。")
            self.check_access()
            return profile
        except YoungSessionError as exc:
            if exc.code in {"YOUNG_AUTH_REQUIRED", "YOUNG_IDENTITY_MISMATCH"}:
                mark_connection(self.client, "young", "reconnect_required")
            raise
        except Exception:
            raise _unavailable() from None

    def fetch_my_labels(self):
        try:
            labels = self._get_provider().fetch_my_labels()
            self.check_access()
            return labels
        except YoungSessionError as exc:
            if exc.code in {"YOUNG_AUTH_REQUIRED", "YOUNG_IDENTITY_MISMATCH"}:
                mark_connection(self.client, "young", "reconnect_required")
            raise
        except Exception:
            raise _unavailable() from None

    def fetch_tobe_involved(self, page_size=50):
        try:
            rows = self._get_provider().fetch_tobe_involved(page_size)
            self.check_access()
            return rows
        except YoungSessionError as exc:
            if exc.code in {"YOUNG_AUTH_REQUIRED", "YOUNG_IDENTITY_MISMATCH"}:
                mark_connection(self.client, "young", "reconnect_required")
            raise
        except Exception:
            raise _unavailable() from None


def young_for_client(client):
    service = getattr(client, "_xiaowa_young_service", None)
    if service is None:
        service = YoungRequestService(client)
        client._xiaowa_young_service = service
    service.check_access()
    return service
