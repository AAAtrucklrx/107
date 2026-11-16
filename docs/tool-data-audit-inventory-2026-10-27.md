# 工具数据连通性审查清单（2026-10-27）

> 历史基线：本表记录修复前的数据源和探测方式。10 月 28 日已修复 Catalog/Young 正常 SSO、JW 当前学期、个人方案和日程来源；当前行为和逐项实测以 [修复验收报告](tool-repair-release-2026-10-28.md) 为准。

本清单依据 `agents/tool_registry.py`、工具实现和 QA 调用边界静态整理，共 31 个内置工具。**表内“可探测”表示允许怎样验收，不代表已经在线验证成功。** 下述全校开课属性调用、活动快照缓存来源、学期降级及空教室异常处理已最小修复并部署到新服务器；实际运行结果与验证范围见主审查报告。

## 判定口径

- `LIVE`：数据源实际请求成功，格式、目标日期/学期和数据字段正确。空列表需要进一步区分“真实无记录”与查询条件/权限错误。
- `LOCAL`：本地公开课程、评课、通用方案或 FAQ 读取正常；不等于该外部站点实时连接正常。
- `CACHED`：个人缓存、活动快照、5 分钟接口缓存或语义答案缓存；必须说明来源和时间，不能作为实时连通证明。
- `LOCKED`：未登录或身份不匹配时按预期拒绝；是权限检查通过，不是个人数据读取通过。
- `UNAVAILABLE`：上游失败、数据结构异常、无可用源或程序异常。
- `SKIPPED_WRITE`：写日程、导入课表等操作只做隔离测试，不修改真实用户数据。

`agents/qa/nodes.py` 的工具 `status=done` 和“已获取结果”动作目前只说明函数未抛异常。返回体中的 `error`、`source=locked/fallback/stale_cache/unavailable` 仍可能表示不可用。`scripts/probe_tools.py` 会把部分这些返回归为 `EMPTY` 并以 0 结束，因此不能用其退出码判定全功能健康，而且该脚本使用真实演示学号并会调用日程写入工具，本次不运行全量脚本。

## 31 项来源、权限与安全探测输入

“本人”均指 App 认证上下文提供的当前用户，不允许填入他人学号。匿名测试不得借用演示身份的历史真实缓存。

| # | 工具 | 数据源与权限 | 安全探测参数 / 应检查的结果 |
|---|---|---|---|
| 1 | `search_faq` | `ServiceContainer.faq_store`；本地 Chroma FAQ + BM25；向量查询可能调用配置的 embedding API；公开 | `{"query":"学生证怎么补办"}`；检查 `found/results/top_score/error`、来源；不能用空字符串通过参数校验代替检索验收 |
| 2 | `get_faq_categories` | 同一 FAQ store；公开、本地 | `{}`；非空分类列表说明 store 可读；`[]` 也可能是未初始化，不应直接算通过 |
| 3 | `query_schedule` | 本人 jw 课表 → 当前学期本地缓存/合成演示夹具；成功实时请求会同步个人课程到业务库 | 真实用户只通过其 App 发起；检查 `source=real/course_cache/demo_fixture/stale_cache/locked`、`semester`；隔离脚本不借真实学号直调 |
| 4 | `query_daily_schedule` | 校历 + 本人 jw 课表 → 当前学期缓存；会受学期配置和教学周影响 | 本人 `{"date":"2026-10-27"}`；区分 `real/calendar/config_error/locked`，校历休假返回空课不等于 API 可用 |
| 5 | `find_empty_room` | 公开 Catalog 当日全校占用；无需个人登录，无可用数据时返回空降级 | `{"building":"三教","time_desc":"2026-10-27下午"}`；检查 `source/date/total_rooms/occupied_rooms/count` 和上游占用数组，而非只看 `count=0` |
| 6 | `query_grade` | 本人 jw 成绩 → 本人本地成绩；实时成功会同步业务库 | 本人 `{}`，不外发/输出成绩正文；检查来源及数量；匿名应 `locked` |
| 7 | `calc_gpa` | 本人 jw 成绩/汇总 → 本人本地成绩计算；实时拉取链可能同步缓存 | 本人 `{}`；检查 `source/total_credits/details`；0 GPA 与无成绩须区分 |
| 8 | `query_exam` | 本人 jw 考试优先；Catalog 公开考试 + 本人课程过滤兜底；登录必需 | 本人 `{}`；检查 `jw_personal/real/fallback/locked`；“暂无考试”不代表教务连接失败，也不能掩盖上游失败 |
| 9 | `search_all_lessons` | 登录后 jw 全校教学班 + Catalog 当前学期；无在线会话的允许身份可读本地开课历史 | 本人 `{"keyword":"数学分析"}`；检查 `jw_lesson_search` 与本地历史来源；布尔属性调用问题已修复并部署，见下 |
| 10 | `search_courses` | Catalog 公开课程搜索 → `xiaowo.db.courses` + `course_data.db.courses` | `{"keyword":"数学分析","limit":3}`；检查 `source=real/fallback` 和课程数组；有本地课程不代表 Catalog 正常 |
| 11 | `get_semester_list` | Catalog 学期列表；失败返回空列表，本地配置单列 `configured_semester` | `{}`；检查 `source`、实时当前学期；配置参考不应作为学校当前学期的成功证据 |
| 12 | `query_course_selection` | 本人 jw 选课结果 → 当前学期缓存 | 本人 `{}`；检查 `real/course_cache/demo_fixture/stale_cache/locked` 和学期 |
| 13 | `query_program` | 本人 jw 培养方案模块 → 本地方案要求；必须本人 | 本人 `{}` 或有效 `module_id`；检查 `source/modules/count`，避免把通用要求表描述成个人方案 |
| 14 | `collect_preferences` | 当前 `session_ctx` 分桶的内存画像；不请求外部数据；公开 | `{}`；仅检查 `status/collected_fields/remaining_fields` 数量，不输出已有个人画像 |
| 15 | `recommend_courses` | 本地评课/课程/通用方案 + 上层可注入本人已修/个人树；非 LLM 生成数据 | 匿名 `{"keywords":["数学分析"],"max_results":3}` 或明确通识范围；检查 recommendations、`program_context`、limitations、匹配范围，不将推荐等同实时开课 |
| 16 | `compare_courses` | 本地评课库课程、教师、学期和代表性评论；公开 | `{"course_a":"量子物理","course_b":"电磁学"}`；检查两个课程结果、`error`；不需请求评课社区网站 |
| 17 | `analyze_teacher` | 本地评课库课程/教师/评论；公开 | `{"course":"计算系统概论A"}`；检查教师数/课程数及 `error`；不必记录评论正文 |
| 18 | `get_course_reviews` | 本地评课库；公开，评论可带社区来源 URL | `{"course_name":"量子物理","limit":3}`；检查 `reviews/count/rate_count/community_url`；无课程和无评论分开判断 |
| 19 | `get_my_program` | 传入个人树优先，否则本地通用方案；匿名可查询明确指定专业年级 | 匿名 `{"major":"计算机科学与技术","grade":"2025"}`；检查 `source=personal/generic/unavailable`、`personal`、`fallback_from_personal`、课程数 |
| 20 | `get_program_progress` | 上述方案 + 上层传入本人已修；匿名可检查通用方案计算结构，但不能声称本人进度 | 匿名只传专业年级；应 `taken_courses_known=false`，0 进度只是未知占位；个人验收必须经本人会话 |
| 21 | `plan_semester` | 本地通用方案或传入个人树，纯计算 | `{"major":"计算机科学与技术","grade":"2025","year_index":2}`；检查 terms、source、target_term；无匹配年级须说明 |
| 22 | `compare_programs` | 两个本地通用培养方案，不读取个人已修 | `{"major_a":"计算机科学与技术","major_b":"物理学","grade":"2025"}`；检查 a/b/shared/only_b，`personal_data_used=false` |
| 23 | `add_event` | 写本人 `xiaowo.db.events`，并读冲突 | `SKIPPED_WRITE`；仅在临时数据库/专用测试身份跑增删验证，不调用真实学生参数 |
| 24 | `get_day_view` | 本人本地 events；日程工具自身不联网，身份由 QA 层注入 | 本人 `{"date_str":"2026-10-27"}`；0 条可以是真实没有日程；不输出事件标题/地点 |
| 25 | `get_week_view` | 本人本地 events + 按教学周过滤的课程缓存 | 本人 `{"start_date":"2026-10-26"}`；检查 daily/total_events；不意味着实时 jw 成功 |
| 26 | `check_conflict` | 本人本地 events 的时间重叠计算 | 本人传起止 ISO 时间；仅摘要 `has_conflict`/数量；没有匹配事件不等于课表无冲突 |
| 27 | `import_schedule` | 读取课程并删除/重建本人 `source=schedule_import` 的事件 | `SKIPPED_WRITE`；只在临时数据库验证。不可用探针往真实日程导课表 |
| 28 | `check_course_conflict` | 登录后读取本人 student_courses 全部缓存，并解析周次/节次 | 本人 `{}`；当前仅 `source=fallback`；检查 `time_incomplete/missing`，课程表缓存可能含非当前学期 |
| 29 | `evaluate_selection_pressure` | 同一已选课缓存，模拟加退课、只读计算，不执行学校选课 | 本人 `{}`；检查 current/after_add_drop/adds_pending/source；30 学分是参考上限，不是个人教务实时上限 |
| 30 | `render_link` | `config/links.yaml`，进程缓存；无需联网/登录 | `{"scene":"退课"}`；检查 `found/url/source/third_party`；返回链接不是该页面实时可达的证据 |
| 31 | `query_activities` | 青春科大数据接口需服务端 `YOUNG_TOKEN`；失败降级本地公开活动快照；本人登录时另叠加课表/活动画像排序 | 匿名 `{"limit":3}` 再重复一次；检查 `source/fetched_at/count/total_enrolment/error`，同时核查报名/举办时间；不要输出个人快照字段或 token |

## 关键边界与静态发现

1. **已修复并部署：全校开课的真实登录分支报类型错误。** `course_tools.search_all_lessons` 原使用 `cas.is_logged_in()`；`CASClient.is_logged_in` 是 `@property` 布尔值，且该调用位于其 `try` 之前。已改为读取属性。这与其它工具的教务读取独立，课表成功不能证明全校开课成功。
2. **已修复并部署：活动快照在第二次调用冒充实时数据。** `_fetch_enrolment_cached` 原在降级后清空 `err`，缓存命中时也固定返回 `None`；`query_activities` 因而标“实时数据”。现保存并复用降级原因及原快照时间；TTL 后实时恢复会正常清除降级标记。
3. **已修复并部署：学期列表的 fallback 是旧值。** 原 `get_semester_list` 硬编码 `2025-2026学年第二学期` 为当前学期。现上游不可用时返回空学期结果，本地配置单列 `configured_semester` 并明确未经学校实时确认。
4. **空教室覆盖范围并非教室全量名录。** 现实现从当日占用记录里收集出现过的教室，再减去查询时段占用教室。整天没有任何占用记录的房间不会纳入；`total_rooms=0` 也可能代表上游结构变更/无覆盖，不能直接下结论“全楼无空教室”。
5. **个人查询不都是纯读取。** `query_schedule/query_grade/calc_gpa` 等可能同步缓存；活动个性化可能读取/更新画像。只读审查应优先匿名公开工具和数据库 `mode=ro` 聚合查询；个人工具由真实 App 会话验收，不伪造学号直调。
6. **QA 参数绑定有遗漏需单独确认。** `search_all_lessons` 不在 `nodes._PERSONAL_TOOLS`，而多数本人工具会被 act 层以当前认证学号覆盖。工具内部 `_is_locked` 通常限制本人，但演示学号有历史例外；不能以传演示学号方式验证匿名全校开课。

## 建议服务器只读探测顺序

1. 公网 HTTPS health/auth/SSE 和匿名个人 API 拒绝，确认客户端到后端的通路。
2. 从服务器对 Catalog 的 timetable、semester/list、course/search 分别一次请求，只记录 HTTP、内容类型、JSON 结构与条数。不要记录 Cookie/请求凭证。
3. SQLite `file:/...?...mode=ro` 检查公开课程、评论、教师、通用方案、方案课程表行数和最新年级；再调用对应本地工具各一次。不要初始化真实业务库或导入种子。
4. 青春科大匿名活动工具连续两次；检查快照文件仅 `fetched_at/enrolment` 数量及日期范围，不读取/输出里面的个人档案。令牌只在原服务端正常请求中使用。
5. FAQ 通过实际 API 请求公开问题，确保 embedding/BM25 和已发布知识来源可用；另检查实际 store 分类。不要启动 `init_check` 对在线索引重建。
6. 个人工具分为“未登录正确拒绝”和“本人登录读取成功”两项验收。全校开课、成绩、考试、个人培养方案、选课、日程不能只靠一次课表成功推断全部通过。
7. 日程写入/导入和过期会话处理使用临时数据库做自动回归，真实数据保持不变。

## 两项修复的隔离回归

新增 `tests/web/test_tool_source_regressions.py`：真实 `CASClient` 布尔属性的全校开课路径、首次/再次活动快照来源、实时活动缓存来源、TTL 后恢复实时、TTL 后降级快照。替换的仅是外部请求和时间；不使用真实账号、Cookie 或业务库。

修复前新测试为 **3 failed / 2 passed**，失败分别对应属性调用异常及两种缓存误标路径；修复后与活动条数/时间窗套件合跑 **32 passed**。全量验证与生产探测结果见主审查报告。

本清单最初为静态审查；本轮实际部署、本人有效会话的只读诊断及数据来源结果见主审查报告。没有运行有写入副作用的全工具探针，也没有输出个人学业正文。
