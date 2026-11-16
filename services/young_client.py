# -*- coding: utf-8 -*-
"""
young_client.py — 青春科大智慧团学（young.ustc.edu.cn）活动数据客户端

数据源抽象：BaseYoungProvider 定义统一接口
- EncryptedHttpProvider：当前加密 HTTP 协议实现（AES-128-CBC，密钥由 token 派生）
- 未来学校开放官方接口后，实现 BaseYoungProvider 即可无缝替换（架构预留）

关键协议要点（已用真实账号实测验证）：
- 认证：请求头 X-Access-Token；使用诚实的应用 UA，不伪造浏览器请求头
- 加密：AES-128-CBC + ZeroPadding，key = token[-32:][16:32]，iv = token[-32:][0:16]
- GET 请求：URL 带 _t(毫秒) + requestParams(百分号编码的 base64 密文)
- 分页：明文 {"_t":..., "pageNo":1, "pageSize":50}
"""
import base64
import json
import logging
import time
import urllib.parse
from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional

import requests
from Crypto.Cipher import AES

log = logging.getLogger("xiaowo.young")

# young 平台后端与图片前缀（已实测）
YOUNG_BASE = "https://young.ustc.edu.cn/login/wisdom-group-learning-bg"
YOUNG_PIC_PREFIX = "https://young.ustc.edu.cn/login/"


def parse_dt(s) -> Optional[datetime]:
    """解析 young 平台时间字符串 "2026-08-31 23:30:00" → datetime"""
    if not s:
        return None
    s = str(s).strip()
    if not s:
        return None
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d"):
        try:
            return datetime.strptime(s, fmt)
        except ValueError:
            continue
    return None


def _to_int(v) -> int:
    """数字容错转换（平台偶发返回 "1.2k" 等非纯数字串，避免整次拉取失败）。"""
    try:
        return int(v)
    except (TypeError, ValueError):
        return 0


def _contact_text(link_man, tel) -> str:
    """联系人+电话拼接（如 "徐小航 13391061820"），双方留空则空串。"""
    parts = [str(x).strip() for x in (link_man, tel) if x not in (None, "")]
    return " ".join(parts)


@dataclass
class YoungActivity:
    """标准化的活动模型（与 young 平台原始字段解耦）"""
    id: str = ""
    name: str = ""
    start_time: Optional[str] = None   # st 活动开始
    end_time: Optional[str] = None     # et 活动结束
    apply_start: Optional[str] = None  # applySt 报名开始
    apply_end: Optional[str] = None    # applyEt 报名截止
    pic: str = ""
    organizer: str = ""      # businessDeptName 主办组织
    sponsor: str = ""        # sponsor_dictText 指导/赞助方
    category: str = ""       # itemCategory_dictText 分类
    module: str = ""         # m/z/t 等模块
    fav_count: int = 0
    people_num: int = 0
    service_hour: str = ""
    description: str = ""    # baseContent 活动简介
    # 2026-09-02 实测补充：地点/校区/联系人/参与形式（列表字段；无值时可查详情）
    place_info: str = ""     # placeInfo 地点（教室号/场地名，needPlaceApply=1 时才有）
    xq: str = ""             # xq 校区（大多为空，平台少填）
    contact: str = ""        # linkMan(tel) 联系人+电话
    form: str = ""           # form_dictText 参与形式（现场参与/提交作品）
    raw: dict = field(default_factory=dict)

    @property
    def pic_url(self) -> str:
        return YOUNG_PIC_PREFIX + self.pic if self.pic else ""

    @property
    def apply_deadline(self) -> Optional[datetime]:
        return parse_dt(self.apply_end)

    @property
    def start_dt(self) -> Optional[datetime]:
        return parse_dt(self.start_time)

    @property
    def end_dt(self) -> Optional[datetime]:
        return parse_dt(self.end_time)


class BaseYoungProvider:
    """数据源抽象：未来官方开放接口只需实现 fetch_enrolment_activities"""

    def fetch_enrolment_activities(self, page_size: int = 50) -> list[YoungActivity]:
        raise NotImplementedError


class EncryptedHttpProvider(BaseYoungProvider):
    """加密 HTTP 协议实现（当前唯一实现，协议已实测验证）"""

    MAX_PAGES = 20  # 翻页上限，防止异常数据导致无限翻页

    def __init__(self, token: str, timeout: int = 25):
        if not token or len(token) < 32:
            raise ValueError(
                f"YOUNG_TOKEN 无效：长度需 ≥32 位（实际 {len(token or '')} 位），请检查 .env 配置")
        self.token = token
        self.timeout = timeout
        tk = token[-32:]
        self._key = tk[16:32]
        self._iv = tk[0:16]

    def _encrypt(self, plain: str) -> str:
        """AES-128-CBC + ZeroPadding → base64（与前端 encry_http_v1 一致）"""
        raw = plain.encode("utf-8")
        pad = (16 - len(raw) % 16) % 16
        raw += b"\x00" * pad
        cipher = AES.new(self._key.encode(), AES.MODE_CBC, self._iv.encode())
        return base64.b64encode(cipher.encrypt(raw)).decode("ascii")

    def _get(self, path: str, payload: Optional[dict] = None) -> dict:
        _t = int(time.time() * 1000)
        plain = dict(payload) if payload else {}
        plain["_t"] = _t
        enc = self._encrypt(json.dumps(plain, ensure_ascii=False))
        url = f"{YOUNG_BASE}{path}?_t={_t}&requestParams={urllib.parse.quote(enc, safe='')}"
        deadline = getattr(self, "_request_deadline", None)
        self._request_deadline = None
        remaining = min(self.timeout, deadline - time.monotonic()) if deadline is not None else self.timeout
        if remaining <= 0:
            raise RuntimeError("青春科大查询超时")
        try:
            resp = requests.get(
                url, headers={"X-Access-Token": self.token, "User-Agent": "XiaowaAssistant/1.0"},
                timeout=remaining, allow_redirects=False)
            if resp.status_code != 200:
                raise RuntimeError("青春科大接口暂不可用")
            data = resp.json()
        except (requests.RequestException, ValueError):
            raise RuntimeError("青春科大接口暂不可用") from None
        if not isinstance(data, dict) or data.get("success") is not True:
            raise RuntimeError("青春科大登录态不可用，请重新登录")
        return data

    def fetch_enrolment_activities(self, page_size: int = 50) -> list[YoungActivity]:
        """拉取“报名中”活动列表（翻页取满，最多 MAX_PAGES 页；不足一页即停止）。"""
        return self._fetch_item_list("/mobile/item/enrolmentList", page_size)

    def fetch_end_activities(self, page_size: int = 50) -> list[YoungActivity]:
        """拉取“已结束”活动列表（2026-08-22 实测打通，字段与报名中同构）。"""
        return self._fetch_item_list("/mobile/item/endList", page_size)

    def _fetch_item_list(self, path: str, page_size: int) -> list[YoungActivity]:
        activities: list[YoungActivity] = []
        if type(page_size) is not int or not 1 <= page_size <= 100:
            raise RuntimeError("青春科大查询分页参数无效")
        deadline = time.monotonic() + 30
        expected_total = None
        seen = set()
        for page_no in range(1, self.MAX_PAGES + 1):
            if time.monotonic() >= deadline:
                raise RuntimeError("青春科大查询超时")
            self._request_deadline = deadline
            data = self._get(path, {"pageNo": page_no, "pageSize": page_size})
            if time.monotonic() >= deadline:
                raise RuntimeError("青春科大查询超时")
            result = data.get("result") if isinstance(data, dict) else None
            records = result.get("records") if isinstance(result, dict) else None
            total = result.get("total") if isinstance(result, dict) else None
            if (not isinstance(records, list) or type(total) is not int or total < 0
                    or total > page_size * self.MAX_PAGES
                    or any(not isinstance(row, dict) or not row.get("id") for row in records)
                    or len(records) != min(page_size, max(0, total - len(activities)))):
                raise RuntimeError("青春科大返回的活动分页不完整")
            if expected_total is None:
                expected_total = total
            elif expected_total != total:
                raise RuntimeError("青春科大活动总数发生变化，请重试")
            # 2026-10-28 实测：pageNo/pageSize 确实改变 records，但响应的
            # current/size/pages 固定使用默认 1/10，不能拿这些陈旧字段判漏页。
            # 以稳定 total、每页实际条数、跨页唯一 ID 和最终总数验证完整性。
            for r in records:
                if str(r["id"]) in seen:
                    raise RuntimeError("青春科大活动分页重复，请重试")
                seen.add(str(r["id"]))
                activities.append(YoungActivity(
                    id=r.get("id", ""),
                    name=r.get("itemName", ""),
                    start_time=r.get("st"),
                    end_time=r.get("et"),
                    apply_start=r.get("applySt"),
                    apply_end=r.get("applyEt"),
                    pic=r.get("pic", ""),
                    organizer=r.get("businessDeptName", ""),
                    sponsor=r.get("sponsor_dictText", ""),
                    category=r.get("itemCategory_dictText", ""),
                    module=r.get("module", ""),
                    fav_count=_to_int(r.get("favCount")),
                    people_num=_to_int(r.get("peopleNum") or r.get("sumPersons")),
                    service_hour=r.get("serviceHour", "") or "",
                    description=r.get("baseContent", "") or "",
                    place_info=(r.get("placeInfo") or ""),
                    xq=str(r.get("xq") or ""),
                    contact=_contact_text(r.get("linkMan"), r.get("tel")),
                    form=(r.get("form_dictText") or ""),
                    raw=r,
                ))
            if len(activities) == expected_total:
                return activities
        raise RuntimeError("青春科大活动超过查询上限，未返回完整列表")

    # ── 个人数据接口（2026-08-22 用真实账号实打通；token 需有效） ──────────

    def fetch_my_profile(self) -> dict:
        """个人档案：五维成绩（德智体美劳）、工时、社团/组织树、班级等。"""
        data = self._get("/paramdesign/scMyInfo/info")
        profile = data.get("result")
        if not isinstance(profile, dict):
            raise RuntimeError("青春科大个人档案格式不完整")
        return profile

    def fetch_my_labels(self) -> list[dict]:
        """个人兴趣标签（用户在平台自选，推荐画像的官方偏好信号）。

        返回 [{"id", "name", "chosen_at"}]；标签名由平台标签字典解码。
        """
        chosen = self._get("/paramdesign/scMyLabel/allLabel").get("result")
        catalog = self._get("/paramdesign/scLabel/queryListLabel").get("result")
        if (not isinstance(chosen, list) or not isinstance(catalog, list)
                or len(chosen) > 1000 or len(catalog) > 10000
                or any(not isinstance(row, dict) or not isinstance(row.get("labelId"), (str, int))
                       or isinstance(row.get("labelId"), bool) or not str(row["labelId"]).strip()
                       for row in chosen)
                or any(not isinstance(row, dict) or not isinstance(row.get("id"), (str, int))
                       or isinstance(row.get("id"), bool) for row in catalog)):
            raise RuntimeError("青春科大兴趣标签格式不完整")
        id2name = {c.get("id"): (c.get("labelName") or c.get("name") or "")
                   for c in catalog if isinstance(c, dict)}
        return [{
            "id": m.get("labelId", ""),
            "name": id2name.get(m.get("labelId"), ""),
            "chosen_at": m.get("createTime", ""),
        } for m in chosen if isinstance(m, dict)]

    def fetch_my_favorites(self, page_size: int = 50) -> list[dict]:
        """已收藏活动（id/名称等最小字段；完整信息可按 id 对齐公开列表）。"""
        data = self._get("/item/scItemFavorite/myList", {"pageNo": 1, "pageSize": page_size})
        records = (data.get("result") or {}).get("records") or []
        return [{
            "item_id": r.get("itemId", ""),
            "name": r.get("itemName", ""),
            "fav_at": r.get("createTime", ""),
        } for r in records if isinstance(r, dict)]

    def fetch_my_followed_depts(self, page_size: int = 50) -> list[dict]:
        """已关注组织/社团（偏好信号）。"""
        data = self._get("/item/scDeptFavorite/myList", {"pageNo": 1, "pageSize": page_size})
        records = (data.get("result") or {}).get("records") or []
        return [{
            "dept_id": r.get("deptId", r.get("businessDeptId", "")),
            "name": r.get("deptName", r.get("businessDeptName", "")),
            "fav_at": r.get("createTime", ""),
        } for r in records if isinstance(r, dict)]

    def fetch_tobe_involved(self, page_size: int = 50) -> list[dict]:
        """完整待参与列表（type=0）；不是个人全部报名/参与历史。"""
        if type(page_size) is not int or not 1 <= page_size <= 100:
            raise RuntimeError("青春科大查询分页参数无效")
        rows, seen = [], set()
        expected_total = None
        deadline = time.monotonic() + 30
        for page_no in range(1, self.MAX_PAGES + 1):
            if time.monotonic() >= deadline:
                raise RuntimeError("青春科大查询超时")
            self._request_deadline = deadline
            data = self._get("/personal/scExperience/tobeInvolvedList",
                             {"type": 0, "pageNo": page_no, "pageSize": page_size})
            if time.monotonic() >= deadline:
                raise RuntimeError("青春科大查询超时")
            result = data.get("result") if isinstance(data, dict) else None
            records = result.get("records") if isinstance(result, dict) else None
            total = result.get("total") if isinstance(result, dict) else None
            if (not isinstance(records, list) or type(total) is not int or total < 0
                    or total > page_size * self.MAX_PAGES
                    or len(records) != min(page_size, max(0, total - len(rows)))
                    or any(not isinstance(row, dict) or not isinstance(row.get("id"), (str, int))
                           or isinstance(row.get("id"), bool) or not str(row["id"]).strip()
                           for row in records)):
                raise RuntimeError("青春科大待参与分页不完整")
            if expected_total is None:
                expected_total = total
            elif expected_total != total:
                raise RuntimeError("青春科大待参与总数发生变化，请重试")
            for row in records:
                key = str(row["id"])
                if key in seen:
                    raise RuntimeError("青春科大待参与分页重复，请重试")
                seen.add(key)
                rows.append({k: row.get(k) for k in ("id", "itemId", "itemName", "name", "st", "et", "state")})
            if len(rows) == expected_total:
                return rows
        raise RuntimeError("青春科大待参与超过查询上限，未返回完整列表")

    # ── 2026-09-02 实测新增：活动详情（列表缺地点/联系方式时兜底）───────────

    def fetch_item_detail(self, item_id: str) -> Optional[dict]:
        """活动详情（GET /mobile/item/queryItemById?id={item_id}）。

        实测 2026-09-02：返回 142 字段 result，含 placeInfo/xq/linkMan/tel/formName/
        conceive（完整方案文本）等；列表接口的 placeInfo/itemPlaceDTO 常为空，
        需场地申请（needPlaceApply=1）的活动才填 placeInfo。
        """
        if not item_id:
            return None
        data = self._get("/mobile/item/queryItemById", {"id": item_id})
        result = data.get("result")
        return result if isinstance(result, dict) else None


class YoungService:
    """入口：按配置选择数据源 Provider（测试期 token 方式，预留官方 API 切换）"""

    def __init__(self, provider: Optional[BaseYoungProvider] = None):
        self.provider = provider

    @classmethod
    def from_token(cls, token: str) -> "YoungService":
        return cls(provider=EncryptedHttpProvider(token))

    def fetch_enrolment_activities(self, page_size: int = 50) -> list[YoungActivity]:
        if self.provider is None:
            raise RuntimeError("Young 数据源未配置（YOUNG_TOKEN 缺失）")
        return self.provider.fetch_enrolment_activities(page_size)

    # 个人数据/已结束列表：委托给 Provider（协议实现见 EncryptedHttpProvider）
    def fetch_end_activities(self, page_size: int = 50) -> list[YoungActivity]:
        if self.provider is None:
            raise RuntimeError("Young 数据源未配置（YOUNG_TOKEN 缺失）")
        return self.provider.fetch_end_activities(page_size)

    def fetch_my_profile(self) -> dict:
        if self.provider is None:
            raise RuntimeError("Young 数据源未配置（YOUNG_TOKEN 缺失）")
        return self.provider.fetch_my_profile()

    def fetch_my_labels(self) -> list[dict]:
        if self.provider is None:
            raise RuntimeError("Young 数据源未配置（YOUNG_TOKEN 缺失）")
        return self.provider.fetch_my_labels()

    def fetch_my_favorites(self, page_size: int = 50) -> list[dict]:
        if self.provider is None:
            raise RuntimeError("Young 数据源未配置（YOUNG_TOKEN 缺失）")
        return self.provider.fetch_my_favorites(page_size)

    def fetch_my_followed_depts(self, page_size: int = 50) -> list[dict]:
        if self.provider is None:
            raise RuntimeError("Young 数据源未配置（YOUNG_TOKEN 缺失）")
        return self.provider.fetch_my_followed_depts(page_size)

    def fetch_tobe_involved(self, page_size: int = 50) -> list[dict]:
        if self.provider is None:
            raise RuntimeError("Young 数据源未配置（YOUNG_TOKEN 缺失）")
        return self.provider.fetch_tobe_involved(page_size)

    def fetch_item_detail(self, item_id: str) -> Optional[dict]:
        if self.provider is None:
            raise RuntimeError("Young 数据源未配置（YOUNG_TOKEN 缺失）")
        return self.provider.fetch_item_detail(item_id)
