"""Seed official organizations and collect public faculty profiles."""
import json
import re
import sqlite3
import unicodedata
from collections import Counter, defaultdict, deque
from contextlib import closing
from dataclasses import asdict, dataclass, replace
from html import unescape
from itertools import islice
from pathlib import Path
from urllib.parse import unquote, urljoin, urlsplit, urlunsplit

import httpx
from bs4 import BeautifulSoup

from campus_kb.collectors import SourceRun, failure_message, public_link, text
from campus_kb.guards import CollectionError, PublicFetcher, redact_office_phone, redact_policy, validate_rows
from campus_kb.reconciler import date_in, title_key
from campus_kb.store import ROOT, record_source_run, sha256, utc_now, write_transaction


COURSE_DB = ROOT / "data/course_data.db"
ORG_DIRECTORY = "https://ustc.edu.cn/yxjs.htm"
RESEARCH_PLATFORMS = "https://www.ustc.edu.cn/jianj.jsp?urltype=tree.TreeTempUrl&wbtreeid=1021"
ADMISSIONS_CODES = "https://yz.ustc.edu.cn/article/2826/182?num=-1"
FACULTY = "faculty.ustc.edu.cn"
PLATFORM_TOPIC_ALIASES = {
    "语音及语言信息处理国家工程研究中心": ("自然语言处理", "语言信息处理"),
}
ORG_UNITS = (
    ("数学科学学院", ("数院", "数学学院"), "school", "001"),
    ("物理学院", ("物院",), "school", "203"),
    ("化学与材料科学学院", ("化院", "化材学院", "化学与材料学院"), "school", "206"),
    ("生命科学与医学部", ("生医部", "生医"), "division", "910"),
    ("生命科学学院", ("生院", "生命学院"), "school", "207"),
    ("基础医学院", ("基医",), "school", None),
    ("工程科学学院", ("工院", "工学院", "工程学院"), "school", "209"),
    ("信息科学技术学院", ("信院", "信息学院", "信息科学与技术学院", "信息科学技术与学院"), "school", "210"),
    ("计算机科学与技术学院", ("计院", "计算机学院"), "school", "215"),
    ("地球和空间科学学院", ("地空", "地空学院", "地球与空间科学学院"), "school", "208"),
    ("管理学院", ("管院", "科技商学院、管理学院", "科技商学院", "商学院"), "school", "204"),
    ("人文与社会科学学院", ("人院", "人文学院", "人文与社会科学"), "school", "211"),
    ("核科学技术学院", ("核院", "核科学与技术学院"), "school", "214"),
    ("少年班学院", ("少院", "少班", "少年班"), "school", None),
    ("集成电路学院", ("微电子", "微电子学院", "国家示范性微电子学院",
                    "集成电路学院（国家示范性微电子学院）", "集成电路学院、国家示范性微电子学院"), "school", "219"),
    ("人工智能与数据科学学院", ("大数据", "大数据学院", "人工智能学院", "SAIDS"), "school", "229"),
    ("网络空间安全学院", ("网安", "网安学院", "网络安全学院"), "school", "221"),
    ("软件学院", ("软院", "软件"), "school", "225"),
    ("国家同步辐射实验室", ("同步辐射实验室", "国同", "nsrl"), "laboratory", "231"),
    ("合肥微尺度物质科学国家研究中心", ("微尺度", "微尺度国家研究中心",
                              "合肥微尺度物质科学国家实验室", "hfnl"), "research_center", "234"),
    ("火灾安全全国重点实验室", ("火灾科学国家重点实验室", "火灾实验室", "SKLFS", "fire"), "laboratory", "232"),
    ("中国科学院量子信息与量子科技创新研究院", ("量子信息与量子科技创新研究院", "量子创新院", "量子研究院", "quantum"),
     "research_center", None),
    ("苏州高等研究院", ("苏州高研院", "苏高院", "sz"), "institute", None),
    ("先进技术研究院", ("先研院", "先进院", "iat"), "institute", "218"),
    ("公共事务学院", ("公事院", "公管院", "公共管理学院"), "school", "216"),
    ("环境学院", ("环境科学与工程系",), "school", "240"),
    ("环境科学与光电技术学院", ("环境光电学院", "环光学院", "环境科学与光电技术学院（科教融合学院）"), "school", "217"),
    ("纳米科学技术学院", ("纳米学院", "纳米科学与技术学院"), "school", "226"),
    ("马克思主义学院", ("马院",), "school", "220"),
    ("未来技术学院", ("未来学院",), "school", None),
    ("精准智能化学全国重点实验室", ("精准智能化学重点实验室",), "laboratory", "249"),
    ("中国科学技术大学附属第一医院", ("附一院", "安徽省立医院", "附属第一医院"), "hospital", "911"),
    ("档案文博院", (), "department", None),
    ("本科生院", ("本科生院（含外语教学中心、体育教学中心、艺术教学中心）",), "department", None),
    ("研究生院", ("研院", "研究生院（校学位委员会办公室）", "研究生院（校学位委员办公室）"), "department", None),
    ("网络信息中心", (), "department", None),
    ("团委", ("校团委",), "department", None),
    ("党政办公室", ("党政办公室、机关党委、网络安全和信息化办公室（合署办公）",), "department", None),
    ("中科大资产经营有限责任公司", (), "department", None),
    ("生物医学工程学院（苏州）", ("生物医学工程学院（苏州）（科教融合学院）", "生物医学工程学院（苏州医工所）"), "school", "174"),
    ("纳米技术与纳米仿生学院", ("纳米技术与纳米仿生学院（科教融合学院）", "纳米技术与纳米仿生学院（苏州纳米所）"), "school", "173"),
    ("财务处", ("财务",), "department", None),
    ("信息与智能学部", ("信息智能学部",), "division", None),
    ("生物医学工程学院", ("生命科学与医学部-生物医学工程学院", "生医工学院"), "school", "916"),
    ("临床医学院", (), "school", None),
    ("国家卓越工程师学院", ("卓越工程师学院",), "school", None),
    ("公共教学部", (), "department", None),
    ("通识教育中心", (), "department", None),
    ("外语教学中心", (), "department", None),
    ("体育教学中心", (), "department", None),
    ("艺术教学中心", (), "department", None),
    ("科学岛分院", ("研究生院科学岛分院", "研究生院科学岛分院（合肥物质院）",
                 "中科院合肥物质研究院", "合肥物质院", "中国科学院合肥物质科学研究院",
                 "中科院合肥物质科学研究院"), "school", "168"),
    ("材料科学与工程学院", ("材料科学与工程学院（科教融合学院）",
                    "材料科学与工程学院（金属研究所）"), "school", "169"),
    ("天文与空间科学学院", ("天文与空间科学学院（科教融合学院）",
                   "天文与空间科学学院（紫金山天文台）"), "school", "170"),
    ("南京天文仪器研制中心", (), "institute", "172"),
    ("应用化学与工程学院", ("应用化学与工程学院（科教融合学院）",
                   "应用化学与工程学院（长春应化所）"), "school", "175"),
    ("能源科学与技术学院", ("能源科学与技术学院（科教融合学院）",
                   "能源科学与技术学院（广州能源所）"), "school", "178"),
    ("稀土学院", ("稀土学院（科教融合学院）", "稀土学院（赣江创新院）"), "school", "179"),
    ("上海研究院", (), "institute", None),
    ("北京研究院", (), "institute", None),
    ("国际金融研究院", (), "institute", None),
    ("校领导", (), "department", None),
    ("免疫应答与免疫治疗全国重点实验室", ("免疫应答与免疫治疗重点实验室",), "laboratory", None),
    ("仿生界面材料科学全国重点实验室", ("仿生界面材料科学重点实验室",), "laboratory", None),
    ("认知智能全国重点实验室", ("认知智能全国重点实验室（联合）",), "laboratory", None),
    ("深空探测全国重点实验室", ("深空探测全国重点实验室（联合）",), "laboratory", None),
    ("空天飞行高温气动全国重点实验室", ("空天飞行高温气动全国重点实验室（联合）",), "laboratory", None),
    ("岩石圈演化与环境演变全国重点实验室", ("岩石圈演化与环境演变全国重点实验室（联合）",), "laboratory", None),
    ("精密大地测量与定位全国重点实验室", ("精密大地测量与定位全国重点实验室（联合）",), "laboratory", None),
    ("先进玻璃材料全国重点实验室", ("先进玻璃材料全国重点实验室（联合）",), "laboratory", None),
    ("视觉健康全国重点实验室", ("视觉健康全国重点实验室（联合）",), "laboratory", None),
    ("先进环境装备与污染防治技术全国重点实验室", (), "laboratory", None),
    ("核探测与核电子学实验室", ("核探测与核电子学国家重点实验室",), "laboratory", None),
    ("语音及语言信息处理国家工程研究中心", ("语音及语言信息处理国家工程研究中心（联合）",
                            "语音及语言信息处理国家工程实验室", "NELSLIP",
                            *PLATFORM_TOPIC_ALIASES["语音及语言信息处理国家工程研究中心"]), "research_center", None),
    ("类脑智能技术及应用国家工程实验室", ("类脑智能实验室",), "laboratory", None),
    ("热安全技术国家地方联合工程研究中心", (), "research_center", None),
    ("大尺度火灾国际联合研究中心", (), "research_center", None),
    ("国家高性能计算中心（合肥）", ("合肥国家高性能计算中心",), "research_center", None),
    ("安徽蒙城地球物理国家野外科学观测研究站", ("蒙城地球物理国家野外科学观测研究站",), "research_center", None),
    ("未来网络试验设施（合肥分中心）", ("国家未来网络试验设施合肥分中心", "未来网络试验设施合肥分中心"),
     "platform", None),
)
PLATFORM_HOMEPAGES = {
    "国家同步辐射实验室": "https://www.nsrl.ustc.edu.cn/",
    "合肥微尺度物质科学国家研究中心": "https://www.hfnl.ustc.edu.cn/",
    "中国科学院量子信息与量子科技创新研究院": "https://www.quantumcas.ac.cn/main.htm",
    "火灾安全全国重点实验室": "https://sklfs.ustc.edu.cn/",
    "精准智能化学全国重点实验室": "https://pichem.ustc.edu.cn/",
    "免疫应答与免疫治疗全国重点实验室": "https://immune.ustc.edu.cn/main.htm",
    "仿生界面材料科学全国重点实验室": "https://bioinspired.sz.ustc.edu.cn/main.htm",
    "语音及语言信息处理国家工程研究中心": "https://nelslip.ustc.edu.cn/",
    "类脑智能技术及应用国家工程实验室": "https://leinao.ustc.edu.cn/",
    "热安全技术国家地方联合工程研究中心": "https://erctst.ustc.edu.cn/",
    "核探测与核电子学实验室": "https://sklpde.ustc.edu.cn/main.htm",
    "大尺度火灾国际联合研究中心": "https://www.sklfs.ustc.edu.cn/5899/list.htm",
    "国家高性能计算中心（合肥）": "https://cs.ustc.edu.cn/_t1744/2020/0905/c22639a448575/pagem.psp",
    "安徽蒙城地球物理国家野外科学观测研究站": "https://mengo.ustc.edu.cn/",
    "未来网络试验设施（合肥分中心）": "https://ceni.ustc.edu.cn/",
}
FACULTY_PATH = re.compile(r"^/(?:[^/]+/(?:zh_CN|en)/index\.htm|[A-Za-z0-9_-]+(?:/index\.jsp|/)?)$")
PERSON_NAME = re.compile(r"[\u3400-\u9fff·・]{2,16}")
LATIN_NAME = re.compile(r"[A-Za-zÀ-ÖØ-öø-ÿ][A-Za-zÀ-ÖØ-öø-ÿ.'’\-]*(?: +[A-Za-zÀ-ÖØ-öø-ÿ][A-Za-zÀ-ÖØ-öø-ÿ.'’\-]*){1,4}")
ENGLISH_HOME = re.compile(
    r"(?:中国科学技术大学|University of Science and Technology of China)\s+.+?--"
    r"(?:Home|.{0,90}Homepage)--(?:Home)?", re.I,
)
EMAIL = re.compile(r"(?<![\w.-])([a-zA-Z0-9_.+-]+)\s*@\s*(?:[a-zA-Z0-9-]+\.)*ustc\.edu\.cn\b", re.I)
ACADEMIC_TITLE = re.compile(r"(?:特任|讲席|长聘|预聘|兼职|助理|副)*(?:教授|研究员|讲师|工程师|博士后)")
LABEL = re.compile(
    r"^\s*(教师英文名称|英文名(?:称)?|英文姓名|电子邮箱|办公电话|办公地点|联系电话|联系电话号码|所在单位|所属单位|"
    r"所属院系|所在院系|职称|专业技术职务|研究方向|研究领域|最后更新时间|联系方式|邮箱|电话)\s*[：:]\s*(.+)$"
)
RESEARCH_LABELS = {"研究方向", "研究领域"}
BIO_LABELS = {"个人简介", "个人介绍", "个人概况"}
BIO_RESEARCH = re.compile(
    r"(?:主要)?研究(?:方向|领域)\s*(?:主要)?(?:包括|为|是|聚焦于|集中于|[：:])\s*[：:]?\s*([^。！？\n]+)"
    r"|(?:主要从事|长期从事|目前从事|研究兴趣包括)\s*[：:]?\s*([^。！？\n]+)"
)
BIO_ROLE = re.compile(r"(?:现任|现为|现就职于|目前任职于|现工作于|任教于)([^。；;！？\n]{1,90})")
HIDDEN_CONTENT = "script, style, [hidden]"
HIDE = HIDDEN_CONTENT + ", [style*='display:none'], [style*='display: none']"
FACULTY_HEADINGS = ".rightconside1 > h1, .rightconside1 > h2, .con_bload > h2, .edu > .tit_in, .account > .tit_in, .t_research_nr > h1"


def research_text(value):
    value = re.sub(r"^\s*(?:研究方向|研究领域)\s*[：:]\s*", "", value or "").strip(" ：:。")
    if value and not re.fullmatch(r"(?:暂无|无|未填写|待补充)(?:相关)?(?:内容|信息)?|[-—]+", value):
        return redact_policy(value[:1000])
    return None


def tabbed_profile(soup):
    tabs = soup.select(".TabbedPanelsTab")
    panels = soup.select(".TabbedPanelsContent")
    research = bio = None
    for tab, panel in zip(tabs, panels):
        label = text(tab).rstrip("：:")
        for node in panel.select(HIDE):
            node.decompose()
        if label in RESEARCH_LABELS:
            research = research or research_text(text(panel))
        elif label in BIO_LABELS:
            bio = bio or text(panel)
    return research, bio


def research_in_bio(bio):
    for match in BIO_RESEARCH.finditer(bio):
        value = next(group for group in match.groups() if group)
        value = re.split(r"[，,]\s*(?:研究成果|成果发表|发表|欢迎|参与|主持|承担|详见|请联系)", value, maxsplit=1)[0]
        if research := research_text(value[:300]):
            return research
    return None


def headed_faculty_content(soup):
    sections = {}
    for heading in soup.select(FACULTY_HEADINGS):
        label = text(heading).rstrip("：:")
        if label.casefold() in {"research focus", "research interest", "research interests", "research areas"}:
            label = "研究方向"
        if label not in RESEARCH_LABELS | BIO_LABELS:
            continue
        values = []
        for node in heading.find_next_siblings():
            if node.name in {"h1", "h2", "h3"} or "tit_in" in node.get("class", []):
                break
            if label in RESEARCH_LABELS:
                for item in node.select("li, p") or [node]:
                    value = re.sub(r"^\[\d+\]\s*", "", text(item))
                    if value := research_text(value):
                        values.append(value)
            elif content := text(node):
                values.append(content)
        if values:
            sections[label] = ("、" if label in RESEARCH_LABELS else "\n").join(dict.fromkeys(values))
    return (sections.get("研究方向") or sections.get("研究领域"),
            "\n".join(value for key, value in sections.items() if key in BIO_LABELS))


def unit_in_bio(connection, clauses):
    candidates = connection.execute(
        "SELECT id, canonical_name, aliases_json FROM org_units WHERE is_active=1 AND unit_type!='university'"
    ).fetchall()
    labels = [(label, row["id"]) for row in candidates
              for label in (row["canonical_name"], *json.loads(row["aliases_json"])) if len(label) >= 4]
    for clause in clauses:
        present = [(clause.index(label), -len(label), unit) for label, unit in labels if label in clause]
        if present:
            return min(present)[2]
    return None


def seed_org_units(connection):
    root = org_unit_id(connection, "中国科学技术大学")
    with write_transaction(connection):
        for old_name, name in (
            ("火灾科学国家重点实验室", "火灾安全全国重点实验室"),
            ("核探测与核电子学国家重点实验室", "核探测与核电子学实验室"),
        ):
            connection.execute(
                """
                UPDATE org_units SET canonical_name=?
                WHERE canonical_name=? AND NOT EXISTS (SELECT 1 FROM org_units WHERE canonical_name=?)
                """, (name, old_name, name),
            )
        for name, aliases, unit_type, code in ORG_UNITS:
            parent = root
            if name in {"生命科学学院", "基础医学院", "生物医学工程学院", "临床医学院", "中国科学技术大学附属第一医院"}:
                parent = org_unit_id(connection, "生命科学与医学部")
            if unit_type in {"laboratory", "research_center", "platform"}:
                source_id, source_url = "research-platforms", PLATFORM_HOMEPAGES.get(name, RESEARCH_PLATFORMS)
            else:
                source_id, source_url = "org-directory", ADMISSIONS_CODES if code else ORG_DIRECTORY
            payload = json.dumps([name, aliases, unit_type, code, parent, source_id, source_url], ensure_ascii=False)
            connection.execute(
                """
                INSERT INTO org_units (canonical_name, aliases_json, unit_type, parent_id,
                    admissions_code, source_id, source_url, source_tier, fetched_at, content_hash)
                VALUES (?, ?, ?, ?, ?, ?, ?, 1, ?, ?)
                ON CONFLICT(canonical_name) DO UPDATE SET
                    aliases_json=excluded.aliases_json, unit_type=excluded.unit_type, parent_id=excluded.parent_id,
                    admissions_code=excluded.admissions_code, source_id=excluded.source_id,
                    source_url=excluded.source_url, fetched_at=excluded.fetched_at, content_hash=excluded.content_hash
                WHERE org_units.content_hash != excluded.content_hash
                """,
                (name, json.dumps(aliases, ensure_ascii=False), unit_type, parent, code,
                 source_id, source_url, utc_now(), sha256(payload.encode())),
            )


def org_unit_id(connection, name):
    if not name:
        return None

    def key(label):
        return title_key(re.sub(r"^中国科学技术大学(?=.)", "", label.strip()))

    units = defaultdict(set)
    for row in connection.execute("SELECT id, canonical_name, aliases_json FROM org_units WHERE is_active=1"):
        for label in (row["canonical_name"], *json.loads(row["aliases_json"])):
            units[key(label)].add(row["id"])
    for candidate in (name, *re.split(r"[、/，,]", name)):
        match = key(candidate)
        if match and len(units[match]) == 1:
            return next(iter(units[match]))
    return None


@dataclass(frozen=True)
class Scholar:
    name_zh: str
    faculty_url: str
    name_en: str | None = None
    email_prefix: str | None = None
    org_unit_id: int | None = None
    title: str | None = None
    research_areas: str | None = None
    office_phone: str | None = None
    published_at: str | None = None

    @property
    def source_url(self):
        return self.faculty_url


def chinese_name(value):
    parts = re.split(r"[/／（(）)]", value)
    for part in parts:
        bare = teacher_name_key(re.sub(rf"(?:{ACADEMIC_TITLE.pattern})$", "", part.strip()))
        if PERSON_NAME.fullmatch(bare):
            return bare
    return ""


def parse_faculty(connection, content, url, listed_name="", listed_unit=""):
    soup = BeautifulSoup(content, "html.parser")
    for node in soup.select(HIDDEN_CONTENT):
        node.decompose()
    name_panel = soup.select_one(
        ".photo .name, .name_span, .teacher_info h3, .teacher-info h3, .teacher-name, "
        ".box-1-middle .name, .t_name, .name h1, .t_photo"
    )
    panel_name = text(name_panel)
    name = chinese_name(panel_name)
    headline = text(soup.title)
    if headline.casefold() == "error" and "不存在或没有上线发布" in text(soup.body):
        raise CollectionError("师资主页未发布或不存在")
    listed_name = listed_name.strip()
    listed_chinese = chinese_name(listed_name)
    english_home = ENGLISH_HOME.fullmatch(headline) or (
        urlsplit(url).path.endswith("/en/index.htm") and LATIN_NAME.fullmatch(panel_name)
    )
    if not name and listed_chinese and (listed_chinese in teacher_name_key(headline) or english_home):
        name = listed_chinese
    listed_latin = listed_name if LATIN_NAME.fullmatch(listed_name) and (
        english_home or listed_name.casefold() in headline.casefold()
    ) else None
    name = name or listed_latin
    if not name:
        raise CollectionError("师资详情未匹配公开姓名")
    tab_research, tab_bio = tabbed_profile(soup)
    for node in soup.select(HIDE):
        node.decompose()
    headed_research, headed_bio = headed_faculty_content(soup)
    bio = "\n".join(dict.fromkeys(filter(None, (
        tab_bio, headed_bio, *(text(node) for node in soup.select(
            ".rightside, .jjside, .tabs_cont_1, .teacher-intro, .personal-profile, "
            ".intro-content, .grjj, .jsjj, #vsb_content, #profile"
        )),
    ))))
    roles = BIO_ROLE.findall(bio)
    labels = {}
    for node in soup.select("li, p, div.jb_inin, .field .xx_p, dd, td"):
        if match := LABEL.match(text(node)):
            labels.setdefault(match[1], match[2].strip())
    email = None
    for bit in (
        *(labels.get(label, "") for label in ("电子邮箱", "邮箱", "联系方式")),
        *(a["href"] for a in soup.select('a[href^="mailto:"]') if a.get("href")),
    ):
        if email := EMAIL.search(bit):
            break
    title = labels.get("职称") or labels.get("专业技术职务")
    if not title:
        for node in soup.select(".contact p, .t_jbxx_nr p, .jjside li, .name h1, .te_one_f"):
            if match := ACADEMIC_TITLE.search(text(node)):
                title = match[0]
                break
    if not title:
        title = next((match[0] for clause in roles if (match := ACADEMIC_TITLE.search(clause))), None)
    if not title and (match := ACADEMIC_TITLE.match((headed_bio or tab_bio or "").strip())):
        title = match[0]
    research = "、".join(dict.fromkeys(
        value for item in soup.select(".tabs_cont_1 .model_list_two, .research-list li")
        if (value := research_text(text(item)))
    ))
    if not research:
        research = research_text(labels.get("研究方向")) or research_text(labels.get("研究领域"))
    if not research:
        for header in soup.select(".box-2-middle .index-title"):
            if text(header) in RESEARCH_LABELS and (research := research_text(text(header.parent.select_one(".text")))):
                break
    research = research or tab_research or headed_research or research_in_bio(bio)
    unit = next((value for label in ("所在单位", "所属单位", "所属院系", "所在院系")
                 if (value := labels.get(label))), listed_unit)
    phone = next((labels[label] for label in ("办公电话", "联系电话", "联系电话号码", "电话")
                  if label in labels), None)
    office_phone = redact_office_phone(phone)
    if not office_phone:
        contact = redact_office_phone(labels.get("联系方式"))
        if contact != "[已脱敏]":
            office_phone = contact
    prefix = email[1].casefold() if email else None
    return Scholar(
        name, url,
        name_en=(labels.get("教师英文名称") or labels.get("英文名") or labels.get("英文名称")
                 or labels.get("英文姓名") or listed_latin),
        email_prefix=prefix if prefix and redact_policy(prefix) == prefix else None,
        org_unit_id=(org_unit_id(connection, unit) or org_unit_id(connection, listed_unit)
                     or unit_in_bio(connection, roles)),
        title=title,
        research_areas=research, office_phone=office_phone,
        published_at=date_in(labels.get("最后更新时间", "")),
    )


PROFILE_FIELDS = ("name_zh", "name_en", "email_prefix", "org_unit_id", "title", "research_areas", "office_phone")


def apply_scholar(connection, candidate, *, mark_verified=False):
    candidate = replace(
        candidate,
        email_prefix=candidate.email_prefix.casefold() if candidate.email_prefix else None,
        name_en=redact_policy(candidate.name_en) if candidate.name_en else None,
        title=redact_policy(candidate.title) if candidate.title else None,
        research_areas=redact_policy(candidate.research_areas) if candidate.research_areas else None,
        office_phone=redact_office_phone(candidate.office_phone) if candidate.office_phone != "[已脱敏]" else candidate.office_phone,
    )
    with write_transaction(connection):
        matches = connection.execute(
            """
            SELECT * FROM scholars WHERE is_active=1 AND (
                lower(email_prefix)=? OR faculty_url=? OR lower(email_prefix) IN (
                    SELECT lower(email_prefix) FROM scholars WHERE faculty_url=? AND email_prefix IS NOT NULL
                )
            )
            """,
            (candidate.email_prefix, candidate.faculty_url, candidate.faculty_url),
        ).fetchall()
        if len(matches) > 1:
            return "SKIP_STALE", "邮箱锚点与主页分别指向不同档案"
        previous = matches[0] if matches else None
        profile = asdict(candidate)
        action, reason = "NEW", "公开档案锚点未收录"
        if previous:
            if (candidate.email_prefix and previous["email_prefix"]
                    and candidate.email_prefix != previous["email_prefix"]):
                return "SKIP_STALE", "同一主页的邮箱锚点冲突"
            if candidate.faculty_url != previous["faculty_url"] and candidate.name_zh != previous["name_zh"]:
                return "SKIP_STALE", "邮箱锚点相同但主页姓名冲突"
            date = candidate.published_at
            old_date = previous["published_at"]
            new_url = (candidate.email_prefix and candidate.faculty_url != previous["faculty_url"] and
                       not connection.execute(
                           "SELECT 1 FROM scholars WHERE faculty_url=? AND lower(email_prefix)=?",
                           (candidate.faculty_url, candidate.email_prefix),
                       ).fetchone())
            if date and old_date and date < old_date:
                if mark_verified and candidate.faculty_url == previous["faculty_url"]:
                    connection.execute("UPDATE scholars SET fetched_at=? WHERE id=?", (utc_now(), previous["id"]))
                return "SKIP_STALE", f"档案日期早于 {old_date}"
            if date and (not old_date or date > old_date):
                action, reason = "UPGRADE", "官方档案更新时间更新"
                for field in PROFILE_FIELDS:
                    profile[field] = profile[field] or previous[field]
            else:
                added = [field for field in PROFILE_FIELDS if not previous[field] and profile[field]]
                if new_url:
                    added.append("faculty_url")
                if not added:
                    if mark_verified and candidate.faculty_url == previous["faculty_url"]:
                        connection.execute("UPDATE scholars SET fetched_at=? WHERE id=?", (utc_now(), previous["id"]))
                    return "SKIP_STALE", "已有档案，未发现更新日期或可补全字段"
                action, reason = "ENRICH", "补全 " + "、".join(added)
                for field in PROFILE_FIELDS:
                    profile[field] = previous[field] or profile[field]
                profile["published_at"] = old_date
                if not new_url:
                    profile["faculty_url"] = previous["faculty_url"]
        save_scholar_version(connection, profile, previous)
    return action, reason


def save_scholar_version(connection, profile, previous, *, fetched_at=None):
    digest = sha256(json.dumps(profile, ensure_ascii=False, sort_keys=True).encode())
    cursor = connection.execute(
        """
        INSERT INTO scholars (name_zh, name_en, email_prefix, org_unit_id, title, research_areas,
            faculty_url, office_phone, source_id, source_url, source_tier, published_at, fetched_at,
            content_hash, course_db_teacher_name)
        VALUES (:name_zh, :name_en, :email_prefix, :org_unit_id, :title, :research_areas,
            :faculty_url, :office_phone, 'faculty', :faculty_url, 1, :published_at, :fetched_at,
            :content_hash, :course_name)
        """,
        profile | {"fetched_at": fetched_at or utc_now(), "content_hash": digest,
                   "course_name": previous["course_db_teacher_name"] if previous else None},
    )
    if previous:
        connection.execute("UPDATE scholars SET is_active=0, superseded_by=? WHERE id=?",
                           (cursor.lastrowid, previous["id"]))
        same_name = teacher_name_key(previous["name_zh"]) == teacher_name_key(profile["name_zh"])
        connection.execute("UPDATE research_labs SET scholar_id=? WHERE is_active=1 AND scholar_id=?",
                           (cursor.lastrowid if same_name else None, previous["id"]))
    return cursor.lastrowid


def teacher_name_key(name):
    return re.sub(r"\s+", "", unicodedata.normalize("NFKC", name))


def link_course_teachers(connection, path=COURSE_DB):
    teacher_names = defaultdict(list)
    path = Path(path).resolve()
    wal = path.with_name(path.name + "-wal")
    uri = path.as_uri() + "?mode=ro"
    # The checkpointed course snapshot can be read without creating WAL sidecars.
    # Retain the normal read-only view if an existing WAL contains changes.
    try:
        has_wal = wal.stat().st_size > 0
    except FileNotFoundError:
        has_wal = False
    if not has_wal:
        uri += "&immutable=1"
    with closing(sqlite3.connect(uri, uri=True)) as courses:
        for (name,) in courses.execute("SELECT name FROM teachers WHERE name IS NOT NULL"):
            if name := name.strip():
                teacher_names[teacher_name_key(name)].append(name)
    linked = ambiguous = 0
    with write_transaction(connection):
        scholars = defaultdict(list)
        for row in connection.execute("SELECT id, name_zh, course_db_teacher_name FROM scholars WHERE is_active=1"):
            scholars[teacher_name_key(row["name_zh"])].append(row)
        for key, rows in scholars.items():
            names = teacher_names[key]
            match = names[0] if len(names) == len(rows) == 1 else None
            linked += bool(match)
            ambiguous += len(rows) if names and not match else 0
            connection.executemany("UPDATE scholars SET course_db_teacher_name=? WHERE id=?",
                                   [(match, row["id"]) for row in rows if row["course_db_teacher_name"] != match])
    return linked, ambiguous


def profile_url(base, href):
    url = public_link(base, href, {FACULTY})
    if url and redact_policy(unquote(url)) == unquote(url) and FACULTY_PATH.fullmatch(urlsplit(url).path):
        parsed = urlsplit(url)
        return urlunsplit(("https", parsed.netloc, parsed.path, "", ""))
    return ""


def excluded_profile_reason(base, href):
    if not href or href.strip().startswith("#"):
        return "无公开链接"
    try:
        url = urlsplit(urljoin(base, href.strip()))
    except ValueError:
        return "无效链接"
    if url.scheme not in {"http", "https"}:
        return "非公开网页链接"
    if url.hostname != FACULTY:
        return "跨域链接"
    if url.path.rsplit("/", 1)[-1].casefold() == "tipmsg.jsp":
        return "未开通主页"
    if not FACULTY_PATH.fullmatch(url.path):
        return "其他站内页面"
    return "未通过链接校验"


def diverse_profiles(connection, profiles, coverage):
    by_unit = defaultdict(deque)
    unit_ids = {}
    for profile in profiles.values():
        label = profile[1]
        if label not in unit_ids:
            unit_ids[label] = org_unit_id(connection, label)
        by_unit[unit_ids[label]].append(profile)
    ordered_units = sorted(by_unit, key=lambda unit: (unit is None, coverage[unit]))
    while by_unit:
        for unit in ordered_units:
            if unit not in by_unit:
                continue
            yield by_unit[unit].popleft()
            if not by_unit[unit]:
                del by_unit[unit]


def collect_faculty(connection, limit=60, on_source=None, *, refresh_existing=False,
                    resume_since=None, on_progress=None):
    seed_org_units(connection)
    active = connection.execute(
        "SELECT faculty_url, org_unit_id, fetched_at FROM scholars WHERE is_active=1"
    ).fetchall()
    existing = {row["faculty_url"] for row in active
                if not refresh_existing or (resume_since and row["fetched_at"] >= resume_since)}
    coverage = Counter(row["org_unit_id"] for row in active)
    sources = {row["id"]: row for row in connection.execute(
        "SELECT * FROM source_registry WHERE id IN ('faculty', 'hr')")}
    hr = SourceRun(sources["hr"]["name"], sources["hr"]["source_url"])
    run = SourceRun(sources["faculty"]["name"], sources["faculty"]["source_url"])
    errors = (httpx.HTTPError, CollectionError)
    with httpx.Client(timeout=10, trust_env=False) as client:
        fetcher = PublicFetcher(client, {FACULTY, "hr.ustc.edu.cn"})
        try:
            response = fetcher.get(hr.url)
            soup = BeautifulSoup(response.content, "html.parser")
            baseline = text(soup.select_one("#oInfoContent")) or text(soup)
            match = re.search(
                r"(?:截至\s*(20\d{2}年\s*\d{1,2}月)[^。]{0,40}?)?"
                r"(?:教学与科研人员|教学科研人员|专任教师)\s*([\d,，]+)\s*人", baseline,
            )
            if not match:
                raise CollectionError("官网页面改版或未匹配师资总数")
            hr.fetched = 1
            hr.notes.append(f"{match[1] or '统计日期未公布'}，{match[2]} 人（官网统计口径）")
        except errors as exc:
            hr.status, hr.failed = "失败", 1
            hr.notes.append(failure_message(exc))
        record_source_run(connection, sources["hr"], hr, fetcher)
        if on_source:
            on_source(hr)
        profiles = {}
        queues = deque()
        paginated = deque()
        try:
            home = fetcher.get(run.url)
            soup = BeautifulSoup(home.content, "html.parser")
            entries = {text(a).casefold(): public_link(str(home.url), a["href"], {FACULTY})
                       for a in soup.select(".word_list a[href]") if len(text(a)) == 1}
            # Pull from several first pages before returning to any single surname group.
            queues.extend(entries[letter] for letter in "alwzhcysxqgjmtdbfknpr" if entries.get(letter))
            queues.extend(url for url in entries.values() if url and url not in queues)
            if not queues:
                raise CollectionError("师资字母索引 DOM 未匹配")
        except errors as exc:
            run.failed += 1
            run.notes.append(failure_message(exc))
        visited, skipped = set(), set()
        listed, excluded = 0, Counter()
        # Sample every surname's first page before deciding whether to go deeper.
        while queues or (paginated and len(profiles) < limit):
            url = (queues or paginated).popleft()
            if url in visited:
                continue
            visited.add(url)
            try:
                response = fetcher.get(url)
                base = str(response.url)
                page = BeautifulSoup(response.content, "html.parser")
                for name_node in page.select(".tc_list .tc_name"):
                    listed += 1
                    anchor = name_node if name_node.name == "a" else name_node.find_parent("a", href=True)
                    href = anchor.get("href", "") if anchor else ""
                    if profile := profile_url(base, href):
                        if profile in existing:
                            skipped.add(profile)
                        else:
                            profiles.setdefault(profile, (text(name_node), text(anchor.select_one(".yx_name")), profile))
                    else:
                        excluded[excluded_profile_reason(base, href)] += 1
                next_page = page.find("a", string=re.compile(r"^\s*下页\s*$"), href=True)
                if next_page and (next_url := public_link(base, next_page["href"], {FACULTY})):
                    paginated.append(next_url)
            except errors as exc:
                run.failed += 1
                run.notes.append(f"师资列表（{failure_message(exc)}）")
        units = set()
        unresolved = Counter()
        total = min(limit, len(profiles))
        unique = len(profiles) + len(skipped)
        excluded_count = sum(excluded.values())
        index_summary = (f"师资索引 {len(visited)} 页，目录条目 {listed}，唯一白名单主页 {unique}，"
                         f"重复 {listed - unique - excluded_count}，未提供受支持主页 {excluded_count}")
        if excluded:
            index_summary += "（" + "、".join(f"{reason} {n}" for reason, n in excluded.most_common()) + "）"
        if on_progress:
            on_progress(f"{index_summary} · 待处理 {total}")
        for index, (name, unit, url) in enumerate(islice(diverse_profiles(connection, profiles, coverage), limit), 1):
            try:
                response = fetcher.get(url)
                canonical = profile_url(str(response.url), str(response.url))
                if not canonical:
                    raise CollectionError("重定向未指向教师详情")
                scholar = parse_faculty(connection, response.content, canonical, name, unit)
                run.fetched += 1
                if scholar.org_unit_id:
                    units.add(scholar.org_unit_id)
                elif unit:
                    unresolved[redact_policy(unit)] += 1
                action, reason = apply_scholar(connection, scholar, mark_verified=True)
                run.decisions.append((action, scholar, reason))
            except errors as exc:
                run.failed += 1
                run.notes.append(f"详情 {redact_policy(name)}（{failure_message(exc)}）")
            if on_progress and (index % 100 == 0 or index == total):
                on_progress(f"师资详情 · {index}/{total} · 成功解析 {run.fetched} · 失败 {run.failed}")
        if not run.fetched and (run.failed or not skipped):
            run.status = "失败"
        elif run.failed:
            run.status = "部分成功"
        run.notes.insert(0, f"成功解析档案涉及 {len(units)} 个已归一单位")
        run.notes.append(index_summary)
        if unresolved:
            run.notes.append("未归一列表单位：" + "、".join(f"{name}（{count}）" for name, count in unresolved.most_common(12)))
        if skipped:
            run.notes.append(f"跳过 {len(skipped)} 个已入库有效主页")
        try:
            linked, ambiguous = link_course_teachers(connection)
            run.notes.insert(1, f"课程库只读关联 {linked} 人，同名歧义留空 {ambiguous} 人")
        except sqlite3.Error as exc:
            run.notes.insert(1, f"课程库只读关联失败（{type(exc).__name__}）")
            if run.status == "成功":
                run.status = "部分成功"
        record_source_run(connection, sources["faculty"], run, fetcher)
        if on_source:
            on_source(run)
    return [hr, run]


LAB_LISTS = {
    "institution": ("syslb.jsp?urltype=tree.TreeTempUrl&wbtreeid=1002", ".row_team h2 a[href]"),
    "team": ("team_list.jsp?urltype=tree.TreeTempUrl&wbtreeid=1012", ".list_box5 li > a[href]"),
}
LAB_HOME = re.compile(r"^/[^/]+/(?:zh_CN|en)/index\.htm$")
LAB_NOISE = re.compile(r"班级|英才班|实验班主页|校友班|主页未开通|尚未开通|尚未发布")
LAB_MORE = re.compile(r"【?(?:更多|详细|查看更多|查看详情|more|view details)】?", re.I)
LEADER_LABEL = re.compile(
    r"(?:负责人|课题组长|实验室主任|团队领导|Team Leader|Principal Investigator)\s*(?:[：:]|为|是)\s*([^\n，,。；;]{1,55})",
    re.I,
)
LAB_FIELDS = {
    "leader_name": {"团队领导", "团队负责人", "实验室负责人", "课题组组长", "负责人",
                    "team leader", "principal investigator"},
    "research_areas": {"研究方向", "主要研究方向", "研究领域", "research direction", "research directions",
                       "research areas", "research interests"},
    "summary": {"团队简介", "实验室简介", "机构简介", "简介", "团队介绍", "实验室介绍", "研究概况",
                "team profile", "team introduction", "introduction to laboratory", "about the lab"},
}
LAB_BODY = ".format_content, .artical, .article-content, .v_news_content, .row-b .txt, main article, #sub_right_main"
LAB_CONTACT = re.compile(r"^(?:电子?(?:邮件|邮箱)|电邮|手机|联系(?:方式|地址|电话)|电话|传真|地址|邮编|e-mail|tel\.?|phone|address)\s*[：:]", re.I)
LAB_FOCUS = re.compile(r"(?:主要)?(?:致力于|聚焦于|围绕着?)\s*([^。；]{2,220}?)(?:等?(?:领域|方向)|开展研究|。|$)")
LAB_AFFILIATION = re.compile(r"(?:隶属(?:于)?|依托(?:于)?|由)([^，。；\n]{4,70})(?:学院|分院|学部|研究院|研究中心)")


@dataclass(frozen=True)
class ResearchLab:
    name: str
    lab_url: str
    source_id: str
    source_url: str
    leader_name: str | None = None
    org_unit_id: int | None = None
    research_areas: str | None = None
    summary: str | None = None
    published_at: str | None = None

    @property
    def title(self):
        return self.name


def lab_link(base, href, host):
    url = public_link(base, href, {host})
    if not url or redact_policy(unquote(url)) != unquote(url):
        return ""
    parsed = urlsplit(url)
    return urlunsplit(("https", parsed.netloc, parsed.path, parsed.query, ""))


def leader_name(value):
    value = re.split(r"[（(]|\s*(?:院士|博士|博导|老师|特任|讲席|副?教授|副?研究员|主任)", value, maxsplit=1)[0]
    value = teacher_name_key(value).strip("：:")
    if re.fullmatch(r"[\u3400-\u9fff·・]{2,8}", value) and value not in LAB_FIELDS["leader_name"]:
        return value
    return None


def labeled_leader(body):
    if match := LEADER_LABEL.search(body):
        return leader_name(match[1])


def lab_body(node, field):
    if not node:
        return None
    for element in node.select("a.more, .more"):
        element.decompose()
    labels = LAB_FIELDS[field]
    lines = []
    for raw in node.stripped_strings:
        line = raw.strip(" ：:／/")
        if line in {"承担项目", "科研项目"} and field == "research_areas":
            break
        if line.casefold() in labels or LAB_CONTACT.match(line) or LAB_MORE.fullmatch(line):
            continue
        if line:
            lines.append(line)
    return research_text(" ".join(lines))


def lab_section(soup, field):
    labels = LAB_FIELDS[field]
    for heading in soup.select("h1, h2, h3, h4, .title, .same-title"):
        key = re.split(r"\s+[/／]", text(heading), maxsplit=1)[0].rstrip("：:").casefold()
        if key not in labels or heading.find_parent(["nav", "footer"]):
            continue
        parent = heading.parent
        # Some templates put the section title in a separate block.
        if field == "leader_name":
            for node in (heading.find_next_sibling(), parent.find_next_sibling()):
                if node and (name := labeled_leader(node.get_text("\n", strip=True))
                             or leader_name(text(node.select_one(".name, h2, h3, h4")) or text(node))):
                    return name
        else:
            for node in (heading.find_next_sibling(), parent.find_next_sibling()):
                # Limit this fallback to content panels associated with a labeled heading.
                if node and node.name in {"div", "section", "p", "ul"}:
                    if value := lab_body(BeautifulSoup(str(node), "html.parser"), field):
                        return value
    return None


def _lab_home(connection, soup, name, url, source_id, listed_leader):
    for node in soup.select(HIDE):
        node.decompose()
    labels = {}
    for node in soup.select("li, p, dd, .name, .leader"):
        if match := LABEL.match(text(node)):
            labels.setdefault(match[1], match[2])
    org = next((unit for key in ("所在单位", "所属单位", "所属院系", "所在院系")
                if (unit := org_unit_id(connection, labels.get(key)))), None)
    direction = research_text(labels.get("研究方向")) or research_text(labels.get("研究领域"))
    if not direction:
        direction = lab_body(soup.select_one(".research"), "research_areas") or lab_section(soup, "research_areas")
    summary = lab_section(soup, "summary")
    if not summary:
        summary = lab_body(soup.select_one(".intro-t .intro-r, .intro-t .intro-text, .ban .desc"), "summary")
    name_of_leader = next(
        (person for node in soup.select("li, p, dd, .name, .leader") if (person := labeled_leader(text(node)))),
        None,
    )
    return ResearchLab(
        name=name, lab_url=url, source_id=source_id, source_url=url,
        leader_name=name_of_leader or listed_leader or lab_section(soup, "leader_name"),
        org_unit_id=org or org_unit_id(connection, name),
        research_areas=direction, summary=summary,
    )


def _lab_subpages(soup, home, host):
    sections = {}
    home_prefix = urlsplit(home).path.rsplit("/", 1)[0] + "/"
    for anchor in soup.select("a[href]"):
        label = text(anchor).strip(" ：:").casefold()
        for field, labels in LAB_FIELDS.items():
            if label not in labels or field in sections:
                continue
            link = lab_link(home, anchor["href"], host)
            if link and urlsplit(link).path.startswith(home_prefix) and urlsplit(link).path != urlsplit(home).path:
                sections[field] = link
    return sections


def _complete_lab(connection, soup, candidate, fetcher, host, run):
    sections = _lab_subpages(soup, candidate.lab_url, host)
    for field, link in sections.items():
        if getattr(candidate, field) and (field != "leader_name" or candidate.org_unit_id):
            continue
        try:
            response = fetcher.get(link)
            landed = lab_link(candidate.lab_url, str(response.url), host)
            if not landed or not urlsplit(landed).path.startswith(urlsplit(candidate.lab_url).path.rsplit("/", 1)[0] + "/"):
                continue
            page = BeautifulSoup(response.content, "html.parser")
            for node in page.select(HIDE):
                node.decompose()
            body = page.select_one(LAB_BODY)
            if not body:
                continue
            if field == "leader_name":
                name = (labeled_leader(body.get_text("\n", strip=True))
                        or leader_name(text(body.find_previous_sibling(["h2", "h3", "h4"])))
                        or leader_name(text(body.parent.select_one("h2, h3, h4")))
                        or leader_name(text(page.select_one(
                            ".art_title, .artical h3, .format_content h3, .m-info-a1 .name h3"
                        )))
                        or lab_section(page, field))
                if name:
                    org = candidate.org_unit_id or unit_in_bio(connection, [text(body)[:300]])
                    candidate = replace(candidate, leader_name=name, org_unit_id=org)
            elif value := lab_body(body, field):
                candidate = replace(candidate, **{field: value})
        except (CollectionError, httpx.HTTPError) as exc:
            run.failed += 1
            run.notes.append(f"{candidate.name} 子栏目（{failure_message(exc)}）")
    if candidate.summary:
        updates = {}
        if not candidate.research_areas:
            focus = LAB_FOCUS.search(candidate.summary)
            updates["research_areas"] = (research_in_bio(candidate.summary)
                                         or research_text(focus[1] if focus else None))
        if not candidate.org_unit_id:
            updates["org_unit_id"] = unit_in_bio(
                connection, [match[0] for match in LAB_AFFILIATION.finditer(candidate.summary)],
            )
        if not candidate.leader_name:
            updates["leader_name"] = labeled_leader(candidate.summary)
        candidate = replace(candidate, **updates)
    return candidate


def _featured_teams(soup, base, host):
    featured = {}
    for anchor in soup.select(".list_box2 li a[href], .list_box3 li a[href], .list_box4 li a[href]"):
        url = lab_link(base, anchor["href"], host)
        name = redact_policy(unescape(text(anchor))).strip()
        if not name or LAB_MORE.fullmatch(name) or LAB_NOISE.search(name) or not LAB_HOME.fullmatch(urlsplit(url).path):
            continue
        context = anchor.find_parent("li").get_text("\n", strip=True).replace("：\n", "：")
        leader = labeled_leader(context)
        directions = [area for match in re.finditer(r"研究(?:方向|领域)\s*[：:]\s*([^\n]+)", context)
                      if (area := research_text(match[1]))]
        slug = urlsplit(url).path.split("/")[1]
        prior = featured.get(slug)
        previous_directions = prior[3] if prior else []
        featured[slug] = (url, name, leader or (prior[2] if prior else None),
                          list(dict.fromkeys([*previous_directions, *directions])))
    return featured


def _save_lab(connection, candidate):
    with write_transaction(connection):
        scholar_id = None
        previous = connection.execute(
            "SELECT * FROM research_labs WHERE is_active=1 AND lab_url=?", (candidate.lab_url,),
        ).fetchone()
        profile = asdict(candidate)
        profile.pop("published_at")
        if previous:
            for field in ("leader_name", "org_unit_id", "research_areas", "summary"):
                profile[field] = profile[field] or previous[field]
        digest = sha256(json.dumps(profile, ensure_ascii=False, sort_keys=True).encode())
        if profile["leader_name"]:
            key = teacher_name_key(profile["leader_name"])
            leaders = [row for row in connection.execute(
                "SELECT * FROM scholars WHERE is_active=1 AND name_zh IS NOT NULL"
            ) if teacher_name_key(row["name_zh"]) == key]
            if len(leaders) == 1:
                leader = leaders[0]
                scholar_id = leader["id"]
                fields = {field: leader[field] or profile[field] for field in ("research_areas", "org_unit_id")}
                if leader["faculty_url"] and any(value != leader[field] for field, value in fields.items()):
                    faculty = {field: leader[field] for field in Scholar.__dataclass_fields__}
                    scholar_id = save_scholar_version(connection, faculty | fields, leader,
                                                      fetched_at=leader["fetched_at"])
        if previous and previous["content_hash"] == digest:
            if previous["scholar_id"] != scholar_id:
                connection.execute("UPDATE research_labs SET scholar_id=? WHERE id=?", (scholar_id, previous["id"]))
                return "ENRICH", "更新现行负责人关联"
            return "SKIP_STALE", "已收录相同的实验室首页内容"
        if previous:
            connection.execute("UPDATE research_labs SET is_active=0 WHERE id=?", (previous["id"],))
        cursor = connection.execute(
            """
            INSERT INTO research_labs (name, leader_name, scholar_id, org_unit_id, research_areas, summary,
                lab_url, source_id, source_url, source_tier, fetched_at, content_hash)
            VALUES (:name, :leader_name, :scholar_id, :org_unit_id, :research_areas, :summary,
                :lab_url, :source_id, :source_url, 1, :fetched_at, :content_hash)
            """,
            profile | {"scholar_id": scholar_id, "fetched_at": utc_now(), "content_hash": digest},
        )
        if previous:
            connection.execute("UPDATE research_labs SET superseded_by=? WHERE id=?", (cursor.lastrowid, previous["id"]))
            return "UPGRADE", "实验室公开内容更新"
        return "NEW", "新收录的公开实验室或科研团队"


def collect_labs(connection, on_source=None):
    seed_org_units(connection)
    sources = connection.execute("SELECT * FROM source_registry WHERE id IN ('institution', 'team') ORDER BY rowid").fetchall()
    runs = []
    for source in sources:
        host = source["domain"]
        path, selector = LAB_LISTS[source["id"]]
        url = lab_link(source["source_url"], path, host)
        list_path = urlsplit(url).path
        run = SourceRun(source["name"], url)
        runs.append(run)
        profiles, visited = {}, set()
        with httpx.Client(timeout=10, trust_env=False) as client:
            fetcher = PublicFetcher(client, {host}, interval=source["min_interval"])
            while url and url not in visited:
                visited.add(url)
                try:
                    response = fetcher.get(url)
                    page = BeautifulSoup(response.content, "html.parser")
                    anchors = page.select(selector)
                    validate_rows([(text(anchor), anchor["href"]) for anchor in anchors])
                    for anchor in anchors:
                        name = redact_policy(unescape(text(anchor))).strip()
                        profile = lab_link(str(response.url), anchor["href"], host)
                        if not name or LAB_NOISE.search(name) or not LAB_HOME.fullmatch(urlsplit(profile).path):
                            continue
                        context = anchor.find_parent("li") or anchor.parent
                        leader = labeled_leader(context.get_text("\n", strip=True).replace("：\n", "："))
                        profiles.setdefault(profile, (name, leader))
                    next_page = page.find("a", string=re.compile(r"^\s*下页\s*$"), href=True)
                    url = lab_link(str(response.url), next_page["href"], host) if next_page else ""
                    if url and urlsplit(url).path != list_path:
                        raise CollectionError("目录翻页未指向同一公开列表")
                except (CollectionError, httpx.HTTPError) as exc:
                    run.failed += 1
                    run.notes.append(f"目录（{failure_message(exc)}）")
                    break
            featured = {}
            if source["id"] == "team":
                try:
                    home = fetcher.get(source["source_url"])
                    featured = _featured_teams(BeautifulSoup(home.content, "html.parser"), str(home.url), host)
                    slugs = {urlsplit(profile).path.split("/")[1] for profile in profiles}
                    for slug, (featured_url, name, leader, _) in featured.items():
                        if slug not in slugs:
                            profiles[featured_url] = (name, leader)
                except (CollectionError, httpx.HTTPError) as exc:
                    run.notes.append(f"团队首页补充资料（{failure_message(exc)}）")
            skipped = 0
            for profile, (name, leader) in profiles.items():
                try:
                    response = fetcher.get(profile)
                    canonical = lab_link(profile, str(response.url), host)
                    soup = BeautifulSoup(response.content, "html.parser")
                    if not LAB_HOME.fullmatch(urlsplit(canonical).path) or LAB_NOISE.search(text(soup.title)):
                        skipped += 1
                        continue
                    tab = featured.get(urlsplit(profile).path.split("/")[1])
                    candidate = _lab_home(connection, soup, name, canonical, source["id"],
                                          leader or (tab[2] if tab else None))
                    candidate = _complete_lab(connection, soup, candidate, fetcher, host, run)
                    if tab and tab[3] and not candidate.research_areas:
                        candidate = replace(candidate, research_areas="、".join(tab[3])[:1000])
                    action, reason = _save_lab(connection, candidate)
                    run.decisions.append((action, candidate, reason))
                    run.fetched += 1
                except (CollectionError, httpx.HTTPError) as exc:
                    run.failed += 1
                    run.notes.append(f"{name} 详情（{failure_message(exc)}）")
            run.notes.insert(0, f"目录 {len(visited)} 页，候选主页 {len(profiles)}，跳过未开通 {skipped}")
            if not run.fetched:
                run.status = "失败"
            elif run.failed:
                run.status = "部分成功"
            record_source_run(connection, source, run, fetcher)
        if on_source:
            on_source(run)
    return runs
