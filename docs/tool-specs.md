> 2026-12-18 下列问答工具优化已发布至生产环境。见[发布范围与公网实测](qa-release-2026-12-18/README.md)。

> **2026-12-18 工具输入与查询范围**　模型按问题选择工具，查证可保留校内资料、公告、师资和公网检索。展开菜单不消耗业务轮次，账号和公开搜索的边界不变。三行及以上、字段一致的成绩或开课结果可以共用中文表头，保留原顺序、数值和缺失状态，原始工具结果与卡片仍按行读取。部分开课结果区分本次展示量、精确总数和已确认下限。个人考试与全校考试目录匹配使用不同的中文来源说明。详见[复测记录](agent-evaluation.md)。

> **2026-12-18 工具返回与多步任务**　`query_course_selection` 默认查本学期，指定学期接受教务学期名、编号或 `2025-2026-2`。查询成功返回实际学期及编号，指定学期未匹配时提供候选学期供确认，查询失败时不会用本学期缓存替代。`agents/qa/results.py` 保留工具声明的状态，补齐旧接口的空结果、部分结果或不可用状态。日程写入成功与课程冲突核验分别报告。送入模型的副本去除重复课表日历、重复推荐条目和未知已修记录的占位数值。卡片仍使用原始行。超长资料按容量分配摘录，保留来源和限制。详见[本轮评测](agent-evaluation.md)。

> **2026-12-18 本地工具说明**　模型看到的参数由 `agents/qa/unified.py` 从现有工具签名生成。推荐偏好使用扁平字段，兴趣、关键词和教师名用字符串列表，兼容旧调用。省略未指定的可选参数。课表隐藏已废弃的 `week`，日程写入隐藏系统从用户原话提取的标题和起止时间，独立冲突查询仍需起止时间。已修课程、相应学分和学号由服务端管理。全校开课查询只对登录用户开放，按当前账号调用，移除结果中的学号后再交给模型。开课结果区分总量、下限与截断。见[模型输入与回归测试](agent-evaluation.md)。

> **2026-12-17 本地问答工具契约**　`agents/qa/policy.py` 按任务确定首轮工具和轮次，`expand_tools` 可展开一次已授权工具，不计入业务轮次。未识别任务沿用完整授权菜单。常规最多两轮，复杂任务最多五轮，每轮最多三个独立工具。模型可提前回答。日程写入单独执行，日期、时间和标题由用户原话及相邻补充确定。有条件的写入先核实再请用户明确确认。成绩和日课表只在来源完整且问题范围一致时直接出表，考试直出限 `jw_personal`。培养方案的毕业要求、必修小计、列出课程合计分别标注。记忆使用独立的账号存储，聊天管理命令直接执行，清除入口为 `DELETE /api/v1/data/memory`。详见[验收与边界](superpowers/plans/2026-12-17-campus-agent.md)和[持续评测](agent-evaluation.md)。以下各日期描述相应历史版本。

> **2026-11-17 学校恢复更新（用户选择1、2、3、5）**：统一控制器先复用学校会话，无保存密码也可尝试；受信CAS页在加载进度/可见回调提前安装监听，输入框可用即填、按钮可用再提交一次。已授权人工入口共享提交预算；验证码、错误、取消及切号阻止重复或过期任务。删除密码会取消旧任务，之后仍可复用Cookie；确认连接仍须后端核验同一学校身份。沿用本机加密授权，不传密码。隔离手机WebView 35项通过，真实学校失效重登未验收；跨重启失败标记未实施。此前503/启动代次修复保留。[对比及验证记录](school-comparison-2026-11-17/README.md)。无部署、正式APK覆盖安装或Git提交。

> **2026-11-17 统一问答更新**：原问题和有界历史直接交给同一主模型选择回答、澄清或当前身份允许的工具；最多两轮工具、每轮最多三个独立调用。知识库与 Node 公开检索按需调用，取消生产路径的独立意图分类、独立改写、关键词直达和外层答案质量判定。保留身份、推荐边界、结构卡、SSE、历史、缓存及既有超时；取消后停止后续工具并在日程写入/导入提交前复查。公开检索返回来源与摘要；摘要缺失时最多安全抓取三个页面，未取到正文则明确仅有链接，不能冒称事实核验；只展示回答实际引用的检索来源。旧缓存通过策略版本 3 失效，日志保留期限不变。实现、验证与部署证据见 [本轮发布记录](qa-release-2026-11-17/README.md)。本段优先于下文旧链路说明。

> **2026-11-29 移动端学校连接更新（1.3.16）**：认证和连接检查沿用现有移动 API。冷启动、回前台、网络恢复或切换、定时检查和业务接口报告学校会话过期会触发检查。后端明确返回学校不可用时，手机可尝试复用本机学校会话。只有在真实 CAS 顶层登录页发现表单且用户已授权当前账号时，才单次本机填充与提交。暂时失败使用最高五分钟的退避；验证码、账号密码错误或身份不符交给人工处理。详见 [本机学校连接发布与实测](school-recovery-release-2026-11-29/README.md)。

> **2026-10-28 更新：联网已切换为 DeepSeek 原生搜索 + Node HTTP 抓取。** 新服务器采用回环侧车，关闭公众号/shadow，不自动退回百度/Crawl4AI。个人查询与凭证禁止外发。当前部署、验收和限制见 [Node 联网层交付记录](node-web-sidecar-release-2026-10-28.md)。

> 2026-10-29 实施更新：第二课堂问答细分为活动发现、本人五育、本人待参与、规则和入口；新增`get_my_young_overview()`与`get_my_young_pending()`，无学号参数，只用当前验证身份。工具结果携带`outcome/source/fetched_at/complete/retryable/scope`，成功空结果与失败不再转公开联网。活动推荐不再使用共享个人快照或自动记录asked/shown。个人资源改为账号/连接代次隔离的加密24小时短缓存；App v2设备续期与缓存先显示详见[正式启用记录](production-readiness-release-2026-10-29.md)。本段优先于下文历史方案。

# 🐌 小蜗 — Tool 详细规格说明

> 本文档逐一定义每个 Tool 的当前实现、升级方案和 Plan-and-Execute 兼容性。
> 最后更新：2026-08-25（同步推荐语义、个人培养方案来源、工具数量与当前验证口径）

---

## 模块一：智能问答（faq_tools.py）— 2 个 Tool

### 1. search_faq

| 项目 | 内容 |
|------|------|
| **所属模块** | `tools/faq_tools.py` |
| **当前状态** | ✅ 生产可用 |
| **升级计划** | 不变 |

**功能**：问答中的 `search_faq` 融合既有 FAQ、校园权威知识库和已批准公开资料，按来源链接或标题去重，优先采用高权威来源及新版政策。校园向量索引不可用或嵌入维度不匹配时，校园检索降级到 SQLite 政策和通知全文索引。

校内政策、办事流程、生活服务、菜单入口与联系方式优先调用此工具核实。本地或自动模式下，识别到本校或具体校区的食堂名录、位置或营业时间查询，且工具可用时，首轮指定 `search_faq`。“西区呢”这类纯地点追问从最近 20 条消息中的用户提问回溯，在同一食堂话题下沿用该规则。切换话题后按新问题处理。显式联网模式首轮指定可用的 `search_web`，下一轮由模型按需补查。历史回答的引用编号仅在原轮有效。

**参数**：
```python
query: str  # 用户自然语言问题，如 "学生证怎么补办"
```

**返回值**：
```python
{
    "found": True,               # 是否找到相关结果
    "results": [
        {
            "content": "...",    # FAQ文档内容
            "score": 0.85,       # 相似度分数
            "source": "...",     # 来源文件名
            "category": "教务",  # 分类
            "is_official": True  # 是否官方来源
        },
        ...  # 各来源的去重候选
    ],
    "top_score": 0.85            # 最高分（供Agent判断结果可信度）
}
```

**数据流**：
```
用户问题 → 既有 FAQ、校园权威知识库、已批准公开资料
         → 按正文匹配、来源和时效排序，正文去重 → 返回候选及最高分
```

**已知问题**：
- Embedding：百炼 `text-embedding-v4`（1024 维），统一适配层每批最多 10 条；意图初始化 116 条分 12 批，完整成功才发布向量。服务器固定 `XIAOWO_EMBEDDING_MODE=api`，API 失败时该次意图分类明确退回关键词；不再加载本地模型。进程诊断见 `health/ready.intent_embedding`。
- 相似度阈值按模式校准（`THRESHOLD_MAP`：api=0.42 / local=0.35 / fallback=0.25），`FAQ_SIMILARITY_THRESHOLD=0.6` 仅作未知模式兜底
- 旧 FAQ 的相似度达到 0.28 但低于当前模式阈值时，只有 BM25 排名靠前且文档覆盖核心查询词的候选可回补。校园 API 向量近阈值候选需要词法支持，向量无候选时查 SQLite。每份文档最多保留三段不同证据，同主题的新版优先展示。

**Plan-and-Execute 兼容性**：
- Executor 可直接调用，无需占位符依赖
- Planner 通常在 Step 1 调用此 Tool 获取基础信息

---

### 2. get_faq_categories

| 项目 | 内容 |
|------|------|
| **所属模块** | `tools/faq_tools.py` |
| **当前状态** | ✅ 生产可用 |
| **升级计划** | 不变 |

**功能**：返回知识库中所有 FAQ 的分类列表。

**参数**：无

**返回值**：
```python
["办事", "教务", "生活", "科研与升学"]  # 对应 knowledge/data/ 下的子目录
```

**Plan-and-Execute 兼容性**：
- 辅助性 Tool，Planner 极少单独调用
- 可作为"引导用户提问"的辅助步骤

### search_campus_notices

公开只读工具。接受 `query`、`category`、`days=30` 和 `limit=8`。优先返回覆盖全部关键词的通知，其次按关键词覆盖、标题命中和发布日期排序。分类支持简称，筛选无匹配时可放宽分类，30 天无匹配时可查至 90 天。每条结果包含关键词附近的正文节选、发布时间和可点击的官方来源。

### query_faculty_and_org

公开只读工具。接受 `query`、`org_unit` 和 `limit=8`。支持带称谓的姓名、院系和实验室简称及招生代码。研究词按 OR 查询，按命中词数、精确度排序。未限定院系的研究主题同时匹配科研平台的规范名和别名。院系筛选可用能唯一定位的名称子串。指定院系且无师资匹配时返回该院系部分活跃学者，并标记 `match_mode=org_fallback`。按“国家实验室”“全国重点实验室”“科研平台”等类别列清单时，默认上限放宽至 50，显式小上限照常生效。返回 `org_units`、`scholars`、`labs` 及逐条官方来源。师资记录保留课程库教师名关联，社区评课观点由 `analyze_teacher` 提供。

通知与师资工具各投影至多五张来源卡，先保留正文提及的条目，再以工具顺序补齐。师资和科研平台同时出现在正文时，为提及的科研平台保留至少一张来源卡。本科科研入门、毕业离校和医保报销等公开流程先查 `search_faq`。旧政策需注明已知的适用年度或版本，医保数字需有当前适用范围的证据。

通知预览卡包含标题、发布部门、发布日期和摘要。师资预览卡包含姓名或名称、院系或上级单位、职称或类型、研究方向。两种卡片的 `row_questions` 与 `rows` 逐行对应。符合共享条件的匿名问答可随答案缓存公开卡片，命中时恢复来源和追问。缓存按 `kb_release_id` 匹配，生成期间切换发布代次时跳过该次写入。

---

## 模块二：课业助手（course_tools.py）— 5 个 Tool + 2 新增

### 3. query_schedule

| 项目 | 内容 |
|------|------|
| **所属模块** | `tools/course_tools.py` |
| **当前状态** | ✅ CAS 实时课表 + SQLite 明示缓存降级；Demo 为合成数据 |
| **升级计划** | 真实 CAS 部署取决于可信 HTTPS 域名与白名单；不在前端猜测缺失排课 |

**功能**：查询当前认证学生的全学期课表。优先从 jw 内部 API 获取真实数据，将每门课的多段排课结构化并同步 SQLite；接口不可用时仅返回带来源提示的当前用户缓存。

**参数**：
```python
student_id: str = None  # 学号（登录用户；未登录时查询锁定）
week: int = None        # 兼容参数；工具层不据此裁剪，Web 端按结构化 week_numbers 切周
day: str = None         # 星期几，如 "周一"（可选）
```

**返回值**：
```python
{
    "student_id": "PB20240001",
    "courses": [
        {
            "course_code": "MATH1002",
            "course_name": "数学分析B2",
            "teacher": "李教授",
            "credits": 5,
            "time": "周一 1~16周 第3-4节;周三 1~16周 第1-2节",
            "location": "三教3A101",
            "semester": "2026-2027-1",
            "meetings": [
                {
                    "weekday": 1,
                    "week_numbers": [1, 2, 3, 4],
                    "periods": [3, 4],
                    "period_label": "第3-4节",
                    "start_time": "09:45",
                    "end_time": "11:20",
                    "location": "三教3A101"
                }
            ]
        },
        ...
    ],
    "count": 5,
    "source": "real"  # 或 fallback / locked
}
```

**Web 投影**：`GET /api/v1/academic/schedule` 只接受当前服务端 principal，不接受客户端学号。它补充 `semester_code / semester_start / total_weeks / current_week`，并把无法确认星期、周次或起止时间的记录放入 `unparsed_courses`。Web 周视图只绘制完整 meeting；不完整记录如实显示为“待确认”。

**时间映射**：官方 1–13 小节由 `utils/course_periods.py` 统一映射，首末小节决定实际起止时间；3–5、8–10 和 11–13 不得截断为固定两小节。多段、单双周、不连续周与显式时钟由 `utils/schedule_parse.py` 解析。

**Plan-and-Execute 兼容性**：
- 常作为 Planner 的 Step 1（"先查课表再做安排"）
- `count` 字段供后续 Step 判断"本学期有几门课"

---

### 4. find_empty_room

公开教室查询，无小蛙账号登录门槛。通过官方独立教室目录与当天六类占用记录计算，不依赖学生个人课表，不生成模拟教室。

- `building` 接受教学楼、具体教室号或校区。`room` 可选，用来指定同楼或同校区的具体教室。`time_desc` 默认“今天”，支持“现在”“现在到晚上10点”“接下来2小时”“下午到晚上”，以及中文时刻、官方节次、月日和本/上/下周。
- `mode=range` 的 `empty_rooms` 列出整段无占用的房间。少于 3 间时，`partial_rooms` 另列最多 8 间有至少 60 分钟连续空档的房间，按最长连续空档降序排列。明确“全天都空”仍按 00:00–24:00 判断。
- `mode=day_overview` 在输入裸日期或普通“全天/一整天”时，列出 07:50–21:55 内每间教室的空档，依次按整段无占用、最长连续空档排序。
- `mode=room_schedule` 提供 `target_room`、六类占用明细 `occupancies` 和教室自身的 `room_free_intervals`、`room_free_slots`。教室在窗口内有占用时，`empty_rooms` 附同楼整段无占用的备选。
- `mode=campus_overview` 对当天课表和目录各读取一次，`building_summaries` 提供每栋楼的确认数量，并在 `empty_rooms` 中每楼最多展示 5 间代表教室。
- `count` 是满足查询口径的完整数量，`displayed_count` 是返回行数。单教室模式下这两个字段统计同楼备选。`fully_free_count` 统计整段无占用的教室，`total_rooms` 来自独立目录，`occupied_rooms` 统计窗口内已确认有占用的房间。`partial_rooms` 的记录独立于这些整段无占用计数。
- 每行保留官方 `room`、`free_slots`、结构化 `free_intervals`、`fully_free`；座位/楼层只使用目录原值，不推测。
- 可定位的异常占用只使该房间进入 `unknown_rooms`，无法确定房号则该楼无法判断。目录外房间、目录版本和警告均显式返回；仅官方页面明确忽略的三间教室行政说明不计占用。
- 结果提供 `outcome=ok/empty/partial/unavailable/unsupported`，无结果或上游故障不会改走普通联网检索。纯空教室回答直接由计算结果生成，详情保留在可展开的数据卡。
- “现在”从当前时刻起最多查询两小时，默认窗口与日间教学时段 07:50–21:55 取交集。明确指定同日结束时刻时使用所给终点。排课无占用不等于教室已开放或允许自习。
- 当前学校访问政策：校内网络匿名可查；云服务器校外出口返回401，已登录用户可使用自己的正常SSO连接；匿名时给出官方公开入口与校外限制说明，绝不复用其他用户Cookie。

来源：`https://catalog.ustc.edu.cn/query/classroom`；目录 `config/catalog_classrooms.json` 标注官方脚本版本、SHA-256与获取日期。占用来自 `GET /api/teach/timetable-public-all/YYYY-MM-DD`。学校更新目录时需重新核对快照，不能用占用记录替代完整教室清单。

本次修复及验收见 [2026-11-01记录](classroom-fix-2026-11-01/README.md)。

---

### 5. query_grade

查询当前学校身份的正式成绩单。调用 `getSemesters`、`getGradeSheetTypes`，采用学校默认的首个成绩单类型，再调用 `getGradeList`；不读取旧 `student_grades` 表。

参数：`student_id` 绑定当前账号；可选 `course_name` 筛选明细；`semester` 接受教务学期名、ID 或 `2025-2026-1`，默认全部学期。

响应：`grade_contract_version: 2`、`transcript{id,name}`、`grades`、`overview`、`source` 与真实抓取时间。明细保留 `scoreCh → score_display`、可空 `grade_point`、`passed`、`can_see`、学期 ID、课程和教学班代码。`canSee=false` 的成绩和绩点不输出；等级制、小数、无绩点不转换为零分。

版本化加密缓存键包含账号、连接代次、成绩单类型和选中学期集。旧版仅明细缓存不能用于官方统计；失败回退保留原时间并标记 stale。

### 6. calc_gpa

读取教务已经计算的统计，不按明细自行重算。参数同成绩查询的 `student_id`、可选 `semester`；指定学期时向学校请求相同学期范围。

- `gpa`：教务 `overview.gpa`。
- `completed_credits`：`passedCredits`，已获学分。
- `failed_credits`：`notPassedCredits`，不及格学分。
- `total_credits`：学校页面的总学分口径，已获加不及格学分。
- `weighted_score` / `arithmetic_score`：学校的加权 / 算术平均分。
- `details`：同一范围的成绩明细；官方缺失的统计为 `null`。

页面、聊天结构化卡和推荐上下文共享这份正式成绩单。培养方案完成进度只匹配明确通过且可见的成绩；课程匹配进度不替代学校毕业审核。

---

### 7. query_exam

| 项目 | 内容 |
|------|------|
| **所属模块** | `tools/course_tools.py` |
| **当前状态** | ⚠️ 模拟数据（用 today+14天+i*2天 生成假日期） |
| **升级计划** | ★ B4 — 对接考试 API |

**功能**：查询考试安排。

**参数**：
```python
student_id: str = None      # 学号
course_name: str = None     # 课程名（可选过滤）
```

**返回值**：
```python
{
    "exams": [
        {
            "course": "数学分析B2",
            "date": "2026-08-14",
            "time": "14:00-16:00",
            "location": "三教3A101",
            "type": "期末考试"
        },
        ...
    ]
}
```

**★ B4 升级方案**：
```
真实数据源：CatalogAPI.get_exams(semester_id)
API: /api/teach/exam/list/{semesterId}
流程：
  1. 获取当前学期 semesterId（从 get_semester_list 匹配）
  2. 调用 API 获取全校考试安排
  3. 与学生选课列表交叉匹配（取交集）
  4. 返回该学生的考试信息
```

---

### 8. search_courses ★ 新增

| 项目 | 内容 |
|------|------|
| **所属模块** | `tools/course_tools.py` |
| **当前状态** | 不存在 |
| **升级计划** | ★ B阶段新增 |

**功能**：在真实课程库中按关键词搜索课程。

**参数**：
```python
keyword: str              # 搜索关键词，如 "机器学习"、"英语"
semester: str = None      # 学期（可选）
limit: int = 10           # 返回数量上限
```

**返回值**：
```python
{
    "keyword": "机器学习",
    "courses": [
        {
            "course_code": "CS2001",
            "course_name": "机器学习导论",
            "teacher": "王教授",
            "credits": 3,
            "time": "...",
            "location": "..."
        },
        ...
    ],
    "count": 3
}
```

**数据来源**：
```
CatalogAPI.search_courses(keyword) → POST /api/teach/course/search
fallback: SELECT * FROM courses WHERE name LIKE ? OR teacher LIKE ?
```

**新增理由**：
- 现有 `query_schedule` 只查已选课程
- Planner 需要"搜索课程"能力来支撑"帮我找一门关于XX的课"场景
- 对接真实 API 后数据量远大于种子数据

---

### 9. get_semester_list ★ 新增

| 项目 | 内容 |
|------|------|
| **所属模块** | `tools/course_tools.py` |
| **当前状态** | 不存在 |
| **升级计划** | ★ B阶段新增 |

**功能**：获取可用的学期列表。

**参数**：无（或 `limit: int = 10`）

**返回值**：
```python
{
    "semesters": [
        {"id": "2025-2026-2", "name": "2025-2026学年第二学期", "is_current": True},
        {"id": "2025-2026-1", "name": "2025-2026学年第一学期", "is_current": False},
        ...
    ],
    "current_semester": "2025-2026-2"
}
```

**数据来源**：`CatalogAPI.get_semesters()` → `/api/teach/semester/list`

**新增理由**：
- `query_schedule`、`query_exam` 等 Tool 需要 semester 参数
- 用户说"上学期GPA"时需要知道学期列表
- Planner 需要先获取学期列表才能确定 API 参数

---

## 模块三：选课顾问（advisor_tools.py）— 4 个 Tool

### 10. collect_preferences

| 项目 | 内容 |
|------|------|
| **所属模块** | `tools/advisor_tools.py` |
| **当前状态** | ✅ 可用（状态管理） |
| **升级计划** | 不变 |

**功能**：启动偏好收集对话，返回已收集/待收集的字段。

**参数**：无

**返回值**：
```python
{
    "status": "collecting" | "ready",
    "collected_fields": ["major", "grade"],
    "remaining_fields": ["interests", "preference_type", "target_gpa"],
    "current_profile": {"major": "计算机科学", "grade": "大二"}
}
```

**实现细节**：
- 偏好存储在进程内 `_profiles` 字典中，并按 `session_ctx.current_student()` 分桶；未登录会话使用 `_anon` 桶
- Agent 通过自然语言对话收集字段，调用 `update_profile()` 更新
- 5 个字段：`major`, `grade`, `interests`, `preference_type`, `target_gpa`

**已知问题**：
- 没有持久化，重启后丢失
- 匿名会话共用 `_anon` 桶；正式个人数据只在已认证学号上下文中使用

**Plan-and-Execute 兼容性**：
- Planner 通常在 Step 1 调用此 Tool 检查偏好是否已收集
- 如果 `status == "collecting"`，Planner 应生成"对话收集偏好"的步骤

---

### 11. recommend_courses

| 项目 | 内容 |
|------|------|
| **所属模块** | `tools/advisor_tools.py` |
| **当前状态** | 读取 `data/course_data.db` 中的课程、公开评课和培养方案。每个 icourse 课程页单独入库。 |
| **数据更新** | 生产定时器 `xiaowa-icourse-refresh.timer` 每月刷新。完整性检查、行数门禁及旧库备份全部成功后原子发布。 |

**功能（2026-11-01）**：先区分公开课程发现与个人方案规划。自然语言入口统一传 `request`；“推荐几门课”等缺少需求时先反问一次，已有轻松/给分/艺术/文化/通识等偏好直接推荐。“全校随便都行”也是有效选择，不反复收集画像。

- `request.mode=discovery`：从全校公开评课页筛选，不因登录身份、专业或 GPA 缩到个人方案；不额外读取个人成绩或方案。艺术文化等领域与课程名分开解析；否定类别、范围及“只要/必须”是硬约束。
- `request.mode=program_plan`：毕业要求、已修缺口、下一学期规划等使用个人方案，缺少时可用明确标注的通用方案。明确“只看方案内”且方案不可用返回范围不可用，不擅自放宽到全校。
- `source=exact_course`：明确课程仍保留原有完整班级直查，不变成宽泛发现。

`request` 是 JSON 字典：`mode/program_only/categories/excluded_categories/domains/excluded_domains/required_status/course_names/preferences/hard_fields/explicit_fields`。偏好含 workload/grading/difficulty/attendance/assessment/prerequisites/teachers/target_term；`hard_fields` 接受 `preferences.` 前缀。后续明确表达覆盖旧偏好，换话题停止继承。

发现模式加载完整有评分候选页（不再按原始总分预截400/250），先按教师页评价与独立维度排序，再合并同名页，保留 `alternative_pages`。数值维度进行样本收缩；考勤、考核、先修从有页/教师/学期来源的评论提取为 known/unknown/conflicting，不从低作业猜不点名。文本证据索引按数据库快照进程缓存；不保存评论作者画像。

发现结果返回 `mode=discovery/groups=None`，每门带 `selected_page_id/evidence_summary/classification/availability_status/program_relation/eligibility_note`，清楚区分研究生元数据与本科可选资格。历史评课不等于当前开课、个人资格或学分认定。默认3门卡片预览，完整课程与证据按需展开。

以下旧参数与三组返回用于兼容直接工具调用及 `program_plan`，不作为公开发现默认规则。

**参数**：
```python
request: dict | None = None                # 上述统一需求结构；自然语言调用必传
profile: dict | None = None
major: str | None = None
grade: str | None = None
interests: list[str] | str | None = None
preference_type: "balanced" | "easy_grade" | "learn_hard" | None = None
preference: str | None = None
keywords: list[str] | str | None = None       # 课程范围硬限定（问句功能词/量词会被忽略，见下）
max_results: int = 10
taken_courses: list[str] | None = None         # None 表示未知
current_year_index: int | None = None
current_term: str | None = None
gpa: float | None = None
workload_preference: str | None = None
course_scope: "all" | "required" | "elective" | "general" = "all"
preferred_teachers: list[str] | str | None = None
target_term: str | None = None
personal_tree: dict | list | None = None
```

顶层显式参数覆盖 `profile` 中的旧值。工具已永久移除 `schedule_constraints`；早八、晚课、星期和课表冲突不参与推荐。

**返回值**：
```python
{
    "recommendations": [...],  # 三组拼接，兼容旧调用方
    "groups": {
        "required": [...],     # 培养方案必修
        "elective": [...],     # 方案内选修
        "exploratory": [...]   # 仅由本轮明确兴趣触发，且标注方案外
    },
    "progress": {...} | None,
    "program_context": {
        "matched": True,
        "source": "personal" | "generic" | "unavailable",
        "name": "...",
        "taken_courses_known": True
    },
    "profile_note": {"name": "均衡兼顾", "source": "explicit|gpa_default|default"},
    "limitations": [...],
    "program_term_courses": {   # 可选：仅当硬关键词把候选清空且方案可用时出现
        "target_term": "2春", "required": [...], "elective": [...],
        "count": 9, "credits": 25.5
    },
    # 同名多页披露（2026-09-22）：一门课在评课社区常有多页（每位老师/班次一页），
    # 头号分数只是一页的分数，必须让同学知道来处与范围
    "same_name_pages": 30,          # 同名页数（样本>0）
    "same_name_scored_pages": 23,   # 其中样本≥3 的页数
    "score_range": "1.5~10.0",      # 各页（样本≥3）分数区间
    "page_note": "本分数只代表「量子物理」在评课社区的一个页面（涂涛，62 条）…",
    "total_candidates": 110,
    "filtered_count": 10
}
```

**旧参数/方案规划兼容算法**：
```
1. 数据边界：个人方案 > 同专业同年级通用方案 > 无方案透明降级。
2. 硬条件：keywords / course_scope；兴趣、工作量、教师、目标学期仅在用户说“只要/必须”时升级为硬过滤。
   - keywords 只丢**形态上是问句功能词/量词**的词（“下学期给我”“一些”“帮我”，2026-09-22 修复），
     并在 `limitations` 里列明；**库里查不到的课名不丢** —— 用户真报了不存在的课仍如实回 0 门、不放宽。
   - 关键词先剥掉尾部角色词（“老师/教师/教授/班级/班/的”）再查库校验：
     「线性代数（B1）老师推荐」→ keywords=`["线性代数（B1）"]`（2026-09-22 修复，此前整词被丢→“0 门”）。
3. 软排序：兴趣、工作量、给分、挑战性、教师、目标学期默认只影响排序；软偏好零命中时保留硬范围内候选。
4. 缺省画像：本轮明确需求优先；仅在没有明确偏好时按 GPA 选择 easy_grade / balanced / learn_hard。
5. 分组：必修 → 方案内选修 → 方向补充；方向补充只由本轮明确兴趣触发，自动从已修课推测的兴趣不触发。
6. 评分：真实评课均分结合小样本收缩；方案课程号按“精确码（样本量≥3）→ 前缀码+同名 → 同名最大样本”
   映射到评课页（2026-09-22 修「教务 6 位前缀码命中 n=1 残缺行」，如计算机组成原理 1.0→8.0）。
7. 透明性：已修记录未知时不声称“未修缺口”；硬条件零命中不放宽，并写入 limitations。
8. 空池兜底（2026-09-22）：硬关键词把候选清空且方案可用时，另开 `program_term_courses` 字段给出
   目标学期的方案课程清单（含无评课映射课，`rated=false`）；`recommendations` 仍为空，硬条件不放宽。
9. 指定课程直查（`source="exact_course"`，列该课全部班级，不受 max_results 截断）的评分呈现纪律
   （2026-09-22 修用户实测「未知老师 + 评分极低」）：
   - **0 条样本**的班级不入表 → 计入 `unrated_class_count` + limitations（“没有任何评课数据”≠“0 分”）；
   - **评课页未标注教师且样本 < 3 条**的不入表 → 计入 `unlabeled_class_count` + limitations
     （此前渲染成「未知 | 10.0分·1条」）；
   - **样本 < 3 条**的班级排在最后，并带 `sample_note`（“样本量少（仅 N 条），参考价值有限”）；
   - 排序按样本量降序，真实大样本班级在表首（此前两条 1 条样本的裸课名排在 92 条样本的班级前面）。
```

**数据卡与「点击追问」（2026-09-22）**：
- `data.table` 推给前端的数据卡可带两个可选字段：`row_questions`（与 `rows` 一一对应的追问问句，
  如「量子物理有哪些老师？」）与 `actions`（卡片级快捷按钮，如「量子物理 的评论原文」）。
- 前端点击该行/按钮**只把问句填进输入框并聚焦，不自动发送**，同学可改完再发。
- 生成规则（**每一行都可问**）：
  - 评课对比卡（一行=一个班）：单个老师名（2~4 汉字）→「<课> <老师> 老师怎么样？」；合教组合 →
    「<课> <甲、乙> 合教的班怎么样？」；评课页未标注老师 →「<课> 未标注老师的那个班怎么样？」；
    其它异常名 →「<课> <原名> 这个班怎么样？」。
  - 课程推荐 / 搜索结果卡（一行=一门课）：带老师 → 按该老师问（同上）；不带老师 →「<课>怎么样？」。
  - **不得**统一问「<课>有哪些老师？」（2026-09-22 用户实测「电磁学C 点击后还是有哪些老师」后改）。
  - 各问法均已真机验证能答到"这个班"或"这门课"。
- `analyze_teacher` 课程模式额外返回 `community_url` / `same_name_pages` / `score_range` / `page_note`，
  摘要里同时给出评课页链接与下钻指引；`_build_tool_summary` 对课程类结果统一追加
  「下钻指引：想按老师看可问『<课>有哪些老师』、想看评论原文可问『<课>的评论』」。

**冲突边界**：
- `recommend_courses` 不检查个人课表，也不接受任何时间偏好参数。
- “推荐几门课并看看是否冲突”只执行普通推荐，并通过 `limitations` 明示尚未检查冲突。
- 已有的独立 `check_course_conflict` 保留，用于用户单独提出课表冲突检查时调用。

**Plan-and-Execute 兼容性**：
- 仅方案规划入口按需求注入已认证学号对应的已修课程和个人方案树；公开发现不自动用 GPA/专业决定范围。
- 显式推荐动作在确定性路由中优先于 embedding 首分类；仅含“选修”名词的冲突问句仍走独立冲突检查。

---

### get_course_reviews

`get_course_reviews(course_name, teacher=None, limit=6)` 从一个评课社区页面取评论，默认返回 6 条，最多 20 条，每条正文最多 1,200 字。评分、评价总数、教师和链接均属于该页。`rate_count` 为页面评价总数，`count` 为本次返回的正文条数。

只查评分与评价人数时，可传 `limit=0`。命中时只查统计和来源，不读取评论正文，`reviews` 为空且 `count=0`，不能据此认定无人评论。匹配班次、同课其他班次、部分匹配提示和来源链接仍保留。询问口碑、作业量或原文时保留评论。

先匹配归一化后的完整课名，再考虑近似课名。指定教师时，每组课名内依次优先选择教师集合相同、覆盖全部所查教师、只覆盖部分教师的页。部分匹配时返回实际授课教师并说明差异。同一优先级按评价数和均分降序选页。教师零命中时返回空评论、空链接和零分零条，并在 `available_teachers` 给出可查教师。

### 12. compare_courses

| 项目 | 内容 |
|------|------|
| **所属模块** | `tools/advisor_tools.py` |
| **当前状态** | ✅ 可用（icourse.club 真实评课快照） |
| **升级计划** | 随评课快照刷新自动更新 |

**功能**：对比两门课程。

**参数**：
```python
course_a: str  # 第一门课名称
course_b: str  # 第二门课名称
```

**返回值**：
```python
{
    "course_a": {"name": "...", "rating": 8.7, "difficulty": 6.5, ...},
    "course_b": {"name": "...", "rating": 8.5, "difficulty": 7.2, ...},
    "comparison": {
        "winner_rating": "机器学习导论",
        "winner_easy": "算法设计与分析",
        "suggestion": "想学东西选评分高的，想轻松选难度低的"
    }
}
```

两个课名分别匹配。归一化后同名的页优先，同级候选按评价数和均分降序排列。

**已知问题**：

- `suggestion` 是硬编码的一句话，不够个性化

---

### 13. analyze_teacher

2026-10-29：明确单课程点评（如 `点评我培养方案课程中的“图论”`）优先进入本工具的 `course` 模式，不因“培养方案”子串改查整份个人方案。该窄路由用于正常及熔断路径；不猜模糊课程，不截断明确包含完整方案的复合请求。见 [修复与验收记录](pet-feedback-course-review-2026-10-29.md)。

| 项目 | 内容 |
|------|------|
| **所属模块** | `tools/advisor_tools.py` |
| **当前状态** | ✅ 可用（2982 位教师、同课多师独立统计） |
| **升级计划** | 随评课快照刷新自动更新 |

**功能**：分析指定教师的评价。

**参数**：
```python
teacher_name: str  # 教师姓名
```

**返回值**：
```python
{
    "teacher": "王教授",
    "courses": ["机器学习导论", "深度学习"],
    "avg_rating": 8.8,
    "teaching_style": "善于结合实例、课件精美",
    "strengths": ["科研能力强", "课程紧跟前沿"],
    "weaknesses": ["实验环境要求高"],
    "review_summary": "...",
    "review_count": 85
}
```

**实现**：
```
1. 先查 teacher_reviews 表
2. 找不到 → 从 course_reviews 聚合（按 teacher 字段）
3. 仍找不到 → 返回 error
```

---

## 模块四：日程管理（schedule_tools.py）— 5 个 Tool

### 14. add_event

| 项目 | 内容 |
|------|------|
| **所属模块** | `tools/schedule_tools.py` |
| **当前状态** | ✅ 可用 |
| **升级计划** | 不变 |

**功能**：添加日程事件，自动检测冲突。

**参数**：
```python
student_id: str           # 学号
title: str                # 标题
start_time: str           # ISO格式 "2026-07-29T15:00:00"
end_time: str             # ISO格式
location: str = None      # 地点（可选）
description: str = None   # 备注（可选）
```

**返回值**：
```python
{
    "success": True,
    "event_id": 123,
    "conflicts": [],           # 冲突事件列表
    "has_conflict": False
}
```

**验证逻辑**：
- title 不能为空
- start_time < end_time
- 时间格式必须为 ISO
- 自动检查时间重叠

**Plan-and-Execute 兼容性**：
- 可依赖其他 Step 的结果（如"把考试添加到日程" → `{step_1.exam_date}`）

---

### 15. get_day_view

| 项目 | 内容 |
|------|------|
| **所属模块** | `tools/schedule_tools.py` |
| **当前状态** | ✅ 可用 |
| **升级计划** | 不变 |

**功能**：获取指定日期的日程视图。

**参数**：
```python
student_id: str            # 学号
date_str: str = None       # 日期 ISO 格式，默认今天
```

**返回值**：
```python
{
    "date": "2026-07-31",
    "day_of_week": "周五",
    "events": [
        {"title": "...", "type": "course", "start_time": "08:00", "end_time": "09:35", ...}
    ],
    "count": 3
}
```

---

### 16. get_week_view

| 项目 | 内容 |
|------|------|
| **所属模块** | `tools/schedule_tools.py` |
| **当前状态** | ✅ 可用 |
| **升级计划** | 不变 |

**功能**：获取本周日程概览。

**参数**：
```python
student_id: str               # 学号
start_date: str = None        # 周起始日期，默认本周一
```

**返回值**：
```python
{
    "week_start": "2026-07-27",
    "week_end": "2026-08-02",
    "daily": {
        "周一": {"event_count": 3, "busy_hours": 4.5},
        "周二": {"event_count": 0, "busy_hours": 0},
        ...
    },
    "total_events": 12,
    "busiest_day": "周三",
    "free_days": ["周二", "周六"]
}
```

---

### 17. check_conflict

| 项目 | 内容 |
|------|------|
| **所属模块** | `tools/schedule_tools.py` |
| **当前状态** | ✅ 可用 |
| **升级计划** | 不变 |

**功能**：检查指定时间段是否有冲突。

**参数**：
```python
student_id: str    # 学号
start_time: str    # ISO 格式
end_time: str      # ISO 格式
```

**返回值**：
```python
{
    "has_conflict": True,
    "conflicts": [
        {"event_id": 5, "title": "数学分析B2", "time": "...", "type": "course"}
    ]
}
```

---

### 18. import_schedule

| 项目 | 内容 |
|------|------|
| **所属模块** | `tools/schedule_tools.py` |
| **当前状态** | ✅ 可用（依赖 query_schedule） |
| **升级计划** | ★ 随 query_schedule 自动升级 |

**功能**：将课表导入为重复日程事件。

**参数**：
```python
student_id: str  # 学号
```

**返回值**：
```python
{
    "imported_count": 5,
    "courses": ["数学分析B2", "程序设计基础", ...],
    "note": "已导入 5 门课程，时间范围为第1-18周，每周重复"
}
```

**实现**：
1. 调用 `query_schedule` 获取课表
2. 解析 time 字段（"周一3-4节"）→ 映射到具体时间
3. 插入 events 表（`is_recurring=1, source='schedule_import'`）
4. 去重：已导入的不重复插入

**已知问题（P3-3 已修复，2026-08-22）**：
- `base_date` 硬编码已改读 `config.SEMESTER`（env `XIAOWO_SEMESTER_START` 可覆盖；当前 2026-08-31）
- 节次映射已统一走 `utils/course_periods.PERIOD_TIMES`（13 节含晚课 11-13）

---

## 模块五：选课冲突与退补选评估（selection_tools.py）— 2 个 Tool ★ 新增（2026-08-15 H 项）

> 背景：此前选课时间冲突靠 LLM 目测时间字符串，会把周次不重叠的课误判为冲突。
> 本模块提供精确到周次/节次/时钟的冲突检测与学分压力评估。时间解析与冲突判定
> 逻辑在 `utils/schedule_parse.py`（纯函数，可独立单测）。

### 19. check_course_conflict

| 项目 | 内容 |
|------|------|
| **所属模块** | `tools/selection_tools.py` |
| **当前状态** | ✅ 可用（H 项新增） |
| **升级计划** | 候选课排课数据接入后支持推荐课程与已选课表间的冲突检测 |

**功能**：检测已选课程之间的节次级时间冲突（精确到周次/节次；周次不重叠不算冲突）。

**参数**：
```python
student_id: str          # 学号（个人数据工具，未登录返回 locked 提示）
course_names: list[str]  # 可选，只检测这些课程；不在已选数据中的列入 missing 如实标注
```

**返回值**：
```python
{
    "student_id": "PB25111691",
    "total": 14,
    "courses": [...],            # 参与检测的课程（含 time/location/credits）
    "conflicts": [               # 冲突对（同对多时段只报一次）
        {"course_a": "课程A", "course_b": "课程B", "day": "周二",
         "a_time": "...", "b_time": "...", "reason": "节次重叠",
         "weeks_unknown": True}  # True=周次未知按重叠保守判定
    ],
    "conflict_count": 0,
    "time_incomplete": ["社会主义发展史"],   # 无排课时间，无法精确判定
    "missing": [],               # course_names 中未匹配到的课程
    "source": "fallback",        # 本地缓存/模拟数据
    "note": "..."
}
```

**判定口径**：星期不同→不冲突；周次双方已知且不交叠→不冲突（周次未知→保守按重叠并标注）；双方有节次号→按节次交集；否则按时钟区间（节次可换算为时钟）；两者皆无→unknown 如实说明。

### 20. evaluate_selection_pressure

| 项目 | 内容 |
|------|------|
| **所属模块** | `tools/selection_tools.py` |
| **当前状态** | ✅ 可用（H 项新增） |
| **升级计划** | 加课模拟接入 catalog 排课后可计入真实学分/冲突 |

**功能**：评估当前选课学分压力与时间负荷，支持模拟退课/加课。

**参数**：
```python
student_id: str            # 学号
add_courses: list[str]     # 可选，模拟加课（无排课/学分数据 → adds_pending 如实标注）
drop_courses: list[str]    # 可选，模拟退课（按归一化课程名匹配）
credit_cap: float          # 可选，学分上限参考值，默认 30（以教务系统为准）
```

**返回值**：
```python
{
    "student_id": "...", "credit_cap": 30.0, "source": "fallback",
    "current": {
        "course_count": 14, "total_credits": 31.0, "margin": 1.0, "over_cap": True,
        "conflict_count": 0, "conflicts": [...],
        "time_incomplete": [...],
        "daily": {"周一": {"course_count": 2, "slot_count": 2, "period_count": 4}, ...},
        "busiest_day": "周二"
    },
    "after_add_drop": {...},   # 模拟后统计（无加退时 None）
    "drops_applied": ["力学B"], "drops_missing": [], "adds_pending": ["量子力学"],
    "suggestions": ["当前总学分 31.0 已超过 30.0 学分参考上限..."],
    "note": "学分上限为参考值（默认 30），最终以教务系统为准..."
}
```

### 共享基础设施补充：utils/schedule_parse.py ★ 新增

- `parse_course_time(time_str)` → 时间段列表（day/day_num/weeks/weeks_raw/periods/clock/raw），兼容 jw 格式、爬取备份格式、实验课时钟变体（`第19:00~19:30节`）、分号多段
- `slots_overlap(a, b)` → `("conflict"|"no_conflict"|"unknown", {reason, weeks_unknown})`
- 节次→时钟换算复用 `utils/course_periods.PERIOD_TIMES`

---

## 共享基础设施

### tools/api_client.py ★ 新增

所有 catalog.ustc.edu.cn API 的统一封装层。

```python
class CatalogAPI:
    BASE_URL = "https://catalog.ustc.edu.cn"
    TIMEOUT = 10  # 秒

    def get_timetable(self, date: str) -> list[dict]
    def get_semesters(self) -> list[dict]
    def get_courses(self, semester_id: str) -> list[dict]
    def get_exams(self, semester_id: str) -> list[dict]
    def search_courses(self, keyword: str) -> list[dict]
```

**设计要点**：
- 所有方法返回原始 JSON（由调用方 Tool 做格式转换）
- 网络错误返回 `{"error": "..."}` 而非抛异常
- 内置简单缓存（同一天内不重复请求同一 API）
- 日志记录每次 API 调用

### 内部函数复用关系

```
course_tools._query_grades()     → query_grade + calc_gpa
schedule_tools._check_conflicts → add_event + check_conflict
schedule_tools._query_day_events → get_day_view + get_week_view
advisor_tools._generate_reason   → recommend_courses
```

---

## Tool 与 Plan-and-Execute 的交互规范

### 所有 Tool 的通用规则

1. **返回值必须是 dict**（LangChain Tool 框架要求）
2. **成功时可不包含 `error` 字段**，失败时必须包含
3. **不包含控制流逻辑**（Tool 不决定下一步做什么，由 Planner/Executor 决定）
4. **无副作用查询类 Tool**（search/query/get/find/check）→ 可安全重试
5. **有副作用写入类 Tool**（add_event/import_schedule）→ Executor 需标记"已执行"防止重复

### Planner 可用的 Tool 映射

```python
TOOL_REGISTRY = {
    # FAQ
    "search_faq": search_faq,
    "get_faq_categories": get_faq_categories,
    # Course
    "query_schedule": query_schedule,
    "find_empty_room": find_empty_room,
    "query_grade": query_grade,
    "calc_gpa": calc_gpa,
    "query_exam": query_exam,
    "search_courses": search_courses,        # ★ 新增
    "get_semester_list": get_semester_list,   # ★ 新增
    # Advisor
    "collect_preferences": collect_preferences,
    "recommend_courses": recommend_courses,
    "compare_courses": compare_courses,
    "analyze_teacher": analyze_teacher,
    # Schedule
    "add_event": add_event,
    "get_day_view": get_day_view,
    "get_week_view": get_week_view,
    "check_conflict": check_conflict,
    "import_schedule": import_schedule,
}
```

### Context 自动提取的 fact 列表

| Tool | 提取的 fact key | 类型 | 示例 |
|------|-----------------|------|------|
| calc_gpa | `gpa` | float | 3.26 |
| calc_gpa | `total_credits` | int | 19 |
| query_schedule | `count` | int | 5 |
| query_grade | `count` | int | 6 |
| query_exam | — | — | 不提取（结构复杂） |
| recommend_courses | `filtered_count` | int | 5 |
| find_empty_room | `count` | int | 3 |
| search_faq | `found` | bool | True |
| add_event | `has_conflict` | bool | False |
| check_conflict | `has_conflict` | bool | True |

---

## 各 Tool 的测试用例（最小集）

### 智能问答
| Tool | 测试输入 | 预期输出 |
|------|---------|---------|
| search_faq | "学生证怎么补办" | found=True, top_score>0.3 |
| search_faq | "" (空输入) | found=False, error非空 |
| get_faq_categories | 无参数 | 返回非空列表 |

### 课业助手
| Tool | 测试输入 | 预期输出 |
|------|---------|---------|
| query_schedule | student_id=PB20240001 | count=5 |
| query_schedule | day="周一" | 只返回周一的课 |
| find_empty_room | building="三教", time="今天下午" | count>0 |
| query_grade | student_id=PB20240001 | count=6 |
| query_grade | course_name="数学" | 只返回数学相关 |
| calc_gpa | student_id=PB20240001 | gpa≈3.26 |
| calc_gpa | semester="2025-2026-1" | 只算该学期 |
| query_exam | student_id=PB20240001 | exams非空 |

### 选课顾问
| Tool | 测试输入 | 预期输出 |
|------|---------|---------|
| collect_preferences | 无参数 | status="collecting" |
| recommend_courses | profile={"interests":["人工智能"]} | 推荐含ML相关课 |
| compare_courses | "机器学习导论" vs "算法设计与分析" | comparison非空 |
| analyze_teacher | "王教授" | courses包含ML课 |
| analyze_teacher | "不存在的老师" | error非空 |

### 日程管理
| Tool | 测试输入 | 预期输出 |
|------|---------|---------|
| add_event | title="考试", start/end合法 | success=True |
| add_event | title="" (空标题) | success=False |
| get_day_view | 今天日期 | count>=0 |
| get_week_view | 无参数 | daily有7天 |
| check_conflict | 与已有事件重叠时间 | has_conflict=True |
| import_schedule | student_id=PB20240001 | imported_count=5 |

---

## 2026-08-22 增补（v2.2：工具生态 + 活动数据线）

> 注册表现状：**31 个内置工具**（2026-09-29 与真实注册对齐：补入 search_all_lessons / get_course_reviews / compare_programs）。生态自检工具 `eco:echo` 已下线（校园工具改走跳转链接），`tools/ecosystem/` 框架保留供将来接入第三方工具（`agents/tool_registry.py` 仍会合并）。本文上半部分的旧状态说明以本节和各工具最新正文为准。

### 更正与重写说明（覆盖上文对应条目）

| 条目 | 变更 |
|---|---|
| §6 calc_gpa 绩点表 | 上文"科大4.3制对照表：100→4.3, 95→4.0, 90→3.7"**描述过时**。代码 `utils/gpa_calculator.py` 与官方一致：**94~90→4.0(A)，89~85→3.7(A－)**，90 分对应 4.0 |
| §3 query_schedule / §4 find_empty_room | "模拟数据/种子数据"状态描述过时：主路径为 jw API/catalog API 实时数据 + SQLite 降级；假数据 fallback 已删除（P1-2 治理），不可用时如实提示 |
| §18 import_schedule | **已重写（2026-08-22）**：开学日期读 `config.SEMESTER`；节次换算走 `utils/schedule_parse` + 官方 13 节次表（含晚课 11-13 节）；无"第"前缀写法自动补齐；解析失败不猜时间，`time_unparsed` 如实列出 |
| query_daily_schedule（新增说明） | 降级分支已重写：统一解析器按星期取时段，输出精确时钟/节次/周次（`weeks` 字段）；同课多时段逐段返回 |
| §10 collect_preferences | 已按当前学号分桶隔离；仍为进程内状态、不持久化。活动域画像由 `services/activity_profile.py` 独立承担 |

### 27. render_link（tools/link_tools.py）

| 项目 | 内容 |
|---|---|
| 功能 | 按场景给出校园官方系统/平台跳转入口（强操作类诉求：选退课/评教/缴费等） |
| 参数 | `scene: str`（场景描述，如"退课""交学费""评教"） |
| 返回 | `{"found": true, "name", "url", "description", "category", "matched_keywords", "source": "官方"}`；无匹配 `found=false` + 提示禁止编造 URL |
| 数据源 | `config/links.yaml`（19 条已核实官方链接，六分类 + 场景关键词；8 个高频入口另带 `featured/priority`；与校园服务页共用） |
| 约束 | THINK 规则 21：URL 只能来自本工具返回或知识库来源；找不到入口如实说明 |

### 28. query_activities（tools/activity_tools.py）

> 2026-11-07 移动分类契约：浏览结果增加学校原始 `module`（d/z/t/m/l 或空/未知），`/campus/activities` DTO 与客户端完整列表缓存均保留。`category` 仍为项目类型；不得按名称猜五育。旧 provider 无该字段时返回 null，移动端归“未分类”。分类计数、分支和关键词在既有完整缓存上本地计算，不额外访问学校。

| 项目 | 内容 |
|---|---|
| 功能 | 查询青春科大（第二课堂）当前可报名活动（实时，10 分钟 TTL 缓存） |
| 参数 | `keyword`（匹配名称/简介/主办方）、`category`、`time_window`（"即将截止"/"周末"/"本周"）、`limit`、`student_id`（自动注入） |
| 返回 | `{"count", "total_enrolment", "activities": [{name/organizer/category/start/end/apply_start/apply_end/place/campus/contact/form/people_num/service_hour/description}], "fetched_at", "source"}` |
| 数据源 | `services/young_client.py`（报名中列表）；**token 失效自动回退快照**（source 标"本地缓存"）；展示集缺地点/联系人时经详情接口 `fetch_item_detail`（queryItemById）兜底补全（最多 4 条/次，0.6s 节流，进程级缓存） |
| 副作用 | 返回项计入偏好画像 asked 流水（最多 3 条/次） |
| 决策 | THINK 规则 22 + intents「活动推荐」意图；报名入口走规则 21 |

### 培养方案工具来源约定（program_tools.py）

`get_my_program`、`get_program_progress` 和 `plan_semester` 统一使用以下来源语义：

| `source` | 含义 | UI 要求 |
|---|---|---|
| `personal` | 当前认证用户的教务个人培养方案树 | 显示“教务系统个人培养方案” |
| `generic` | 个人方案不可用，按当前用户已验证的专业和年级命中本地通用方案 | 醒目标注“专业通用参考，不是个人培养方案” |
| `unavailable` | 个人方案和对应通用方案均不可用 | 明确报错，不猜专业或年级 |

- 三个工具均返回 `personal`、`source` 和 `fallback_from_personal`；个人方案树通过 `personal_tree` 参数传入。
- CAS 档案学号必须与认证学号一致；专业、年级只从该用户的 `student-info` 或成绩档案提取，年份统一为 `YYYY级`。
- 登录会话缺专业/年级时不读取匿名预览控件；个人方案树注入、CAS 客户端和缓存均按用户隔离。

### 生态工具协议 v1（tools/ecosystem/）

- 加载器扫描 `*.spec.yaml` + 同名 `.py`（`run(params, ctx) -> dict`）；`eco:` 前缀强校验、9 必填字段（name/display_name/provider/description/version/permission/params_schema/result_schema/source_hint）、坏 Spec 拒载不炸、进程级缓存、ctx 注入学号；
- `_TOOL_LIST` 动态纳入（含参数必填/可选提示）；摘要强制署名"第三方工具 · XX 提供，仅供参考"（THINK 规则 20 + COMPOSE 署名保留）；
- 投稿指南见 `tools/ecosystem/README.md`；自检 `scripts/verify_ecosystem.py`。

### 配套服务（非注册工具）

- **`services/young_client.py`（13 方法）**：fetch_enrolment_activities / fetch_end_activities / fetch_item_detail（`/mobile/item/queryItemById`，142 字段，含 placeInfo/xq/linkMan/tel/formName，2026-09-02 实测）/ fetch_my_profile（五维成绩+学时+社团）/ fetch_my_labels（兴趣标签）/ fetch_my_favorites / fetch_my_followed_depts / fetch_tobe_involved（type 必传）；AES-128-CBC 协议，token ~7 天。**公开性分类（2026-09-02 实测）：门户 young.ustc.edu.cn/main.htm 及栏目页公开可浏览；全部数据接口（/mobile/*、/item/*）无 token 一律 500 Token失效，需 X-Access-Token**。
- **`services/activity_profile.py`**：画像（平台标签冷启动 + 模块学时 d德z智t体m美l劳 + 行为权重 90 天窗口）；`personal_score` 三路命中（行为/标签词/均衡补短板，缺口≥20% 计分封顶 0.85，最高模块不加持）。
- **`services/activity_recommender.py`**：四因子 urgency0.30/freetime0.25/personal0.30/hotness0.15（无画像退回三因子）+ MMR；FreeTimeMatcher 已改 schedule_parse 解析。
- **`scripts/crawl_young.py`**：个人快照（`scripts/data/young_personal/young_snapshot.json`）。

## 2026-08-27 增补（v3.0：Web API、联网证据与审核发布）

> 本节描述 `xiaowo_web/` 的公开契约。它不会增加 LangGraph 注册 Tool 数量，也不得改变上文已经确认的课程推荐、独立冲突检查和个人身份边界。完整产品规格见 `docs/小蜗_Web应用与联网RAG技术规格.md`。

### Web 运行模式

- `XIAOWO_AUTH_MODE` 只能为 `anonymous`、`demo`、`cas`，模式互斥。
- demo 身份固定为 `PB25111691 / 测试 / 计算机科学与技术 / 2025级`；demo 管理员只操作 `namespace=demo`，不能发布 production。
- HTTP production 只允许 anonymous，个人学业与审核 API 固定拒绝访问。
- CAS 模式只在精确可信的 HTTPS `XIAOWO_PUBLIC_ORIGIN` 下启用；专业、年级、成绩、课表和培养方案只取当前认证学号的数据。

### API 与 SSE 契约

所有接口使用 `/api/v1`。稳定表面包括：

| 模块 | 端点 |
|---|---|
| 系统 | `GET /health/live`、`GET /health/ready`、`GET /config/public` |
| 认证 | `GET /auth/session`、`POST /auth/demo`、CAS login/callback、`POST /auth/logout` |
| 历史 | `GET/POST /conversations`、删除单条、删除全部 |
| 回答 | `POST /chat/runs`、`GET /chat/runs/{id}/events`、`POST /chat/runs/{id}/cancel` |
| 学业 | `GET /academic/overview`、`/program`、`/courses`、`/schedule`；真实学校身份另有 `/academic/young` 本人第二课堂概览 |
| 校园 | `GET /campus/services`、`GET /campus/activities`、`GET /campus/tools`；登录用户另有工具申请、我的申请、通知与已读接口 |
| 反馈 | `POST /answers/{id}/feedback` |
| 管理 | `/admin` 下的校园工具申请/目录/审计，以及知识审核条目、版本、逐块批准、拒绝、撤回、复抓、发布重试、generation、来源规则建议 |

匿名 `POST /chat/runs` 在当前问句通过公开主题检查时返回 `public_question_eligible: true`。同一会话的联网短追问（如“错误”“再查一次”）可通过 `previous_public_question` 携带上一条合格的用户问句，最多 300 字。服务端复核文本和追问类型，仅为本次模型调用附上一条用户消息。匿名会话历史由客户端保存。

SSE 通过 `run.created`、`stage.changed` 报告运行进度，通过 `source.found` 和 `data.table` 传递来源与卡片。`answer.delta` 追加正文，`answer.segment` 替换正文或清回等待态。终态事件为 `answer.completed`、`run.cancelled` 或带稳定错误码的 `run.failed`。禁止发送思维链、提示词、工具选择理由、堆栈或凭证。`answer.segment`/`answer.completed` 为替换语义（最终段覆盖 `answer.delta` 已拼出的内容）；生成超时但已有流式正文时以 `answer.completed`（`terminal_reason=GENERATION_TIMEOUT_PARTIAL`、`truncated=true`）部分收尾，不整体失败。事件 ID 在单个 run 内单调递增，并按创建它的 principal 隔离。最终正文、结构卡及部分超时标记保存到既有加密历史；追问仅附最多 4000 字的有界条目引用，账户数据不进入公网查询。事件提交 SQLite 后通过进程内通知立即唤醒 SSE；每 1 秒读取 SQLite 作为多进程和漏通知兜底，不再以 0.1 秒固定轮询。

### 本地 QA 适配

- `LegacyQaRunner` 通过有界执行器复用 `agents/qa/graph.py::run_qa`，不把同步 LangGraph 工作阻塞在 FastAPI 事件循环。
- 工具结果、来源、限制和已有课程卡片转换为公开 SSE 事件；转换不得篡改数值或伪造来源。

**2026-09-05 增补（事件面扩展）**：
- **`data.table`** 在工具完成后推送成绩、课表、课程、活动、培养方案、校园通知、师资等预览卡。卡片包含 `title`、`columns`、`rows`、`source_tool`，支持逐行追问的卡片另带 `row_questions`。服务端按内容指纹抑制重复推送，前端按标题、工具和行内容更新已有卡片。
- **`stage.changed(action=…)`**：动作播报（"已理解问题：意图「X」/已确定并行查询：A+B/✅ A 已获取结果/信息已齐"）——匿名（不含学号/成绩/规则）；per-run 经 QaState 传递，并发 run 不串线。
- **占位段**：run 开始时发送 `answer.segment`（`placeholder=true`）。任一可调用工具的轮次先输出正文再改调工具时，服务端再次发送此段，并清空超时收尾用的正文。前端清除当前正文，保留数据卡并显示等待提示。下一条 `answer.delta` 从空正文开始累积；`answer.completed.markdown` 与历史存储的最终正文一致，`claims` 保存证据元数据。完成事件同时返回 `structured`；手机先显示正文，数据卡默认两条轻量预览，完整明细在详情面板中筛选、逐条展开；原始Markdown长表也默认收纳。选课卡包含时间、地点，正文不重复完整列表，明确要求的详细点评仍充分回答。模型失败时仍保留完整卡，不输出其内部大摘要。
- **`/api/v1/campus/activities`**：新增 `time_window`（含 **今日**——北京时区锚定）与登录态注入 `student_id`（推荐引擎个性化）；活动条目含 `reason`（推荐理由）。
- `ApprovedKnowledgeRetriever` 只读取当前 principal 命名空间在 `review.db` 标记为 active 且完整性有效的 generation；demo、anonymous/CAS 索引严格隔离。
- 推荐侧永久不接收 `schedule_constraints`、`force_calls` 或 `pending_force_calls`；复合“推荐且不冲突”仍只推荐并提示未查课表，独立 `check_course_conflict` 保留。

### 联网证据保底

联网门控在本地 `found=false`、权威证据低于阈值、问题明确要求最新信息或用户本轮选择“联网”时触发；用户选择“本地”时永久禁止该轮联网。

1. `SearchPrivacyGuard` 先确定性清除或拒绝外发学号、姓名、成绩、课表、培养方案、画像、CAS 信息和私密上下文。
2. `SearxngClient` 在 4 秒预算内搜索；科大问题同时走审核白名单通道和全网通道。（搜索源按 `XIAOWO_SEARCH_PROVIDER` 选择：**baidu**（百度千帆，自带 authority_score 权威分，2026-09-05 定稿）/ 博查（bocha）/ SearXNG；校内事务问题自动注入 `site:ustc.edu.cn` 业务词查询，命中后按"信任级主序 + 权威分副序"重排取 Top 3——详见部署记录 §7/§9。）
3. `Crawl4AiClient` 只调用私有 adapter，Top 3 并行抓取；URL、DNS 和每跳重定向均执行 SSRF 防护与 robots/限速约束。
   统一问答的 `search_web` 最多检查 10 个搜索候选，抓取阶段共享时限和 8 次正文请求额度。HTML 顺延补抓至最多 4 个可用正文，校内官方 PDF 独立验证 robots、DNS 和固定连接，最多下载 3 份，每份限 10,000,000 字节、整份最多 80 页。页数或文本量超出全篇隐私检查能力时拒绝正文。搜索摘要最多 4,000 字，网页与 PDF 正文摘录最多 10,000 字，长文保留导语、表头和问题命中窗口。
4. `SourceTrustStore` 按精确 host/path 白名单分级。未知 `*.ustc.edu.cn` 只能获得 `ustc_domain` 标签，不能自动成为 `official_primary`。
5. 一个有效官方一手来源，或一个可靠来源加一个相互独立的佐证（任意信任级），才能支撑确定结论。证据冲突时单列“信息存在分歧”；不足时固定说明“暂未找到足够可靠的联网证据”并展示不足来源。
6. `StructuredClaimExtractor` 默认复用 `LLM_MODEL`，也可由 `XIAOWO_EVIDENCE_EXTRACTOR_MODEL` 独立指定。联网 readiness 必须先通过合成公开文本的结构化输出与逐字引用探针；未配置、超时或格式不合格时保持 fail-closed，并返回可诊断的证据不足原因。

整个 run 从创建起计算 20 秒硬上限：搜索 4 秒、证据 12 秒、生成到第 18 秒，最后 2 秒用于确定性收尾。达到证据门槛立即取消低优先级抓取。

### 异步反哺与审核

- 当前回答完成后只把实际引用过的公开快照、片段、脱敏主题、证据关系和抓取元数据写入持久队列；不保存原始问题、账号、个人资料、私密上下文或完整回答。
- `python -m xiaowo_web.worker` 独立执行清洗、近重复检查、复抓和发布；worker 停止不影响聊天完成。
- 审核者查看不可变原文、模型稿、人工版本、diff 和分块；每块必须明确为 `approved` 或 `rejected`，不能在仍有 `pending` 时发布，且至少一块为 `approved`。模型不得自动批准、认定官方或解决冲突。
- 默认有效期：公告 7 天、动态办事信息 30 天、政策 90 天、稳定通识 180 天；到期退出有效检索但保留历史。
- 来源白名单建议只导出 Git diff；实际等级变更必须修改 `config/source_trust.yaml`，经测试和 Git 审查后部署。
- `approved` 是实际持久状态；发布 worker 领取关联任务后才转为 `pending_publish`。发布任务记录具体条目，失败只回写本任务目标。完成任务保留 7 天、死信保留 90 天，入队内容哈希墓碑和审核审计长期保留。

### 校园工具申请与审核

- 官方 `config/links.yaml` 与社区校园工具严格分开；社区工具不得标为官方配置，也不进入 LangGraph 工具注册表。
- 匿名可读取当前 production 已上架目录；Demo 读取 demo 目录。只有 Demo/CAS 登录身份可提交，申请人学号由服务端 principal 绑定。
- 申请字段为名称、公开 HTTPS URL、受控分类和可选说明。URL 校验拒绝 userinfo、敏感凭证参数、回环/私网/云元数据目标；展示外链使用 `noopener noreferrer`。
- `campus_tool_applications -> campus_tools -> user_notifications` 与 `campus_tool_audit` 使用审核库 SQLite 事务。批准同时上架并通知；驳回/下架必须填写原因并通知。
- 管理 API 复用 `require_reviewer(_mutation)`、CSRF 与 Origin 校验；namespace 只从 principal 推导。写操作使用 `expected_version` 乐观锁和 `X-Request-ID` 幂等边界，重复编号不得跨对象复用。
- `/admin` 是独立管理入口，默认工具审核；`/admin/knowledge` 为知识审核；旧 `/review` 只作兼容重定向。

### Generation 发布约束

批准内容构建新的不可变 Chroma/BM25 generation。两边写入与校验都成功后，`review.db` 才原子切换 active 指针；部分失败不得改变当前检索结果。worker 领取前合并同 namespace 的 queued 发布任务；Chroma embedding 按“模型身份 + 内容哈希”持久复用，仍完整构建不可变 generation。只保留 active、previous 和 7 天清理窗内的孤儿版本。

回滚 API `POST /api/v1/admin/generations/rollback` 只切换到上一完整 generation。切换前同时验证 manifest、BM25 文件、Chroma collection 名称、generation 元数据、文档数以及 `(document_id, content_hash)` 指纹；任何失败返回 `GENERATION_INTEGRITY_INVALID` 并保持 active 指针不变。

运行与迁移步骤见 `docs/Web部署与数据迁移.md`。

### 2026-09-03 增补（另侧提交 + 本机实测同步）

- **新工具（另侧 7aa21ca 已注册）**：`search_all_lessons`（全校开课检索，客户端关键词过滤；tool count 口径 30，registry 实测 29 键——`_TOOL_LIST` 未同步项另侧待修）；`query_exam` 主源已切换为**教务个人考试安排**（jw `/for-std/exam-arrange/info/{dataId}`，含考场/校区；catalog 公共考试列表降为兜底）；`get_current_teach_week` 教学周校准（CAS 用户，30min TTL）。
- **官方站点直采（本机 2026-09-03）**：`scripts/collect_official_pages.py`（SOURCES 配置驱动，teach 教务 RSS `/category/notice/feed` 起步）+ `deploy/server/official_collect_loop.sh`（每日 05:45）→ 经"采集→审核→发布"管线进发布库（级别 official_primary）；闭环验证：2 条"一〇七杯"通知 active、检索命中。
- **发布知识检索说明**：`ApprovedKnowledgeRetriever` 为 BM25 词法（`_BuiltinBM25` + CJK 分词），发布 chroma 向量仅作产物备存（当前 gen-3CpW 60 条已对齐）——未启用语义混合检索。


## 多轮上下文与查询改写（2026-09-29）

**历史策略**：web 层注入**最近 12 条消息（约 6 轮）**（`xiaowo_web/chat/manager.py` → `conversation["messages"][-12:]`），
经 `QaRunRequest.chat_history` 进入 QA 图；**无摘要**，超长会话只保留最近窗口（远指代会失效，属已知边界）。

**意图体系**：18 类（`agents/qa/intents.py`，单一事实来源），新增 `世界知识` / `课程对比` / `关于小蜗`；
`知识问答` 示例扩到 18 条（补食堂/图书馆/校车/宿舍/医疗/校园卡/校史/校长/合作/赛事）。
**域外判据**：最高相似度 < 0.35 且句中无校园词 → 判 `世界知识`（走世界知识通道 + 「非联网核实」免责），
不再硬塞校内意图（实测真实 119 条问题：低置信度 20.2% → 0.8%）。

**工具桶**：`_BUCKET_TOOLS` 三桶（personal / course / general），`_INTENT_BUCKET` 显式映射；
**合并上限 3**（此前 2）以覆盖跨桶复合问法；`活动推荐` → `general`（其工具 `query_activities` 本就在 `_ALWAYS_TOOLS`）。

**multi_intent 信号**：top1 与 top2 分差 < 0.05 且不同桶 → 工具提示里告知 think「本轮可能是多意图」，
允许同一轮并行多个独立工具（不改硬路由）。

**查询改写（`agents/qa/rewrite.py`）**
- **触发**：有历史 **且**（问句 ≤8 字 或 含指代词/追问词：它/那门/这个/上面/刚才/继续/怎么样…）；其余零开销
- **关思考**：用 `create_llm()`（默认 `extra_body.thinking.type=disabled`），`max_tokens` 很小
- **并行**：守护线程与分类/检索同时跑，`join(timeout=剩余预算)`；默认预算 **3s**（`XIAOWO_REWRITE_TIMEOUT`）
- **回退**：超时/异常/输出异常 → 原问句（fail-open），并记 `rewrite_fallback=True`
- **采纳**：改写成功即用改写问句**本地重分类**（~20ms，不再调 LLM），意图与工具候选随之更新
- **遥测**：`web_chat_runs.rewritten_query / rewrite_ms / rewrite_fallback`（question 与 rewritten_query 均经 FieldCipher 加密）
- **实测**：热态改写 **0.55s**；冷启动首调约 6s（池未热时会超时回退，不影响延迟）
- **开关**：`XIAOWO_REWRITE_ENABLED=0` 一键关闭

### 教师名清洗（2026-09-29）

`utils/teacher_name.py` 统一处理评课社区教师字段的两类噪声：

| 噪声 | 例子 | 清洗后 |
|---|---|---|
| 合教（一行多名字） | `刘世勇, 何卫东` / `王官武、俞书宏、邓兆祥` | 拆成多个姓名 |
| 括号碎片（抓取残留） | `I）（刘国柱` / `英）（严以京` / `李四(合教)` / `（张三）` | `刘国柱` / `严以京` / `李四` / `张三` |
| 噪声词 | `等` / `合教` / `待定` | 丢弃（`待定` 整条丢弃，不回退） |
| 外教名 | `Li Ming` | 整段保留（不被"取最长单词"截断成 `Ming`） |

- 算法：先按分隔符与括号切段，再在每段取最长中文段（姓名 2–6 字），并列时保留靠前的；去重保序
- 接入：`tools/lesson_local.py`（本地全校开课查询的教师字段）、`tools/advisor_tools._norm_teacher`（`analyze_teacher` / `compare_courses` 的合教拆分；清洗为空时保留原值，绝不丢 token）
- 实测：`course_data.db::teachers` 共 **2982** 条，含括号/字母/逗号的 **1419** 条 → 清洗后 **100% 规范（0 残留）**

> 统一身份认证的半自动登录与会话托管（方案 B）见 `docs/统一认证与会话托管_方案B_20261023.md`。

### Android 移动会话（2026-10-24）

**2026-11-10 行为更新**：学校账号密码可由用户主动勾选后在本机独立 Keystore 加密保存，后端确认同一真实学号后才落盘。原生只向精确学校 HTTPS 登录顶层页填表，一次失效最多自动尝试一次，验证码由本人完成；普通关闭保留，设置可单独忘记，明确退出/切号清除密码、学校 profile 与个人缓存。后端仍只接收既有允许名单中的学校 Cookie，不接收密码，PKCE/会话校验接口不变。设备 access/refresh 与学校连接分离，网络错误和 503 不触发自动填表。[完整约定与验收](school-autofill-2026-11-10/README.md)。以下早期版本关于“仅人工输入”和“每次关闭删除 profile”的描述已被本段及 2026-11-05 的保留规则取代。

`mobile/` 以 Capacitor 复用现有 React 与问答/工具 API，不修改工具的查询或回答决策。移动认证默认关闭；启用后新增 `/auth/mobile/bootstrap`、`authorize`、`exchange`，以精确 App Origin、PKCE 单次 code 与短随机 Bearer 隔离浏览器 Cookie 会话。学校登录采用其自定义 SSO + jw service，密码和短信均在学校页面人工输入，不以本应用作为 CAS callback。

Android 1.3.17 起，应用更新由原生桥访问官网静态版本清单与安装包。版本检查使用无账号凭据的 HTTPS 请求，覆盖安装由系统安装器处理。见[移动端说明](../mobile/README.md)。

后端将必要学校 Cookie 和身份加密保存在独立移动会话库；原生 Keystore 只保护小蜗令牌。`GET /auth/session` 返回验证身份，已确认学校过期返回401，暂时网络故障返回503以保留重试机会；DELETE 教务连接或 logout 撤销 token 并终止所属运行。SSE 使用 Authorization 请求头，令牌不放在 URL。无效移动 Bearer 不回退到可能并存的浏览器 Cookie。

2026-10-28 调整：新发放学校登录令牌默认30天绝对有效期（配置60–2592000秒），匿名最多12小时；不自动续期，不改旧记录期限，不延长学校 Cookie 本身的有效期。客户端 ready 复用控制器刚验证的 session，只补取公共配置；显式重试仍重新验证。App 与学校登录窗口支持截图。

已验证学号绑定请求级教务客户端，经过问答执行线程与并行工具线程分别克隆，ServiceContainer 优先采用当前请求客户端，避免串号。系统 WebView 临时 Cookie 落盘由用户明确接受，成功/取消/退出/下次启动执行清理；Android 设备残留检查属于发布验收，不以模拟测试替代。详见 `mobile/README.md` 与 `mobile/PRIVACY.md`。
# 2026-10-27 工具数据来源修订

- `find_empty_room` 为上游故障、未知位置、缺少占用数据和格式异常返回明确的 `error_code`。六类占用中可定位到房间的时间异常按房间隔离。独立的 `parse_classroom_time_range` 支持裸日期总览和相对时段，精确时钟需要同一天的完整起止时间。单时钟、跨天、多段或无效日期返回 `INVALID_TIME_RANGE`。楼名及教室号可按官方目录归一化匹配，显式楼名与教室号冲突时提示所属楼栋。
- `get_semester_list`：上游失败返回空学期列表和空 `current_semester`；`configured_semester` 仅为本地配置参考，不是学校确认的当前学期。
- `query_activities`：缓存命中仍保留原快照时间和降级原因，不标为实时。
- `search_all_lessons`：按布尔属性读取 `CASClient.is_logged_in`，避免有效会话分支出现类型错误。

实际连通性、部署和验收边界见 [2026-10-27 检查报告](tool-data-connectivity-2026-10-27.md)。

## 2026-10-28 真实来源与缓存边界

- Catalog 校外查询通过当前学校会话的正规 SSO；Young 正常 SSO 后核验本人用户名，短 token 仅留当前客户端内存。每次网络和缓存访问都检查授权，匿名不能借用他人会话。
- 个人学期来自 JW 唯一 current 标记；课表/选课正确解析真实包装，考试使用布尔登录属性，个人方案拒绝编号 0 和空壳。真实 CAS 与 demo 来源互斥。
- 全校开课返回 `total`、`matched_at_least`、`truncated`；四字段关键词筛选合并去重，不能把一页说成全量。
- 共享答案 `policy_version=2` 仅由通过安全检查的 runner 写入；旧行 0/1 保留但不复用。仅匿名且无历史、无身份信息的独立公开 FAQ 可缓存；所有已登录请求都旁路，因为回答阶段会接收个人档案。个人、实时查询及带历史追问旁路，发布哈希失效语义保持。
- 选课冲突/压力、日/周视图与日程冲突使用当前学期课表，保留手动日程，不将历史导入课程作为当前课表。课程时间缺失时不宣称完整无冲突或空闲；学期外仅标为已有日历记录。
- 课程检索摘要保留非空缓存条目，分页摘要保留截断口径；周摘要保留缺失时间的限制，正文不能与数据卡相反。
- 真实读取数量、公网 API / SSE、补充修复与部署记录见 [修复验收报告](tool-repair-release-2026-10-28.md)。


## 2026-10-28 用户决定：暂停公开联网检索

新服务器关闭 `XIAOWO_WEB_SEARCH_ENABLED`、`XIAOWO_INGESTION_WORKER_ENABLED`、`XIAOWO_WECHAT_ENABLED`、`XIAOWO_SHADOW_COMPARE`，停止两个 Crawl4AI 容器并设为不自动重启。普通问答仍走本地知识和校内工具，强制 web 明确返回未启用。公网配置与健康、移动 SSE 已验证；不改源码或 APK。原 .env 仅在服务器私有备份，详见 [暂停记录](联网功能暂停_2026-10-28.md)。此前抓取验收计划不再继续。

## 2026-10-28 Young 本人接口与客户端缓存

`GET /api/v1/academic/young` 只允许真实 CAS principal，当前请求学校客户端的学号和 Young profile.username 均须匹配。响应仅含本人五育学时/成绩、标签和待参与活动的白名单 DTO，附来源、分区状态、更新时间和完整性；不调用未隔离的管理列表，也不回退全局 token/个人 snapshot。Young 认证失败独立返回 409，不把有效的 App bearer 当作失效。

App 登录验证后预取学业与 Young，成功项分别缓存，失败不能覆盖旧成功数据或冒充空列表；Android 独立 Keystore 加密持久化，单账号最多1MiB/资源最多7天，网页只保留内存。退出/换号/认证失效清理，迟到请求不能恢复旧缓存。缓存不替代认证。详见 [设计](superpowers/specs/2026-10-28-personal-cache-young.md)。

2026-11-17 客户端展示更新（本地未发布）：活动页可见时按原缓存策略读取本人概览，无需展开；扇面显示学时、柱条显示评分，兴趣标签与公开活动分类连续排列。DTO、缓存期限及刷新权限不变，分类仍仅按学校 `module` 字段。

## 2026-10-29 学业课表与强刷修复

课表以 `/for-std/course-table/semester/{semester}/print-data/{ownDataId}` 的全学期 `activities` 为精确排课源；`get-data` 提供课程摘要和官方日期映射。`/ws/semester/get/{semester}` 提供学期起止与周日起算配置。同教学班、星期、精确周集合、时刻/节次、地点完全一致才合并共课教师；不同安排不合并。缺少结构化响应时明确标注摘要限制。

`GET /academic/{overview,courses,schedule,program,young}?refresh=true` 绕过本次请求开始之前的正常缓存，复用并发读取；学校失败时保留旧数据、原始抓取时间和 stale 状态，清除缓存会取消在途同步。普通请求仍按有效期复用。详见 [验收与部署记录](academic-fix-release-2026-10-29.md)。

2026-11-17 本地展示补充：正常来源/更新时间改为轻量辅助文字，服务目录采用手机两列常用入口和可展开分组；无可用排课时间的课程显示可能为 MOOC/实践课的提醒，按最新反馈移除原始排课详情入口，仅保留课程提醒。连接异常红字悬浮提示保持原样，API 与业务规则不变。详见 [界面调整记录](界面调整记录.md)。

2026-11-17 本地滚动体验：学业与服务的标题、标签/搜索/筛选随内容统一滚动，应用顶栏与底部导航保持固定；活动页结构不变，数据契约不变。详见 [界面调整记录](界面调整记录.md)。
