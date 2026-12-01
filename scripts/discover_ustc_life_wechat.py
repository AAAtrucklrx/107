"""Inspect public USTC pages and WeChat articles. Emit evidence as JSON Lines to stdout."""

from __future__ import annotations

import argparse
import asyncio
import json
import re
import sys
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import httpx
from bs4 import BeautifulSoup

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from xiaowo_web.evidence.wechat import (  # noqa: E402
    _ANTISPIDER_RE,
    _BROWSER_UA,
    _OFFICIAL_ACCOUNT_NAMES,
    WechatBlocked,
    WechatClient,
    WechatUnavailable,
    extract_pure,
)


OFFICIAL_URLS = (
    "https://nic.ustc.edu.cn/",
    "https://hospital.ustc.edu.cn/",
    "https://lib.ustc.edu.cn/",
    "https://stuhome.ustc.edu.cn/",
    "https://bwc.ustc.edu.cn/",
    "https://zchq.ustc.edu.cn/",
    "https://hq.ustc.edu.cn/",
    "https://baoxiu.ustc.edu.cn/",
    "https://xsfw.ustc.edu.cn/",
    "https://www.ustc.edu.cn/info/1366/26083.htm",
    "https://www.ustc.edu.cn/info/1366/24501.htm",
    "https://www.ustc.edu.cn/info/1366/18189.htm",
    "https://gradschool.ustc.edu.cn/article/3387",
    "https://ustcnet.ustc.edu.cn/",
    "https://ustcnet.ustc.edu.cn/2026/1012/c33415a755815/page.htm",
    "https://hospital.ustc.edu.cn/xxgg/main.htm",
    "https://lib.ustc.edu.cn/guestbook-upgrading/",
    "https://stuhome.ustc.edu.cn/2026/0916/c2315a753567/page.htm",
    "https://ysjt.ustc.edu.cn/2026/0717/c18033a747875/pagem.htm",
    "https://employment.ustc.edu.cn/cn/indexnews.aspx?sign=704525607656250227",
)
QUERIES = (
    "中国科大 报修",
    "中科大 宿舍 报修",
    "中国科大 后勤",
    "中科大 物业 水电",
    "中国科大 校医院",
    "中国科大 食堂",
    "中国科大 校园卡 班车",
    "中国科大 网络信息中心",
)
SCHOOL_CLUE = re.compile(
    r"报[修障]|维修|修缮|宿问宿答|公众[号平]|服务号|公众号|小程序|微信|挂号|"
    r"联系方式|联系电[话話]|服务热线|值班电话|(?:0551[\s-]*)?6[34]\d{6}"
)
CAPTCHA = re.compile(r"验证码|访问过于频繁|访问频率过高|环境异常|完成安全验证|verifycaptcha", re.I)


def emit(kind: str, **record: object) -> None:
    print(json.dumps({"kind": kind, **record}, ensure_ascii=False), flush=True)


def public_school_url(url: str) -> bool:
    target = urlsplit(url)
    host = target.hostname or ""
    auth = re.search(r"(?:^|/)(?:cas|sso|authserver|login|oauth2?|saml2?)(?:[/.]|$)", target.path, re.I)
    return (
        target.scheme in {"http", "https"}
        and host.endswith(".ustc.edu.cn")
        and target.username is None
        and host.split(".")[0] not in {"passport", "cas", "sso", "id", "auth", "authserver"}
        and not auth
    )


async def collect_school(client: httpx.AsyncClient, urls: tuple[str, ...]) -> None:
    for url in dict.fromkeys(urls):
        current = url
        for _ in range(5):
            if not public_school_url(current):
                emit("school", url=url, status="跳转到登录页或不在校内域名范围", target=current)
                break
            try:
                response = await client.get(current)
            except httpx.HTTPError as exc:
                emit("school", url=url, target=current, status=type(exc).__name__, detail=str(exc))
                break
            if response.is_redirect and response.next_request is not None:
                current = str(response.next_request.url)
                continue
            if response.status_code != 200:
                emit("school", url=url, target=current, status=f"HTTP {response.status_code}")
                break
            soup = BeautifulSoup(response.content, "html.parser")
            for tag in soup(["script", "style", "noscript"]):
                tag.decompose()
            title = soup.title.get_text(strip=True) if soup.title else ""
            if soup.select_one('input[type="password"]') or re.search(r"统一身份认证|统一认证登录", title):
                emit("school", url=url, target=current, status="HTTP 200 登录页", title=title)
                break
            content = soup.select_one("#vsb_content, .wp_articlecontent, .entry-content, main") or soup
            lines = dict.fromkeys(" ".join(line.split()) for line in content.stripped_strings)
            clues = [line for line in lines if SCHOOL_CLUE.search(line)][:65]
            links = []
            for node in soup.select("a[href]"):
                label = node.get_text(" ", strip=True) or node.get("title", "")
                href = node["href"]
                if SCHOOL_CLUE.search(label) or href.startswith("https://mp.weixin.qq.com/s"):
                    links.append((label, urljoin(current, href)))
            emit("school", url=url, target=current, status="公开 HTTP 200", title=title,
                 clues=clues, links=list(dict.fromkeys(links))[:40])
            break
        else:
            emit("school", url=url, status="跳转次数超限", target=current)


async def check_wechat_response(response: httpx.Response) -> None:
    """Stop at the first block, before WechatClient can fall back to WAP or follow it."""
    url = response.request.url
    location = response.headers.get("location", "")
    if url.host == "weixin.sogou.com":
        stage = "搜狗搜索" if url.path == "/weixin" else "搜狗链接解析"
    else:
        stage = "微信文章"
    position = f"{stage} {url.host}{url.path} HTTP {response.status_code}"
    if _ANTISPIDER_RE.search(location) or CAPTCHA.search(location):
        raise WechatBlocked(f"{position}，跳转到验证码或反爬页面")
    await response.aread()
    body = response.text
    if url.host == "weixin.sogou.com" and (_ANTISPIDER_RE.search(body) or CAPTCHA.search(body)):
        raise WechatBlocked(f"{position}，页面出现验证码或反爬标记")
    if url.host == "mp.weixin.qq.com" and "js_content" not in body and CAPTCHA.search(body):
        raise WechatBlocked(f"{position}，页面出现验证码或反爬标记")
    if response.status_code in {401, 403, 418, 429}:
        raise WechatBlocked(f"{position}，访问受限")
    if url.host == "weixin.sogou.com" and response.status_code != 200:
        raise WechatUnavailable(position)


async def collect_wechat(client: WechatClient, *, limit: int = 3) -> None:
    blocked = False
    for query in QUERIES:
        if blocked:
            emit("query", query=query, status="遇拦截后未请求", samples=0)
            continue
        samples = 0
        status = "完成"
        detail = ""
        try:
            # The public batch method swallows WechatBlocked. Use its same search and
            # resolve steps directly to retain partial results and stop the outer loop.
            hits = await client._search(query)
            unique_hits = {hit.link: hit for hit in hits}
            for hit in list(unique_hits.values())[:limit]:
                article = await client._resolve_and_fetch(hit)
                if article is None:
                    continue
                soup = BeautifulSoup(article.raw_html, "html.parser")
                pure = extract_pure(article.raw_html)
                name = soup.select_one('meta[property="og:article:author"]')
                visible_name = soup.select_one("#js_name")
                author = (name.get("content", "").strip() if name else "") or (
                    visible_name.get_text(strip=True) if visible_name else ""
                )
                title = soup.select_one('meta[property="og:title"]')
                emit("article", query=query, account=author, index_account=hit.account,
                     official=author in _OFFICIAL_ACCOUNT_NAMES, title=(title.get("content") if title else None)
                     or pure["title"] or article.title, date=article.published_at, url=article.url,
                     chars=len(pure["text"]), summary=pure["text"][:120])
                samples += 1
            detail = f"搜索结果 {len(unique_hits)} 条，最多查看 {limit} 条"
        except WechatBlocked as exc:
            blocked = True
            status, detail = "触发反爬，立即停止", str(exc)
        except (WechatUnavailable, httpx.HTTPError, OSError) as exc:
            status, detail = "请求失败", f"{type(exc).__name__}: {exc}"
        emit("query", query=query, status=status, samples=samples, detail=detail)


async def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--official-only", action="store_true", help="只核实校内公开页")
    parser.add_argument("urls", nargs="*", help="指定要核查的校内公开页，替换默认页面清单")
    args = parser.parse_args()
    next_request = 0.0

    async def pace_school(_: httpx.Request) -> None:
        nonlocal next_request
        loop = asyncio.get_running_loop()
        await asyncio.sleep(max(0, next_request - loop.time()))
        next_request = loop.time() + 1.0

    options = dict(trust_env=False, follow_redirects=False, timeout=httpx.Timeout(12, connect=6),
                   headers={"User-Agent": _BROWSER_UA, "Accept-Language": "zh-CN,zh;q=0.9"})
    async with httpx.AsyncClient(**options, event_hooks={"request": [pace_school]}) as http:
        await collect_school(http, tuple(args.urls) or OFFICIAL_URLS)
    if not args.official_only:
        async with httpx.AsyncClient(**options, event_hooks={"response": [check_wechat_response]}) as http:
            await collect_wechat(WechatClient(client=http, sogou_throttle=3.5), limit=3)


if __name__ == "__main__":
    asyncio.run(main())
