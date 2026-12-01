import re
import time
from datetime import datetime, timezone
from urllib.parse import urljoin
from urllib.robotparser import RobotFileParser

import httpx


BOT = "XiaowoCampusKB"
USER_AGENT = f"{BOT}/1.0 (USTC public notices)"
BLOCKED_DOMAINS = {
    "passport.ustc.edu.cn", "wvpn.ustc.edu.cn", "jw.ustc.edu.cn",
    "mis.teach.ustc.edu.cn", "yjs1.ustc.edu.cn", "bbs.ustc.edu.cn",
    "ustcforum.com",
} | {
    f"{label}.ustc.edu.cn"
    for label in ("cloud", "blog", "bookface", "icard", "grid", "infopublish", "acm", "jxzy", "etis")
}
PRIVATE_VALUE = re.compile(
    r"[A-Za-z0-9_.!#$%&'*+/=?^\x60{|}~-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}"
    r"|(?<!\d)[1-9][0-9]{16}[0-9Xx](?!\d)"
    r"|(?<!\d)(?:\+?86[- ]?)?1[3-9](?:[-‐‑–—. \t\u00a0\u200b]?[0-9]){9}(?!\d)"
)
OFFICE_PHONE = re.compile(r"(?<![\d+.-])(?:\+?86-551|0551)-6360[0-9]{4}(?![\d-])")


class CollectionError(ValueError):
    pass


class AccessDenied(CollectionError):
    pass


def check_url(url, allowed_hosts):
    try:
        parsed = httpx.URL(url)
        host = parsed.host.rstrip(".").lower()
    except (httpx.InvalidURL, ValueError) as exc:
        raise AccessDenied("URL 格式无效") from exc
    if (
        parsed.scheme not in {"http", "https"} or not host or parsed.userinfo
        or parsed.port is not None or "\\" in url
    ):
        raise AccessDenied("URL 协议、端口或凭据不允许")
    if any(host == blocked or host.endswith("." + blocked) for blocked in BLOCKED_DOMAINS):
        raise AccessDenied(f"禁止访问域名 {host}")
    if host not in allowed_hosts:
        raise AccessDenied(f"域名 {host} 不在采集白名单")
    return str(parsed.copy_with(host=host, fragment=None))


def redact(text):
    return PRIVATE_VALUE.sub(lambda match: match[0] if "@" in match[0] else "[已脱敏]", text)


def redact_policy(text):
    return PRIVATE_VALUE.sub("[已脱敏]", text)


def redact_office_phone(value):
    if not value:
        return None
    if PRIVATE_VALUE.search(value):
        return "[已脱敏]"
    if match := OFFICE_PHONE.search(value):
        return match[0]
    return "[已脱敏]" if sum(character.isdecimal() for character in value) >= 6 else None


def validate_rows(rows):
    if not rows or sum(not title or not url for title, url in rows) * 2 > len(rows):
        raise CollectionError(f"DOM 熔断（候选 {len(rows)} 条，标题或链接缺失率超限或列表为空）")


class PublicFetcher:
    def __init__(self, client, allowed_hosts, interval=1.2):
        self.client = client
        self.allowed_hosts = allowed_hosts
        self.interval = interval
        self.next_request = {}
        self.robots = {}
        self.robots_checked_at = {}
        self.warnings = {}

    def _request(self, url):
        host = httpx.URL(url).host
        remaining = self.next_request.get(host, 0) - time.monotonic()
        if remaining > 0:
            time.sleep(remaining)
        self.next_request[host] = time.monotonic() + self.interval
        # Use explicit headers and clear site cookies so requests remain anonymous.
        self.client.cookies.clear()
        return self.client.get(url, headers={"User-Agent": USER_AGENT}, follow_redirects=False)

    def _redirect(self, response):
        location = response.headers.get("location")
        if not location:
            raise CollectionError(f"HTTP {response.status_code} 重定向缺少 Location")
        return check_url(urljoin(str(response.url), location), self.allowed_hosts)

    def _check_robots(self, url):
        parsed = httpx.URL(url)
        host = parsed.host
        if host in self.robots:
            return self.robots[host]
        robots_url = str(parsed.copy_with(path="/robots.txt", query=None))
        rules = RobotFileParser(robots_url)
        try:
            for _ in range(6):
                response = self._request(robots_url)
                if response.is_redirect:
                    robots_url = self._redirect(response)
                    continue
                if response.status_code in (401, 403):
                    rules.disallow_all = True
                elif response.status_code == 404:
                    rules.allow_all = True
                else:
                    response.raise_for_status()
                    if response.text.lstrip().startswith("<"):
                        raise CollectionError("响应为 HTML")
                    rules.parse(response.text.splitlines())
                break
            else:
                raise CollectionError("重定向次数超限")
        except (httpx.HTTPError, CollectionError) as exc:
            rules.allow_all = True
            detail = f"HTTP {exc.response.status_code}" if isinstance(exc, httpx.HTTPStatusError) else exc
            self.warnings[host] = f"{host}/robots.txt 检查失败（{detail}），按配置放行"
        self.robots[host] = rules
        self.robots_checked_at[host] = datetime.now(timezone.utc).isoformat(timespec="seconds")
        return rules

    def get(self, url):
        url = check_url(url, self.allowed_hosts)
        for _ in range(6):
            if not self._check_robots(url).can_fetch(BOT, url):
                raise AccessDenied(f"{httpx.URL(url).host}/robots.txt 拒绝该路径")
            response = self._request(url)
            if not response.is_redirect:
                response.raise_for_status()
                return response
            url = self._redirect(response)
        raise CollectionError("重定向次数超限")
