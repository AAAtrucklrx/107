"""Check specific USTC recommendation-for-admission scores before streaming them."""
import re
from urllib.parse import urlsplit

_CAMPUS = re.compile(r"中科大|中国科大|中国科学技术大学|本校|我校|\bUSTC\b", re.I)
_SCORE = re.compile(r"(?<![\d.])(\d{1,3}(?:\.\d+)?)\s*分(?!钟|配|组|析)")
_METRIC = re.compile(r"加权|均分|平均分|成绩|分数线|综合分")


def needs_check(question: str) -> bool:
    return bool(_CAMPUS.search(question) and re.search(r"保研|推免", question)
                and not re.search(r"比较|对比|区别", question))


def check_policy_answer(question: str, draft: str, sources: list[dict]) -> str | None:
    """A cited quota or another institution's rule cannot establish a score."""
    scores = set(_SCORE.findall(draft))
    if not scores:
        return None
    years = set(re.findall(r"20\d{2}(?=[年级届])", question))
    for row in sources:
        if row["citation_marker"] not in draft or row.get("excerpt_kind") == "link_only":
            continue
        excerpt = row.get("excerpt") or row.get("content") or ""
        title = str(row.get("title") or "")
        url = row.get("display_url") or row.get("source_url") or ""
        host = (urlsplit(url).hostname or "") if url.startswith(("http://", "https://")) else ""
        if host:
            if not (host == "ustc.edu.cn" or host.endswith(".ustc.edu.cn")):
                continue
        elif not _CAMPUS.search(title + excerpt):
            continue
        if not all(year in title + excerpt for year in years):
            continue
        for clause in re.split(r"[。；\n]", excerpt):
            if _METRIC.search(clause) and ("加权" not in question or "加权" in clause):
                scores.difference_update(_SCORE.findall(clause))
    if scores:
        return "本次没有查到能支持这个分数的本校推免依据。请以所在院系当年的推免细则和公示为准。"
    return None
