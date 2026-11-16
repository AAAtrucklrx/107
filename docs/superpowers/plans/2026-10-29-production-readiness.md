# 小蛙助手正式启用 Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** 修复第二课堂工具链路，并形成缓存可见、登录稳定、数据留存明确的正式服务。

**Architecture:** 保留React/Capacitor/FastAPI/LangGraph。统一业务路由和类型化工具结果，复用Young个人服务；分离App身份、学校连接、客户端缓存，逐批迁移生产配置及个人数据存储。

**Tech Stack:** 现有Python、TypeScript、Android Java、SQLite、Android Keystore，不新增独立业务后端。

**Spec:** `../specs/2026-10-29-production-readiness-design.md`，含核查证据和推荐默认值。用户已于2026-10-29明确授权完整实施；进度与验收见SDD ledger及发布记录。

## Global Constraints

- 仅新服务器150.158.32.37；不操作旧服务器，不自动提交Git。
- 不读取或导出其他用户私人记录；测试使用合成数据；真实学校测试仅验证获授权账号。
- 不伪造UA/风控、不自动短信、不假设学校支持我们的CAS回调；保留HTTPS。
- 不把同账号服务断连误当换号；不把离线缓存当服务器权限。
- 新期限是方案默认值，不批量无条件延长当前token、不静默恢复已撤销凭据。
- 不整体重写QA/课程推荐；沿用用户已定课程推荐边界，不恢复force_calls。
- 不删除旧库直到消费者迁移、校验和受限备份完成；退出不冒充全量数据删除。

## Review Focus

- 活动分类正确但图分支覆盖，或问候/“报名”抢走真实意图：任务1端到端覆盖。
- 成功0条、Young待参与部分分页失败、未知学时不能变假数据或公开搜索：任务1覆盖。
- 旧账号/旧连接/旧刷新晚到，令牌轮换与退出并发：任务3、4隔离测试。
- 学校过期、App过期、网络超时必须呈现不同状态：任务4覆盖。
- production切换后真实管理员失联或旧demo残留；加密主表却漏WAL/事件/备份：任务2、3覆盖。

## Task 1 — 第二课堂领域路由与本人问答

**Files:** 修改`agents/qa/{intents,nodes,state,graph}.py`、`agents/tool_registry.py`、`tools/activity_tools.py`、`services/activity_profile.py`、`xiaowo_web/chat/{runner,privacy,cache_policy}.py`、`xiaowo_web/evidence/{runner,privacy}.py`；复用`xiaowo_web/academic/young.py`与`services/young_session.py`。新增`tests/web/test_young_qa_routing.py`及`test_tool_outcomes.py`。

**Interfaces:** `get_my_young_overview()`与`get_my_young_pending()`只使用当前请求身份；复用本人DTO，禁止调用者传别人的学号。工具结果增`outcome/source/fetched_at/complete/retryable`；旧卡片数据字段保持兼容。scope分`account/public`，不得只按工具名推断全部结果都公开。

- [x] 写失败用例：规范中的8组样例；额外加入“你好，查课表”“我已报名的活动”“推荐活动并解释学分规则”。断言实际工具名、参数、结果终态、公开search次数。
- [x] 验证当前world分支、报名粗匹配、缺活动fallback、空列表fallback用例失败；使用替身避免真实联网。
- [x] 让领域判断早于世界知识；细分活动子任务与提示，解析明确日期/五育模块；入口和政策走对应工具。只有纯问候走问候模板。
- [x] 注册两项个人Young工具；推荐画像读取当前账号服务；缺画像仅降低个性化，不用样本补全。待参与不能冒称全历史，缺规则要求不能计算差额。
- [x] runner按outcome结束或重试；只有公共未回答子问题联网；客户端显示成功空结果与失败的不同文案；本地部分答案不得被联网覆盖。
- [x] 最终bundle保留分类、选工具、结果、fallback原因及阶段耗时；不记录原始私人内容。
- [x] 运行上述新测试及`test_activity_window.py`、`test_activity_limit.py`、`test_young_client.py`、`test_young_session.py`、`test_young_personal.py`，命令使用`.venv-local/bin/python -m pytest tests/web -q`；通过时报告本次新鲜计数。

## Task 2 — 生产认证与演示隔离

**Files:** `xiaowo_web/settings.py`、`auth/{models,mobile,service}.py`、`api/dependencies.py`、`api/routers/{auth,system}.py`、`main.py`、前端认证能力类型及登录入口；新增`tests/web/test_production_school_auth.py`。

**Interfaces:** public config显式区分学校SSO连接能力与旧CAS回调；principal权限继续来自服务器已验证身份。production允许匿名基础会话+移动SSO，并单独验证真实管理员白名单。

- [x] 失败用例：production真实SSO正常、匿名学校登录能力可见、demo API不可用、无demo种子、真实管理员可进、普通账号不可进；demo与cas使用同学号也不共享权限/清理范围。
- [x] 将旧CAS模式约束拆为对应认证方式约束；修复浏览器SSO管理员集合判断；保持旧APK接口兼容。
- [x] production启用真实身份时，缺data_key/session_secret或对应移动/浏览器托管密钥必须启动失败，用途分离仍校验；测试不能通过anonymous基础模式绕过校验，禁止FieldCipher的plain降级。
- [ ] 准备生产配置变更与回滚文件；迁移后按auth_mode吊销demo会话，保留正常真实会话；由已验证真实管理员验收后再切线上production。
- [x] 分别检查production知识与校园工具空间；公开有效知识可按正常审核发布链迁移，禁止把demo样例直接提升为正式数据。readiness不能因只有demo索引可用就通过正式内容验收。
- [ ] 运行认证/能力测试；检查HTTP API、SSE、匿名问答、手机登录和管理员功能。

## Task 3 — 同步去重与服务器数据生命周期

**Files:** `xiaowo_web/academic/service.py`、`tools/course_tools.py`、`services/activity_profile.py`、`database`中个人数据访问层、`xiaowo_web/storage/{web_store,cipher}.py`、`main.py`；新建账号资源缓存模块和一次性可重入迁移脚本；同步隐私说明。

**Interfaces:** 资源缓存键必须含账号、学校连接代次、资源/学期，密文包含owner/source/fetched_at/expires_at。服务端个人数据硬TTL24小时，同步按资源新鲜度；同一次刷新至多1次课表聚合、1次成绩聚合，多个视图共用。

- [x] 合成A/B账号，断言同步计数、无跨账号命中、连接换代失效、部分失败保留旧成功值、并发single-flight；学校真实调用不作为日常单测。
- [x] 明确所有student_*消费者，再迁移到加密TTL数据访问层；公共课程目录、主动创建的日程不混入学业缓存删除。
- [x] 加密事件payload、标题与敏感metadata；保持流式游标/历史读取兼容。增加定时prune，SSE1小时、历史90天，并覆盖停机重启清理。
- [x] 默认停止自动“asked”兴趣记录；显式偏好可清除；迁移旧行为数据时应用明确期限。
- [x] 移除问句/身份日志；实现本机缓存、服务器个人缓存、历史删除各自独立入口/语义。
- [x] 删除使用资源/历史代次，取消相关在途任务；合成测试“先请求→删除→旧结果晚到”不得重新落库。历史删除覆盖对应在线run/SSE/遥测/标题/metadata，不只删除messages。
- [x] 迁移dry-run只输出表名/数量/版本；备份受限，迁移可重入；验证合成标记不出现在DB/WAL/日志明文。备份保留日7/周4，先核实新服务器实际任务与已有备份，不能仅改旧脚本就宣称完成。
- [x] 回归课程冲突、选课建议、日程、方案进度，确认没有因移除旧业务表读取而损坏功能。

## Task 4 — App长期会话与本机缓存优先

**Files:** `auth/mobile.py`、`api/routers/{mobile_auth,auth}.py`、`services/{jw_session,young_session}.py`、`mobile/src/login/{controller,personal-data}.ts`、`frontend/src/session/SessionProvider.tsx`、`frontend/src/data/personalCache.ts`、Android`TokenVault/PersonalDataVault`及各端测试。

**Interfaces:** session payload新增独立App身份和`connections.jw/young`状态；`POST /auth/mobile/refresh`轮换设备refresh，access最长12h、refresh不活跃30d/绝对90d。Keystore保护凭据与绑定账号的本机描述；旧APK保持原接口，新增能力通过版本识别。

- [x] 虚拟时间与并发测试：access到期、refresh到期、重复刷新、刷新重放、设备撤销、学校失效、503、学校Cookie轮换、退出晚到响应；重放或撤销不得复活会话。
- [x] access+refresh以一个Keystore保护的版本记录原子保存；覆盖服务端轮换成功但响应丢失、保存前杀进程、重启重试。设计受限幂等重试，旧令牌不同请求的重放不得与同次正常恢复混同。
- [x] 旧APK保留原`/auth/session`语义，新增状态契约通过版本能力协商启用；有效旧token经受控验证可一次性升级，已过期/已撤销的不能兑换。测试新旧客户端并存、覆盖升级中断和回滚。
- [x] App会话独立验证；学校失效返回需重连的连接状态；普通网络失败不吊销设备。只对学校正常SSO可续接分支静默重建，短信仍手动。
- [x] 若验证有Cookie轮换，按账号/设备/版本回写必要Cookie密文；否则保留测试与接口，不宣称已延长学校有效期。
- [x] 本机缓存启动先显示，后台验证/同步；刷新建议间隔课表30min、成绩24h、方案7d、Young15min；最多展示保存30d且带时间。退出/换号/明确设备撤销清除，学校断连保留只读。
- [x] 更新Android原生owner/lease约束以支持受保护的已登记账号离线读取，保持代次隔离；不能仅绕过JS校验。
- [ ] 合成浏览器/原生测试通过，打APK后真机验证飞行模式杀进程重开、网络恢复、学校过期、账号切换、退出、截图。无真机时明确标待验，不宣称完成。

## Task 5 — 正式文案与回答限制

**Files:** 可达前端`AppShell/LoginPage/CampusToolsView`、工作区与错误提示，后端`chat/manager.py`、`chat/runner.py`、`agents/qa/nodes.py`、`evidence/{runner,pipeline,gate}.py`，`mobile/PRIVACY.md`和相关文档。

- [x] 建立正常咨询测试：“考试作弊处分如何申诉”“学术抄袭认定标准”“成绩录入错误如何更正”；分别与真实请求作弊/伪造的问句对照。
- [x] 从单词命中拒绝改为任务边界判断；公共常识、单来源参考、关键事实、冲突来源分别输出合适置信度，不伪造确认。
- [x] 只修改当前sidecar使用的门槛；旧百度路径保持独立，修正有效期与发布年混用。网络超时必须结束并保留已有内容。
- [x] 所有可达用户文案统一“小蛙助手”；删除比赛/演示/调试术语。“未发送到互联网”改为“未进行公开网络搜索”，真实数据来源显示准确。
- [x] 来源标签映射为中文；今日弹窗改为不打断聊天的卡片；普通浏览器流程移除脚本/Cookie JSON导入，按端能力提供真实可用的学校登录入口或App引导。
- [x] 视觉沿用奶家口袋；手机/平板/桌面、明暗模式、匿名/真实登录/离线/断连/失败均检查，不为改文案重做布局。
- [x] 更新README、tool-specs、总纲、部署记录、隐私页的实际行为；运营主体/联系渠道等未知信息留明确待填写，不编造。

## 发布与交接

- [x] 每批独立测试、审查、上线冒烟和回滚演练；任务1可先部署后端，不等APK重装。
- [x] 新客户端需任务2–4契约稳定；配置切换先验证旧APK兼容。
- [x] 最终报告分别列已上线、已打包、真机已验、尚待确认，附数据迁移数量和回滚位置，不输出私人记录。
- [x] Git仅在用户明确批准后提交；本轮已授权实施，不含Git提交。

## 2026-10-29 验收进度说明

实现与独立审查已完成，最终后端1360项、前端211项、原生JVM31项通过。APK 1.1.0已生成并验证签名/大小，普通网页构建已恢复。上面包含线上/真机条件的复合项仍保留未勾选，不能把合成测试当真机验收。

部署准备发现此前学校会话已经失效，因此真实管理员与本人Young/课表在线验收需重新手动登录。已核对现有管理员白名单未变，并通过production管理员/普通账号隔离与旧版兼容的合成测试；不为验收创建绕过认证的会话。生产配置切换及剩余检查以发布记录的实际结果为准。

发布记录确认：新服已切生产、迁移完成、HTTP16项及网页24资产校验通过；定时备份已实际执行，15旧备份完成加密清理。剩余未勾选项涉及真人学校登录/管理员和真机测试，不能由离线合成测试替代。
