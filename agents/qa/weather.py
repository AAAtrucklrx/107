"""Short, source-by-source readings for a current local weather question."""
from __future__ import annotations

import re
from urllib.parse import urlsplit

from xiaowo_web.evidence.trust import registered_domain

_LOCAL_FORECAST = re.compile(
    r"(?:请问|请查一下|帮我查一下|帮我看看)?(?:今天|今日|现在|当前|今晚)?"
    r"(?P<place>[\u3400-\u9fff·]{2,12}?)(?:今天|今日|现在|当前|今晚)?的?(?:天气|气温)"
    r"(?:预报)?(?:怎么样|怎样|如何|好不好|是多少|多少|情况|呢)?[？?。！!\s]*"
)
_DATE = re.compile(r"(?<!\d)(20\d{2})[-/年](\d{1,2})[-/月](\d{1,2})(?!\d)日?(?:[ T]\d{1,2}:\d{2})?")
_PERIOD = r"(?:今[天日]白天|今[天日]夜[间里]|今天实况|今[天日晚夜晨]|白天|夜间|当前|现在|实况)"
_SKY = r"(?:雷阵雨|雨夹雪|阵雨|[小中大暴]雨|[小中大暴]雪|多云|晴朗?|阴天?|雾霾|霾|雾|有雨|有雪)"
_TEMP = r"[-−]?\d{1,2}(?:\.\d+)?\s*(?:°\s*[CF]?|℃|℉|摄氏度)"
_CONDITION = rf"(?:可能|局部|间或)?{_SKY}(?:(?:转|到|间){_SKY})?"
# Emit only weather readings and their original qualifiers, never arbitrary Markdown.
_READING = re.compile(rf"(?:^|[。；;，,\n])\s*(?:#{{1,6}}\s*)?({_PERIOD})[：:\s]*"
                      rf"({_CONDITION}(?:[ \t]*{_TEMP})?|{_TEMP}[ \t]*{_CONDITION})"
                      r"(?=[。；;，,！!？?\s]|$)")
_OBSERVATION = re.compile(rf"^\s*({_TEMP}\s*{_CONDITION}|{_CONDITION}\s*{_TEMP})(?=[。；;，,\s]|$)")
_FACT = re.compile(rf"{_SKY}|{_TEMP}")


def _separately_attributed(answer: str, domains: dict[str, str]) -> bool:
    # Bring a trailing citation after terminal punctuation back onto its claim.
    answer = re.sub(r"([。！？；;])\s*((?:【W\d+】)+)", r"\2\1", answer)
    used = set()
    for clause in re.split(r"[。！？；;，,\n]+", answer):
        markers = set(re.findall(r"【W\d+】", clause))
        if len(markers) == 1 and _FACT.search(clause):
            domain = domains.get(markers.pop())
            if domain:
                used.add(domain)
    return len(used) >= 2


def weather_comparison(question: str, answer: str, sources: list[dict], today: str) -> list[tuple[str, str]]:
    """Return two independently attributed original readings, or leave the answer alone."""
    query = _LOCAL_FORECAST.fullmatch(question.strip())
    day = _DATE.fullmatch(today)
    if not query or not day or re.search(r"明天|后天|昨天|历史|过去|下周", question) or not _FACT.search(answer):
        return []
    place = query["place"].removesuffix("市") if len(query["place"]) > 2 else query["place"]
    location = re.compile(rf"(?:^|[\s【\[（(，,、|—-]){re.escape(place)}(?:市)?"
                          r"(?=天气|气温|今[天日]|[\s】\]），,、|—-]|$)")
    domains = {}
    readings = {}
    for source in sources:
        if source.get("scope", "public") != "public":
            continue
        try:
            url = urlsplit(str(source.get("display_url") or ""))
            host = url.hostname
        except ValueError:
            continue
        if not host or url.scheme not in {"http", "https"}:
            continue
        domain = registered_domain(host)
        marker = source["citation_marker"]
        domains[marker] = domain
        if domain in readings or source.get("excerpt_kind") not in {"search_snippet", "web_page"}:
            continue
        text = str(source.get("excerpt") or "")
        if not location.search(str(source.get("title") or "")) and not location.search(text[:120]):
            continue
        stamp = _DATE.search(text[:250])
        if not stamp or tuple(map(int, stamp.groups())) != tuple(map(int, day.groups())):
            continue
        # Today's forecast often runs directly into tomorrow's. Keep the first
        # dated section and stop at any explicit future-day heading or sentence.
        detail = text[stamp.end():stamp.end() + 700]
        later = _DATE.search(detail)
        detail = re.split(r"明天|明日|后天|后日", detail[:later.start()] if later else detail, maxsplit=1)[0]
        facts = []
        for reading in _READING.finditer(detail):
            period, value = reading.groups()
            facts.append(period + (" " if reading.start(2) > reading.end(1) else "") + value.strip())
        if not facts and (observation := _OBSERVATION.match(detail)):
            facts.append(" ".join(observation[1].split()))
        if facts:
            readings[domain] = (f"{host}（{place}，{stamp[0]}）：" + "；".join(facts[:3]), marker)
    if len(readings) < 2 or _separately_attributed(answer, domains):
        return []
    return list(readings.values())[:2]
