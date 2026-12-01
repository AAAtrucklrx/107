"""Public, read-only tools backed by the official campus knowledge base."""
from campus_kb.retrieval import CampusKBRetriever, OFFICIAL_SOURCE


def search_campus_notices(query: str = "", category: str = "", days: int = 30, limit: int = 8) -> dict:
    """按关键词、分类和最近天数查询校内官方通知、公告和答辩公示正文。"""
    rows = CampusKBRetriever().search_notices(query, category, days, limit)
    return {"found": bool(rows), "results": rows, "source": OFFICIAL_SOURCE}


def query_faculty_and_org(query: str, org_unit: str = "", limit: int = 8) -> dict:
    """按教师姓名、研究方向、院系、实验室或科研团队名称查询官方资料，支持简称和招生代码。"""
    rows = CampusKBRetriever().query_faculty_and_org(query, org_unit, limit)
    return {"found": any(rows.values()), "source": OFFICIAL_SOURCE, **rows}
