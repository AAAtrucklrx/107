> 历史快照：2026-11-16 整理前的 README。当前入口见 [README.md](README.md)。以下日期、测试数及环境描述只代表对应历史记录。

> **2026-11-10 · 1.3.12 本机学校自动登录**：[已签名 APK](mobile/artifacts/xiaowa-1.3.12-release.apk) 已保留数据覆盖安装手机。首次主动勾选、登录核验成功后 Keystore 加密保存，学校失效时前台尝试一次；退出/切号清除。包含此前界面连续性与毛玻璃修改。[验证记录](docs/school-autofill-2026-11-10/README.md)。

> **2026-11-10 · 界面连续性调整（源码预览）**：统一玻璃模糊降为6px，主导航与学业标签使用160ms原生画面过渡，保留页面状态；不支持过渡或系统减少动态效果时直接切换。来源与核查合并默认折叠。该轮源码改动已包含在上述1.3.12 APK中。[验收与发布边界](docs/ui-unification-2026-11-10/README.md)。

> **2026-11-07 · 1.3.7 实际移动界面**：直接调整 APK 的 React 源码。活动按五育分支浏览、课程 54px 紧凑行、点课名看排课、点评进入同一问答；保留周课表、个人缓存和原始奶蛙。手机正文 13px，输入 16px。[本次交付与验证](docs/real-mobile-compact-2026-11-07/README.md)。

> **2026-11-05 · 1.3.6 APK 正式域名迁移**：[已签名安装包](mobile/artifacts/xiaowa-1.3.6-release.apk) 内置 API 为 `https://xn--fiqy8y78zk5k.com/api/v1`（中科奶蛙.com）。沿用旧版本签名证书，请直接覆盖安装，不要先卸载。服务器已切换为仅提供 APK 所需 API，公开网页版及其静态资源已下线清理，域名与旧 IP 的手机 API 公网冒烟均通过。旧登录与缓存迁移已有自动测试，尚未做真实学校账号和真机覆盖安装验收。[安装与边界说明](mobile/README.md)；[部署验收记录](docs/apk-domain-release-2026-11-05/README.md)。

> **2026-11-02 APK 优先恢复（1.3.4）**：先显示本机缓存，复用学校恢复结果，个人资源按页同步；未调整既有期限，保留原始奶蛙素材。同签名 debug APK 39.12 MB，真机未复测，用户选择先交付安装包。[安装包与验收状态](docs/school-restore-release-2026-11-02/README.md)。

> **2026-11-01 课程发现（1.3.3）**：水课/轻松/艺术/通识推荐使用全校评课候选，方案规划单独处理；“推荐几门课”先反问需求。卡片默认3门，证据和班级详情展开查看。[交付与验收](docs/recommendation-release-2026-11-01/README.md)。

> **2026-11-01 轻量问答（1.3.2）**：长表格与选课卡默认两条摘要，完整数据进入可筛选详情；正文不重复整张推荐表，明确点评保留充分解释。Android返回先关详情。新排版需覆盖安装APK。[验收与安装包](docs/light-results-release-2026-11-01.md)。

> **2026-11-01 空教室修复**：使用完整官方教室目录与六类占用；全天空档和整段空闲分开，保留真实房名与完整数量，异常占用按房间处理；多楼栋追问与日期/节次解析已修正，查询结果不再被联网覆盖。校内匿名可查，云服务器校外访问仍受学校限制。详见 [修复记录](docs/classroom-fix-2026-11-01/README.md)。

> **2026-10-29 回答链路更新（1.2.5）**：统一有效问句与参数，单课/指定学期不再静默扩大到全量；空教室缺楼栋/时间先澄清；教秘按显式或已验证学院查询公开岗位。最终正文取 `answer.completed.markdown`，数据表默认预览三行、可展开；历史卡片沿用加密存储，追问仅引用有限条目。个人工具失败或旧格式也不向公网发送原问题。百炼意图 embedding 按每批最多10条处理116条示例，health/ready新增无主动探测的 `intent_embedding` 状态。实现与验收见 [本次交付记录](docs/answer-chain-release-2026-10-29.md)。

# 小蛙助手 · 科大校园智能助手

> **2026-10-29：学业接口修复。** 课表使用结构化排课与官方校历，成绩直接读取教务统计，手动刷新贯穿学校接口。见 [记录](docs/academic-fix-release-2026-10-29.md)。

> **2026-10-29：1.2.3 戳肚子原声更新。** 按用户反馈移除合成弹性音，换成奶蛋“安迪”原声，角色仍为奶蛙；保留自动互动与课程点评修复。见 [记录](docs/pet-feedback-course-review-2026-10-29.md)。

> **2026-10-29：1.2.2 互动与课程点评修复。** 戳肚子改短促弹性音，提问/完成/切页有不同动作与声效；课程点评不再被“培养方案”硬路由覆盖。新 APK 与后端修复已交付，见 [验收记录](docs/pet-feedback-course-review-2026-10-29.md)。

> **2026-10-29：奶蛙修复包 1.2.1。** 修复系统与应用动效偏好冲突，静态模式增加“开启动画”入口；保留完整原始帧，5 段原声覆盖更多主动互动。真机静止原因已确认，更新与验收见 [修复记录](docs/floating-naiwa-fix-2026-10-29.md)。

> **2026-10-29：应用内悬浮奶蛙 1.2.0。** 单一可拖动桌宠、完整原版动作与声效、真实问答状态气泡；已取消旧包体上限。APK 和验证边界见 [本版交付记录](docs/floating-naiwa-release-2026-10-29.md)。

> **2026-10-29：正式启用改造已实现，发布状态与验证边界见 [实施记录](docs/production-readiness-release-2026-10-29.md)。** 第二课堂完整路由、加密短缓存、设备长期会话及正式文案；旧更新记录仅供历史追溯。

> **2026-10-28 更新：登录加载反馈、30天 App 登录令牌与截图支持。** 新 APK 可覆盖安装，学校 Cookie 仍加密托管，学校提前失效仍需重登。见 [下载与验收记录](docs/mobile-login-update-2026-10-28.md)。

> **2026-10-28 更新：本人数据缓存与青春科大个人概览已部署。** Android 使用 Keystore 加密缓存，每次登录刷新；浏览器仅内存。新 APK、真实接口结果及真机待验边界见 [验收记录](docs/personal-cache-young-release-2026-10-28.md)。

> **2026-10-28 更新：联网已切换为 DeepSeek 原生搜索 + Node HTTP 抓取。** 新服务器采用回环侧车，关闭公众号/shadow，不自动退回百度/Crawl4AI。个人查询与凭证禁止外发。当前部署、验收和限制见 [Node 联网层交付记录](docs/node-web-sidecar-release-2026-10-28.md)。

> 2026-10-26：已按选定的「奶家口袋」重构手机界面，采用原版奶蛙 / 奶蛋 / 奶鼠，保留科大蓝设置。见 [奶家口袋交付记录与截图](docs/xiaowa-family-pocket.md)。

> 2026-10-26：客户端更名为“小蛙助手”，提供奶蛙黄 / 科大蓝双风格，浅深色独立切换。技术命名与 API 保留兼容。见 [双风格交付与技术选型](docs/xiaowa-styles.md)。
> 面向日常校园使用的独立 AI 助手；不代表学校官方。

小蛙助手是一个面向中国科学技术大学师生的校园智能助手，基于 DeepSeek 官网 LLM（`api.deepseek.com/v1`，`deepseek-v4-flash`，2026-09-04 切换）构建，采用**统一 QA LangGraph** 智能体架构（意图分类 + 混合召回双通道 → LLM 自主决策循环 → 工具执行 → 统一回答），支持知识库问答与教务数据实时查询。

## ✨ 功能

| 模块 | 能力 |
|------|------|
| 📚 智能问答 | 基于 95 篇校园知识库文档（1000 个向量分块）的 RAG 问答（办事、教务、生活、就业、科研与升学），回答可附官方来源网址；平台故障时自动降级 BM25 关键词检索 |
| ✅ 可核验 | 答案里的数字/日期都必须能在它披露的来源里找到；找不到就**就地标成「资料未给出」**而不是编（实测 10 题验收：10 作答 / 0 拒答，作答里"证据中找不到的数字" = 0）。语义缓存命中时**连原始来源一起还原**，不退回占位来源 |
| 🔁 反馈闭环 | 回答下方 👍/👎 → 自动转动作：「信息已过期」对该回答来源**排队复抓**、「来源有问题」生成**来源规则建议**（后台可导出 Git diff）、「有帮助」直接办结；**未登录用户的反馈同样进入审核列表**并可处理 |
| 🌐 联网证据 | 当前部署使用DeepSeek原生搜索与Node HTTP抓取。校内工具优先；个人工具空结果、断连或超时不会触发公开搜索。一般单来源材料可标注“来源参考”，关键学分/截止事实仍须证据确认 |
| 📊 课业助手 | 成绩查询、GPA、空教室与周课表；课表保留 1–13 小节、周次、星期、教室和真实起止时间，支持前周/本周/后周、当前时间线、重叠并排与待确认数据；CAS 登录后经 jw API 拉取**当前用户真实教务数据**，失败时明确标注本地缓存 |
| 🔍 选课顾问 | 基于 icourse.club 真实评课数据（5667 个课程页 / 4.4 万条评论）做全校课程发现；模糊推荐先澄清，艺术/通识/轻松需求不受专业方案限制，毕业规划另走方案；本轮需求优先，范围和“只要/必须”是硬条件，其余偏好按独立证据排序；独立提供节次/周次级课表冲突检查与退补选压力评估 |
| 🧭 培养方案 | 登录后只使用当前用户 CAS/成绩档案中的专业、年级和个人方案；个人方案不可用时可按已验证身份显示醒目标注的“专业通用参考，不是个人培养方案”，不会继承登录前的匿名预览选择 |
| 📅 日程管理 | 日程记录与查询（自然语言时间解析："明天下午3点到4点"精确落点）、冲突检测、课表导入 |
| 🎪 第二课堂 | 使用当前账号青春科大实时活动、五育与待参与数据；推荐画像来自本人服务。停止共享个人快照和自动兴趣记录，空结果与失败分别展示，今日卡片不打断聊天 |
| 🔗 官方入口 | 强操作类诉求（选退课/评教/缴费等）给出**已核实**官方入口跳转 + 小蜗辅助（冲突检测/压力模拟）；校园服务工作区以 8 个配置驱动的高频方块和分类目录呈现 19 条官方工具与网站 |
| 🧰 校园工具 | 校园服务内的社区工具宫格；匿名可浏览，Demo/CAS 用户可提交名称、公开 HTTPS 链接、分类和可选说明，并在“我的申请”查看审核状态、驳回/下架原因和站内通知 |
| 🧩 生态工具 | 学生自制工具投稿接入（Spec + 函数三步，`eco:` 前缀强制署名，见 `tools/ecosystem/README.md`） |
| 🛡 可靠性 | LLM 平台断网/变慢三层降级：不假死、工具摘要直出、熔断不传染 |
| 🧾 管理能力 | 知识审核、工具审核、反馈处理与发布/回滚继续由受权限约束的 API 和 worker 提供。API-only 部署不开放 `/admin` 网页；APK Bearer 权限、审计与发布约束保持有效 |

所有降级/缓存数据均带有**来源标识**（实时数据 / 本地缓存 / 第三方工具），保证结果可追溯。

## 🛠 技术栈

- **Android 应用**: Capacitor 7.6.9 + React/Vite/TypeScript，界面资源随 APK 本地打包；采用“奶家口袋”手机界面及可选科大蓝，课表使用 FullCalendar Standard TimeGrid 6.1.21。FastAPI 提供业务 API、SQLite 历史与 SSE 流式回答
- **源码与部署边界**: `frontend/` 是 APK 的共享界面源码，`xiaowo_web/` 是 APK 所需完整后端，不能因停网页而删除。生产不需要托管 `frontend/dist`；浏览器预览与历史 Streamlit 界面仅用于本地开发或历史追溯
- **智能体**: LangGraph · 统一 QA 流程（embedding_parse → think 自主决策 ≤4 轮（规则 1-22）→ act → compose；确定性路由兜底）
- **知识库**: ChromaDB 混合检索（向量 + BM25，维度不匹配自动降级 BM25-only）；入库、检索与意图示例共用 API embedding 适配器，每批最多 10 条（遵守[百炼 v3/v4 同步接口限制](https://help.aliyun.com/zh/model-studio/text-embedding-synchronous-api)），保持返回顺序并校验条数、维度与有限数值。单批 10 秒超时、瞬时错误至多重试一次；全部批次成功才发布意图示例矩阵，失败明确标记关键词降级，日志不记录输入文本或提供商响应体。
- **数据**: SQLite 应用库 + 审核库 + 评课库，Chroma/BM25 generation，公开网页快照与批准数据全部位于 gitignore 数据目录
- **外部服务**：学校自定义SSO、教务jw、青春科大Young；DeepSeek问答/搜索，Node抓取，API embedding。凭据不作为模型输入；必要的问句与工具摘要可能交给配置的云模型。

## 🚀 本地开发与 APK 交付

以下命令仅用于本地界面预览，保持 `XIAOWO_API_ONLY=false`；生产 APK 不通过服务器下载界面。

```powershell
# 1. Python 与前端依赖
pip install -r requirements.txt
Set-Location frontend
npm ci
npm run build
Set-Location ..

# 2. 复制 .env.example 为 .env；开发默认使用 anonymous，联网默认关闭。
#    构建后的 SPA 由 FastAPI 同源托管，因此将 XIAOWO_PUBLIC_ORIGIN 改为：
#    XIAOWO_PUBLIC_ORIGIN=http://localhost:8000

# 3. 初始化现有数据，再启动 Web 应用
python init_check.py
python -m uvicorn xiaowo_web.main:app --host 127.0.0.1 --port 8000
```

访问 `http://localhost:8000`。用户端路径为 `/`、`/academic`、`/campus`；管理员入口为 `/admin`，知识审核为 `/admin/knowledge`，旧 `/review` 仅作兼容重定向。前后端分离开发时保留 `.env.example` 的 `http://localhost:5173`，另一个终端在 `frontend/` 运行 `npm run dev`。

本轮正式部署已配置 `XIAOWO_ENV=production`、`XIAOWO_AUTH_MODE=anonymous`、`XIAOWO_MOBILE_AUTH_ENABLED=true`、`XIAOWO_API_ONLY=true`，公开 API 来源为 `https://xn--fiqy8y78zk5k.com`。API-only 不注册 SPA/静态网页、Swagger/OpenAPI、浏览器 CAS/demo/导入 Cookie 登录入口，也不恢复浏览器 Cookie 身份；APK 的 `mobile/authorize → exchange`、续期、学校连接检查、学业/校园、聊天 SSE、历史和数据删除仍保留。真实权限来自学校核验身份，密钥用途与开发/正式数据保持隔离。

**Android**：独立原生 WebView 连接学校登录页，后端验证学校会话后通过 PKCE 单次兑换发放移动 Bearer。2026-11-10 按用户确认新增本机学校账号自动填充：首次主动勾选、真实身份核验成功后才用独立 Keystore 密钥加密保存；密码仅用于受信学校页，不发给小蛙后端。学校明确失效时自动尝试一次，验证码由本人完成。正常关闭保留；“我的”可关闭并删除，明确退出/切号清除密码、学校会话和个人缓存。正式 API 必须 HTTPS，本地 debug 可通过 USB `adb reverse` 连接回环地址。[实现与验证](docs/school-autofill-2026-11-10/README.md)、[构建与安装](mobile/README.md)、[隐私说明](mobile/PRIVACY.md)。

SearXNG、Crawl4AI、Streamlit 等旧部署方式留在 [历史部署与数据迁移文档](docs/Web部署与数据迁移.md)，不作为本轮生产启动步骤。保留 APK 问答所需的现有证据服务、worker、数据库和知识索引，停止网页不等于关闭联网问答或知识更新。

**服务器**：当前新主机为 `150.158.32.37`，由 nginx HTTPS 反代本机 FastAPI，systemd 管理 `xiaowo-web`。域名与证书的既有配置见 [域名记录](docs/domain-release-2026-11-05/README.md)；本轮 API-only 迁移、网页清理和公网 API 验收已完成，见 [发布记录](docs/apk-domain-release-2026-11-05/README.md)。旧服务器和旧比赛部署文档只作历史资料，不按其命令操作线上。

## 📁 项目结构

```
├── agents/          # 智能体（qa/ 统一问答图 + tool_registry 28 内置工具注册表）
├── tools/           # 工具层（课程/成绩/课表/日程/选课/官方入口/活动查询 + ecosystem/ 生态工具）
├── services/        # 外部服务（CAS、jw、青春科大 young 客户端、活动推荐与偏好画像、LLM 熔断）
├── knowledge/       # 知识库文档（data/ 95 篇 md）与混合检索向量库
├── database/        # 应用/审核 SQLite Schema 与种子数据
├── frontend/        # APK 共用 React/Vite/TypeScript 界面源码与本地预览
├── mobile/          # Capacitor Android 工程、登录桥、加密缓存与 APK 构建
├── xiaowo_web/      # APK 完整后端：FastAPI、认证、SSE、证据、审核发布与 worker
├── deploy/          # SearXNG/Crawl4AI 安全 sidecar 模板
├── tests/web/       # Web API、权限、安全、发布与集成测试
├── ui/              # 迁移期保留的 Streamlit 回退界面
├── config/          # 官方链接与审核来源白名单
├── docs/            # 项目文档（会话交接摘要/接手日志/总纲方案/工具规格/团队材料）
├── scripts/         # 采集与验证脚本（评课重爬 SOP/青春科大快照/verify_* 回归系列）
├── PRODUCT.md       # Web 产品事实、用户、任务与不可回退契约
└── DESIGN.md        # Web 视觉令牌、响应式布局与组件规则
```

## 📄 文档

- [docs/会话交接摘要.md](docs/会话交接摘要.md) — **会话恢复唯一起点**（事实基准）
- [docs/接手日志.md](docs/接手日志.md) — 滚动状态与修复日志（⚡ 节为最新）
- [docs/总纲与工具接口方案.md](docs/总纲与工具接口方案.md) — 总体开发方案（Phase 3-6）
- [docs/tool-specs.md](docs/tool-specs.md) — Tool 详细规格说明
- [docs/小蜗_Web应用与联网RAG技术规格.md](docs/小蜗_Web应用与联网RAG技术规格.md) — 已确认的 Q1-Q80 Web/RAG 产品与技术契约
- [docs/Web部署与数据迁移.md](docs/Web部署与数据迁移.md) — 运行模式、sidecar、worker、加密数据包和 generation 回滚 SOP
- [docs/前端UI重构规格.md](docs/前端UI重构规格.md) — React 用户端与独立管理后台 UI、可访问性和验收矩阵
- [docs/课表校园工具与管理后台重构.md](docs/课表校园工具与管理后台重构.md) — 本轮开源调研、范围、数据流与安全边界
- [DESIGN.md](DESIGN.md) — “冷色数字编目台”设计系统与组件约束
- [docs/dev-log/](docs/dev-log/) — 开发过程记录（finding 修复日志）
- [docs/学习报告.md](docs/学习报告.md) — 项目学习基线

## ✅ 回归验证

| 命令 | 结果 |
|------|------|
| `python scripts/check_course_db.py` | 9/9（评课库完整性） |
| `python scripts/verify_tools.py` | 44/44（工具层断言） |
| `python scripts/test_fixes.py` | 49/49（历史修复与推荐语义回归） |
| `python scripts/verify_nodes.py` | 66/66（节点/路由/身份隔离校验） |
| `python scripts/verify_ecosystem.py` | 10/10（生态协议） |
| `python scripts/verify_links.py` | 12/12（官方链接/入口跳转） |
| `python scripts/verify_activities.py` | 8/8（活动查询；实时或快照降级） |
| `python scripts/verify_profile.py` | 11/11（偏好画像/均衡/快照回退） |
| `python scripts/verify_time_parser.py` | 17/17（自然语言时间与 GPA 表） |
| `python scripts/verify_security_ui.py` | 20/20（认证绑定、多用户方案隔离与 UI 安全） |
| `python scripts/e2e_program_identity.py` | 通过（桌面 1440×1000 / 移动 390×844；身份、来源、三标签、按钮与溢出） |
| `python -m pytest tests/web -q` | 1,924 passed（2026-11-05，含 API-only 及移动认证回归；外部模型使用合成凭据与回环地址） |
| `npm test` / `npm run build`（`frontend/`） | 23/23；生产构建成功，主入口 325.84 kB（gzip 104.25 kB）、Markdown 按需块 327.10 kB（gzip 99.28 kB），无 chunk 警告 |
| `python scripts/e2e_web_workbench.py` | anonymous/demo/admin、Chat 3/2/2/1 与 Campus 4/3/2/1 流式响应方块（auto-fill 自适应）、1440/1024/390/320 浅深主题、三态分块审核；需先起两个实例：8766=`XIAOWO_AUTH_MODE=anonymous`，8765=`XIAOWO_AUTH_MODE=demo XIAOWO_PUBLIC_ORIGIN=http://127.0.0.1:8765 XIAOWO_ADMIN_IDS=PB25111691`（origin 必须与实例端口一致，否则写操作被 CSRF 来源校验拒绝） |
| `python scripts/verify_web_load.py` | 100 条真实消费中的 SSE、30 个并发回答、有界队列、`503 RUN_BUSY` 与 100 条完整终态 |
| `python scripts/qa_consistency.py` / `qa_new_docs.py` | 需 LLM；最近一次已确认基线 12/12 · 10/10 |
| 全模块 UI 问答实测 | 19 问 18 直接通过 + 1 断言误判（答案正确），见 docs/e2e_full_module_test.png |

### 已知限制

- 评课数据为 icourse.club 抓取快照（重爬 SOP：`scripts/refresh_course_db.py`）；样本量过少的课程/教师评分仅供参考
- 传统 CAS 回调登录需 service 白名单；移动端使用学校允许的 jw service 完成人工认证后导入，不实现自有 CAS 回调。本地移动调试入口为 `mobile/scripts/dev_server.py`
- 正式域名 HTTPS 已配置；1.3.6 域名迁移尚未完成真实学校账号及真机覆盖安装验收，不能把自动测试等同于学校会话永久有效
- 联网能力只有在服务器部署并核验 sidecar、结构化证据模型探针均通过后才启用；sidecar 不持有 CAS Cookie、校内凭证或用户私密上下文
- YOUNG_TOKEN 约 7 天有效期，失效后活动功能自动回退本地快照（来源如实标注）
- 教师对比样本量差异大（1~553 条）；推荐排序已做小样本收缩，原始均分和样本量仍会同时展示
- 课程推荐不会自动应用早八、晚课、星期或个人课表冲突过滤；确定候选后需单独运行课表冲突检查
- `scripts/test_fixes.py` 受限沙箱下可设 `XIAOWO_TEST_TMP`

## ⚖️ 说明

- 课程/课表/考试数据基于真实 catalog 抓取；成绩/课表/日程等个人数据登录后由 jw API 实时拉取，未登录时相关查询返回登录提示
- 敏感配置（`.env`）不进入版本库，密钥通过环境变量注入

### 工具读取与云端接入（2026-10-28）

新服务器的 Catalog / 青春科大查询复用当前已验证学校会话走正常 SSO；个人课表、选课、考试与培养方案读取 JW 真实响应。缓存不能绕过个人鉴权，失败、同学期缓存与真实数据分别标明来源。部署状态、测试与限制见 [修复验收报告](docs/tool-repair-release-2026-10-28.md)。


### 联网搜索暂停（2026-10-28）

按用户决定，新服务器已暂停公开联网搜索、公众号检索与网页抓取后台任务；校内实时接口和本地知识问答继续使用。现有 APK 重开后自动禁用联网入口，无需重装。配置备份和实际验证见 [暂停记录](docs/联网功能暂停_2026-10-28.md)。

## 2026-10-28 个人缓存与青春科大本人数据

登录验证后刷新课表、成绩、培养方案和 Young 本人概览，页面间共享最近成功数据。Android 使用独立 Keystore 加密缓存，按 API 来源和已验证账号隔离，退出/失效/换号清除；浏览器仅页面内存缓存。青春科大本人接口不使用服务器共享 token 或个人样本，待参与不代表完整报名历史。参见 [设计与边界](docs/superpowers/specs/2026-10-28-personal-cache-young.md)、[移动隐私说明](mobile/PRIVACY.md)。
