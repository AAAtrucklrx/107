# 课程发现与个人规划分流 Implementation Plan

> **For agentic workers:** 实施时使用 superpowers:subagent-driven-development 或 superpowers:executing-plans，逐项验证。用户已于2026-11-01明确批准实施，并要求模糊“推荐几门课”先反问；执行与部署按本轮记录验收。

**Goal:** 让轻松、艺术、文化和通识推荐从全校公开课程资料发现候选，个人培养方案仅在用户要规划学业或明确限制时约束范围。

**Architecture:** 保留 FastAPI、LangGraph 和现有评课数据库。将推荐需求解析集中为一个有状态的领域模块，`recommend_courses` 保留外部工具入口，按课程发现/学业规划选择候选策略，共用证据、评分和结果卡。采用现有结构化评课维度作为第一批依据；考勤/考核/先修文本证据在第二批补齐。

**Tech Stack:** Python / SQLite / LangGraph / pytest；React / TypeScript / Vitest；沿用当前版本，不新增服务或向量数据库。

**Spec:** [已核查的问题、证据与建议行为](../../recommendation-audit-2026-11-01/README.md)，实施前同时读取三个分项审计。

## Global Constraints

- 已获实施指令；只修改推荐链路及其展示，保留现有未提交改动。
- 用户明确课程范围是硬条件；兴趣、工作量、教师、目标学期默认软排序，只在被“只要/必须”等明确修饰时升级为硬条件。
- 不引入排课偏好过滤；推荐与个人课表冲突检查保持独立。
- 登录身份只来自已验证会话，不猜专业、不读取其他用户学业数据。
- 不把艺术/文化等课程领域等同低负担；历史评课不能证明本学期可选或毕业学分可认定。
- 保留指定课程的全部班级对比入口；发现推荐中的课名去重不能导致该入口丢班级。
- 保留本轮之前的移动端轻量折叠卡和奶蛙交互。
- 不操作旧服务器 `114.214.241.119`；不自行提交 Git，不提交数据、密钥或会话；上线按项目备份与回滚流程。

## Review Focus

1. 同一句含“只要老师”和普通兴趣时，不把整句偏好全部硬化；Task 1 测试覆盖。
2. 用户先限制方案后改为全校，旧条件应明确清除；Task 1 测试覆盖。
3. 有学分要求但该要求只列“艺术实践”占位时，不能声称所有艺术课程都计入；Task 2/5 覆盖。
4. 一个老师页样本很多、另一页仅一条满分时，不应因原始满分把可靠候选提前丢掉；Task 3/4 覆盖。
5. 同一课程新旧学期对点名评价冲突，必须保留分歧而非承诺不点名；Task 4 覆盖。

---

### Task 1：统一推荐任务与条件解析

**Files:** 新建 `agents/qa/recommendation.py`、`tests/web/test_recommendation_request.py`；修改 `agents/qa/nodes.py`、`agents/qa/state.py`、`agents/qa/rewrite.py`、`agents/qa/intents.py`、`agents/qa/routing.py`。

**Interfaces:**
- `RecommendationRequest`：`mode: discovery|program_plan|unspecified`、`program_only: bool|None`、`categories/excluded_categories: list[str]`、`domains/excluded_domains: list[str]`、`required_status: required|elective|any|None`、`course_names: list[str]`、`preferences: dict`、`hard_fields: list[str]`、`explicit_fields: list[str]`。偏好键为 `workload/grading/difficulty/attendance/assessment/prerequisites/teachers/target_term`；考勤与考核在 Task 4 才产生可验证结论。
- `parse_recommendation_request(query: str) -> RecommendationRequest`。
- `merge_recommendation_request(previous: RecommendationRequest|None, current: RecommendationRequest) -> RecommendationRequest`：未提及保留，显式 any/空列表清除，否定进入排除字段。
- `needs_recommendation_clarification(request: RecommendationRequest) -> bool`：仅任务和偏好均缺失时询问一次。明确轻松/艺术/通识不重复询问专业。

- [x] 写参数化行为测试：艺术课推荐/推荐艺术课领域一致；水课有哪些走推荐；不要必修不会 required；不要水课不会 low；方案外推荐进入 discovery；只要王老师只硬化 teachers；all 能撤销 program_only/required；文化艺术追问保留低负担。
- [x] 运行 `.venv-local/bin/python -m pytest tests/web/test_recommendation_request.py -q`，确认新增测试在旧实现下失败。
- [x] 实现单一解析/合并模块，路由先判断“用户要推荐还是查询方案”，范围中的方案词不能截走推荐；替换重复的子串条件。意图例句补同义问法，显式否定/范围必须经校验，不让 LLM 未校验值覆盖原句。
- [x] 将推荐需求存入当前会话/QA 上下文，不存为跨用户全局偏好；重写后的问句仍保留原问句的显式撤销操作。
- [x] 运行新测试及 `tests/web/test_program_course_review_routing.py`、`tests/web/test_recommend_keyword.py`；方案查询和课名直查仍通过。

### Task 2：候选池与培养方案分离

**Files:** 修改 `tools/advisor_tools.py`、`agents/qa/nodes.py`；新建 `tools/recommendation_catalog.py`、`tests/web/test_recommendation_discovery.py`。

**Interfaces:**
- `recommend_courses` 增加可选 `request: dict|None`，兼容原 profile 参数，由适配层统一成 Task 1 的需求对象。旧 required/elective 显式工具参数保持原语义；自然语言新增通识选修不再压成旧 elective。
- `load_discovery_candidates(conn, request) -> list[dict]`：返回当前明确范围内全部有评课页面，含课程/教师页标识、类别来源、维度及样本量；不按总评分提前 LIMIT。
- `classify_course(row: dict) -> dict`：区分 core_general/general、foundation、professional、arts、culture、humanities、social_science、extension、unknown。类别可多值，保存原标签与判定来源；领域弱匹配不能冒充官方通识属性。

- [x] 用含方案占位“艺术实践”、方案外艺术课、通修数学课和研究生课的临时数据库写失败测试；相同公开发现条件有无合成专业输入应有相同候选池（已修排除另测）。
- [x] discovery 从全校公开池取候选，personal_tree 不作为全局门槛；不设必修配额，不把缺个人方案标成推荐失败；有身份时可排已修、补方案关系标签。
- [x] program_plan 保留已确认的必修缺口和方案内选修逻辑；明确 program_only 才应用方案交集。通识使用原始课程标签，通修基础课不自动算通识。研究生专属与未知资格分别标注，不伪称本人可选。
- [x] `_enrich_recommend_args` 在 discovery 不强制同步拉 GPA/个人方案；已有已修缓存可用，缺失不阻止公开推荐。
- [x] 运行 `.venv-local/bin/python -m pytest tests/web/test_recommendation_discovery.py tests/web/test_recommend_keyword.py -q`；新增范围测试通过，具体课名/方案硬范围行为不回归。

### Task 3：按需求排序后再聚合同课

**Files:** 修改 `tools/advisor_tools.py`、`tools/recommendation_catalog.py`；新建 `tests/web/test_recommendation_ranking.py`。

**Interfaces:**
- `rank_discovery_candidates(rows: list[dict], request, profile: dict) -> list[dict]`：先按每个课程教师页计算，再按归一课名折叠首选和可展开替代页。
- 推荐条目增加 `selected_page_id`、`alternative_pages`、`evidence_summary`；不更改精确课程直查返回所有班级的契约。

- [x] 写失败测试：可靠的 9.7 分低作业课不因 400 个满分页消失；同名较低总评分但符合低负担的教师页可胜出；增加已修专业兴趣不能压过明确低负担；兴趣只在用户未明确要求时作弱缺省。
- [x] 去掉宽池400/聚焦池250的原始均分预截断；规模以当前5,509有评分页做本地性能基准。按显式字段构建分数；在第一批沿用现有低负担分的四维基础权重，但兴趣权重只属于本轮明确兴趣。所用排序字段和权重记录在结果中便于验收。
- [x] 先完成页面评分与可靠度，再同名聚合；结果默认5门、同课主卡1张，更多教师放详情。不硬塞必修或为了凑数忽略硬排除。
- [x] 运行新排序测试和 `tests/web/test_exact_course_listing.py`；用只读实库重跑审计对照，确认赏析类课程可被召回并参与排序，不要求固定名次。

### Task 4：独立的轻松程度证据

**Files:** 新建 `tools/recommendation_evidence.py`、`tests/web/test_recommendation_evidence.py`；修改 `tools/advisor_tools.py`、`scripts/build_course_db.py`、`scripts/refresh_course_db.py`（需要持久化聚合时迁移须可回滚）。

**Interfaces:**
- `build_course_evidence(conn, course_id: int) -> dict`：`workload/difficulty/grading` 含均值、维度样本数；`attendance/assessment/prerequisites` 含 known/unknown/conflicting、证据页、教师、学期、简短原文。无相应证据不能推断属性。
- 第一批已有结构化维度即时使用；第二批按课程教师页预处理文本，不在每轮问答扫描44,418条全文或逐门请求模型。

- [x] 写测试：低作业≠不点名≠高给分；不知道考勤仍为 unknown；“以前不点名现在每次点名”不能抽成不点名；不同教师证据不合并；单条满分维度不能获得与几十条同等置信度。
- [x] 加入维度样本数与样本收缩，原始均值仍展示；明确本次要求时才调整对应维度权重。先修和考核信息以结构化官方字段/可定位评论为依据，名称不能独立证明低门槛。
- [x] 对硬要求且证据未知的条目不承诺满足，返回精确缺证据原因；对软偏好可保留候选并标出不确定性，避免空答。
- [x] 运行 `.venv-local/bin/python -m pytest tests/web/test_recommendation_evidence.py tests/web/test_recommendation_ranking.py -q`；人工抽查公开课程证据与页/教师/学期对应，仅留必要公开引用，不保存评论作者作画像。

### Task 5：摘要、轻量卡片与契约同步

**Files:** 修改 `agents/qa/nodes.py` 中推荐摘要、compose 提示和数据卡；修改 `frontend/src/components/StructuredResult.tsx`、`frontend/src/components/StructuredResult.test.tsx`、`frontend/src/types.ts` 及对应样式；更新 `docs/tool-specs.md`、`docs/总纲与工具接口方案.md`、README 和相关旧测试。

**Interfaces:** 推荐结果明确 `mode`、`program_relation`、`evidence_summary`、`availability_status`；缺少本学期开课依据时为 unknown/historical，不能用方案学期或历史开课学期冒充当前开课。

- [x] 写摘要/卡片测试：发现模式不强制必修置前、不提示“无方案降级”；艺术实践占位不等同该课被认定；方案规划仍正确展示个人/通用来源；完整对比仅在详情展开。
- [x] 主卡保留课程名、简短匹配理由、作业/考核证据和样本，默认3–5门；方案关系作为次要标签，仅规划模式突出方案学期。前端不展示内部调试权重。
- [x] 更新旧“无兴趣不出方案外课”的测试，将其限定为 program_plan，新增 discovery 反例；不删除仍适用的范围硬约束与隐私测试。
- [x] 运行前端测试、构建与390px明暗主题检查；不另起全新UI，也不重改奶蛙交互。

### Task 6：综合验收与分批上线

**Files:** 新建 `tests/web/test_recommendation_acceptance.py`；复用部署备份、服务健康与移动端构建脚本，文档记录新版本。

- [x] 将审计复现问句转成验收集：水课/轻松/给分/艺术/音乐/文化/通识选修/方案外/不要专业/只看方案/具体老师/无偏好/多轮撤销。匿名与合成已登录身份均覆盖，测试阶段不使用真实成绩。
- [x] 跑后端 `tests/web`、前端测试与构建；对线上所用embedding和真实LLM进行公开问题抽样，分别记录意图、最终工具、候选阶段数、结果/解释一致性，不能只看分类准确率。
- [x] 验收指标：上述确定性反例全部通过；公开发现候选不因专业身份缩窄；可靠低负担课程不被满分预截断排除；否定/硬范围零反转；具体课程班级列表无丢失；不把历史评课当作本学期选课资格。
- [x] 性能记录冷/热公开推荐耗时与候选数；不要为追求速度重新加原始总分截断。诊断记录仅保留模式、各阶段数量、过滤理由计数和版本，避免记录个人成绩或会话。
- [x] 收到实施和部署授权后，对新服务器做加密备份、只发布相关文件、清理受影响推荐缓存并健康检查；先验后端公开问题，再验证客户端；有错误回滚本次发布包。用户已授权范围内无需反复确认，未获部署授权则交付可审核变更。

## 自审结果

问题清单的范围门控、自然语言否定、通识类别、预截断、教师页选择、低负担证据、自动画像、多轮撤销和轻量展示均有对应任务与验证。第一批可先用已有结构化维度修复主要召回问题，第二批再补文本证据；不会用不存在的考勤/开课数据作为上线前提或编造依据。已完成分工实施与独立复审；最终自动测试、线上问答及安装包记录见 `docs/recommendation-release-2026-11-01/README.md`。

## 实施裁定

- 新模块放在 `agents/qa/recommendation.py`，现有 `domain.py` 是文件；未改动不需要变化的 rewrite/routing/graph/frontend types。
- 文本证据以进程内快照缓存实现，不新增持久表，因此不用数据库迁移或修改采集脚本。
- discovery 不主动读取个人学业数据；未知已修保持未知。兼容调用者明确传入的个人方案可作为关系标签或硬范围，不阻断公开发现。
- 线上实测发现通用 compose 注入无关毕业政策，追加专用发现提示与 runner 来源过滤；保留规划/精确查询/混合任务的原上下文。
