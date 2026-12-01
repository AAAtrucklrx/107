# AGENTS.md — 小蜗（Xiaowo）仓库给 AI 代理的工作说明

> **本文最后核对：2026-11-17（后端实测；移动端1.3.15整合打包核验）**。面向在**本仓库**内工作的 AI 代理（如 DeepSeek Harness 中的 agent），动手前必读。
> 文档地图见 `docs/文档索引与时效.md`。**`docs/部署规格与记录_2026-09-01.md` 只有顶部时效注记 + §21 起是当下事实，§1–§20 是 2026-09 旧服务器历史**；`docs/VM接手文档.md` / `docs/会话交接摘要.md` / `docs/接手日志.md` 同样以 2026-09 为基准，其中服务器、沙箱、端口、命令章节已不适用，只在查历史时读。
> **服务器/环境/命令事实以本文为准，优先于上述任何 md；代码与运行时行为优先于本文。**

## 项目一句话

小蜗 = 科大校园智能助手（107 杯比赛项目）：**Android APK 为交付主线，React/Vite 提供共用界面，FastAPI `/api/v1` + SSE 提供后端**，LangGraph 统一 QA（同一主模型直接理解 → 最多两轮工具 **（单轮 ≤3 并行）** → 最终回答），SQLite 双库 + ChromaDB 混合检索 + **结构化数据卡**（成绩/课表/考试/选课/活动/空教室/培养方案三件/日周视图/课程搜索、推荐、评课、对比等 15 类工具结果直接表格渲染，不经 LLM 重述）+ **语义答案缓存**（发布 hash 失效）+ **世界知识通道**（非校内常识 LLM 直接答+「非联网核实」免责）+ **今日弹窗**（课程+活动，登录即弹）+ **33 个注册工具**（2026-11-16 实测 `agents/tool_registry._build_tool_registry()` 长度；`tools/ecosystem/` 框架保留，但 `eco:echo` 因缺 `echo.py` 被拒载，生态工具当前 0 个）。校内服务（教务/CAS/青春科大 young/**DeepSeek 官网 LLM**）。**Streamlit 回退已移除**（2026-10-27 提交）：本地残留 `ui/__pycache__` 已在本轮清理，服务器无对应监听；`app_test.py` 仍在仓库但线上不跑。

## ⚠️ 当前状态（2026-11-17 后端实核）——动手前必看

- **开发入口**：`README.md` → `docs/开发指南.md` → `docs/文档索引与时效.md`。App后端为API服务；2026-11-18新增独立静态官网，见下文。Electron、旧 Streamlit 与比赛资料不属于当前开发主线。
- **Git 整理**：2026-11-16 从原 `feat/xiaowo-android` 创建 `chore/project-baseline-20261116`，整理前为 161 个已跟踪修改 + 577 个未跟踪文件。当前提交与状态必须现场执行 `git status`、`git log` 查询，不沿用固定 HEAD 或脏文件计数。
- **测试**：2026-11-17 统一问答后端全量 **2024 passed**。前端此前为53 files / 602 passed，本轮未改前端/APK；这些历史数字不能当作对后续改动的验收。详见 `docs/qa-release-2026-11-17/README.md`。
- **素材外置（用户 2026-11-16 确认）**：运行图片、动画、音频、字体不入 Git；必须取得外置归档并运行 `scripts/restore_runtime_assets.py`。资源清单在 `docs/assets/`，交接和 CI 要包含恢复步骤，不能声称裸 clone 即可构建完整界面。
- **联网形态（2026-11-17 进程实测）**：`XIAOWO_WEB_SEARCH_ENABLED=true`、`XIAOWO_WEB_SIDECAR_ENABLED=true`；ingestion worker / WeChat / shadow=false。使用 **DeepSeek 原生搜索 + 回环 Node 侧车**（127.0.0.1:11300）；公开搜索作为主模型可选工具，强制 web 模式要求联网核实。不自动退回百度 / Crawl4AI。此前“联网关闭”记录已过期。
- **已确认的推荐边界**（用户定案，不得重新引入）：推荐只处理课程选择；课程范围是硬条件；兴趣/工作量/教师/目标学期默认软排序，只有“只要/必须”升级为硬过滤；复合“推荐且不冲突”只推荐并说明未查课表；独立 `check_course_conflict` 保留；`force_calls`/`pending_force_calls` 已永久移除。
- **已确认的身份边界**：登录后的专业/年级只取当前用户 CAS/成绩档案，取不到不猜且不继承匿名选择；个人方案失败时可按已验证身份显示通用方案，但必须标注“专业通用参考，不是个人培养方案”。
- **自动入库策略（2026-09-29 用户决定放宽，激进档；勿擅自改回）**：`_AUTO_APPROVE_CATEGORIES`
  = policy / stable_general / announcement(TTL 7) / dynamic_service(TTL 30)；后两类允许 `volatile`，
  policy/stable_general 仍要 `stable`；**来源等级不再卡**（含未知）；红线仍是 sensitivity=clean、
  on_topic、unique。存量回填用 `deploy/server/review_backfill.py`（`--apply`，可 `--revoke-batch` 回滚）。
- **统一问答（2026-11-17）**：原问题及有界历史直接进入 `agents/qa/unified.py` 原生 tool_calls 循环；当前身份允许的完整工具集可见，最多两轮、每轮最多三个独立工具；最终回答后结束。生产不再调用独立分类/改写/关键词直达和外层质量判定。旧节点保留供离线兼容测试。知识索引延迟到检索工具调用才初始化；取消会阻止后续工具及日程写入。身份、推荐、缓存/历史/日志保留期限和既有超时不变，答案缓存策略版本为3。详见 `docs/qa-release-2026-11-17/README.md`。
- **移动端构建（2026-11-17 实测）**：最新签名包 **1.3.15 / code24**，`mobile/artifacts/xiaowa-1.3.15-release.apk` 48,191,193 字节，SHA-256 `0cf477ab2861e332a26f34e84c998cd16cecd4d8642f9b7c414475c3efb4ab34`。整合最新前端和学校恢复；前端645项、后端2024项、Android JVM58项、构建配置3项通过。同1.3.14证书，本轮未安装或做真实学校验收；此前只读手机记录为1.3.14，不作为本版验收。`mobile/artifacts/` 被忽略，APK不入库；见 `docs/integration-release-2026-11-17/README.md`。
- 规则：动手前 `git status` + `git diff`，只改任务声明的文件；改完跑全量验证并报告；**不自提交**（经批准后按铁律 3 提交）。

## 部署现状（生产/比赛服务器 150.158.32.37 · 2026-11-16 实测）

应用目录 **`/opt/xiaowo`**，**不是 git 仓库** → 部署方式 = **按文件覆盖**，不能 `git pull`。无 nohup / pidfile 体系，全部由 systemd 管。

| 单元 | 监听 | 说明 |
|---|---|---|
| `xiaowo-web.service` | `127.0.0.1:8000` | `WorkingDirectory=/opt/xiaowo`，`EnvironmentFile=/opt/xiaowo/.env`，`Restart=always`；启动命令 `/opt/xiaowo/.venv/bin/uvicorn xiaowo_web.main:app --host 127.0.0.1 --port 8000` |
| `xiaowo-web-sidecar.service` | `127.0.0.1:11300` | 回环 Node 联网侧车 |
| `nginx` | `0.0.0.0:443` | 公网反代 → `127.0.0.1:8000`；域名 `xn--fiqy8y78zk5k.com`（80/443），裸 IP 另有一份 443 default_server |

- **⚠️ 端口坑（2026-11-16 进程实测）**：`/etc/systemd/system/xiaowo-web.service` 的 base unit 写的是 `--host 0.0.0.0`，但被 drop-in `/etc/systemd/system/xiaowo-web.service.d/90-local-api.conf` 用 `ExecStart=` 清空后覆盖成 `--host 127.0.0.1`。**只看 base unit 会误以为 8000 暴露公网**；改绑定必须同时核对/修改 base unit 与 drop-in 两处，再重启验证实际监听。
- 服务器 venv 是 **`/opt/xiaowo/.venv`**，与本地仓库的 `.venv-local` 无关，别混用。
- 配置 `/opt/xiaowo/.env`（权限 **600**，属主 ubuntu）。键名：`LLM_*`、`YOUNG_TOKEN`、`XIAOWO_EMBEDDING_*`、`XIAOWO_DATA_KEY`、`XIAOWO_SESSION_VAULT_KEY`、`XIAOWO_MOBILE_*`、`XIAOWO_WEB_SIDECAR_*`。**不要 cat 到聊天/文档，不要提交，不抄任何值。**
- 健康检查（2026-11-16 22:12 实测 status=ready，ready 六项除 `approved_index` 外均 true；**`approved_index: false` 是常态，不是故障**）：
  ```bash
  systemctl is-active xiaowo-web xiaowo-web-sidecar nginx
  curl -s -m 5 http://127.0.0.1:8000/api/v1/health/ready            # 在服务器上执行
  curl -s -m 10 -o /dev/null -w '%{http_code}\n' https://xn--fiqy8y78zk5k.com/api/v1/health/live
  ```
- 公网 API **`https://xn--fiqy8y78zk5k.com/api/v1`**（= 中科奶蛙.com），APK 内置该地址。最近后端部署 **2026-11-17 12:10 CST**，统一问答的12个文件；Node侧车与nginx未重启。发布清单、备份与回滚见 `docs/qa-release-2026-11-17/README.md`。
- **官网（2026-11-18 12:24:56 CST 首次发布）**：`https://xn--fiqy8y78zk5k.com/`（中科奶蛙.com），源码`website/`；nginx静态目录`/var/www/xiaowa-website/current`指向独立发布目录。首次发布记录为`website-20261118T042900Z`，提供1.3.15公开下载及`/privacy.html`；运营署名“小蛙助手项目组”、邮箱`211277318@qq.com`均经用户确认。该次只reload nginx，API代理块逐字保留，后端与侧车进程未重启。该次公网文件哈希、健康检查和一次匿名SSE问答通过；备份与回滚见`website/docs/deployment-2026-11-18/README.md`。域名根路径此前410的记录不再代表现状；勿用旧配置覆盖官网。
- **官网素材最新授权（2026-11-18）**：用户撤回个人数据截图展示，要求改用非个人数据。22个视图已由隔离App预览和独立虚构fixture重建，使用`/assets/demo-v2/`并标明演示数据；`website-20261118T051602Z`于13:16:33 CST上线，92文件、54,554,290字节。旧`/assets/phone/`整体撤回，根域及www的原22张图共44次410；新22张图在两域哈希均通过。身份、学业、兴趣、聊天、历史标题及奶蛙/弹窗背后的内容均适用。保留五类纵向排列、同类横滑和放大结构，手机下载栏已移至群像下方；采集未读取手机或真实API，App业务行为未改，API未重启。原始JPEG与capture-manifest在`../调研/小蛙官网虚构演示_20261118/`，撤回派生图转存`../调研/小蛙官网个人素材撤回_20261118/`；历史证据和私人原图不改写或重新发布。恢复须用`demo-server.mjs`、CUA界面截图和`prepare-demo-screenshots.py --source`，不运行旧截图恢复流程。回滚必须保留phone的410规则，不能恢复撤回前配置。详见`website/docs/deployment-2026-11-18/demo-update.md`及`website/docs/assets.md`。
- 备份：`/var/backups/xiaowa-source/` 与 `/var/backups/xiaowa-encrypted/releases/*.tar.gcm`（最近 `ui-source-20261110T144759Z.tar.gcm`）。
- **部署流程（T2，需用户当轮同意）**：备份被改文件 → 覆盖 → `systemctl restart xiaowo-web` → 两个 health 返回 200 → 一次真实问答抽查 → 回报文件清单 / 备份路径 / 传输前后 SHA-256 / 回滚步骤。
- 仓库 `deploy/server/` 里仍有旧服务器的 nohup 脚本（`start_all.sh`/`status.sh`/`ops_web.py`/`net_guard.py` 等）和 Streamlit 参考：**线上不部署、不运行**，属历史遗留。

## 环境事实（本地机 / 服务器分列）

**本地开发机（2026-11-16 实测）**

- **不是沙箱**：PID1 = `systemd`；Python 3.12.3；Node **v24.20.0** / npm **11.19.0**。
- 仓库 venv = **`.venv-local/`**（`.venv` 不存在），已在 `.gitignore`（`.venv-local/`）。
- 后端全量测试**必须清代理变量**，否则 `InvalidURL`（命令见下节）。
- 旧文档里的代理加速通道 / 根证书那套方案已随旧环境作废，不要再照搬。

**服务器 150.158.32.37（2026-11-16 实测）**

```bash
ssh -i /home/aaatrucklrx/下载/codex_use.pem \
    -o IdentitiesOnly=yes -o BatchMode=yes -o StrictHostKeyChecking=yes \
    ubuntu@150.158.32.37
```

**Git 管理（2026-11-16 实核）**

- origin 为 `https://github.com/AAAtrucklrx/107.git`。整理前远端 main 为 `bece879`，与本地旧分支没有共同祖先，但树内容主要差异是 15 个旧 UI/比赛文件。
- 用户已授权本轮保留历史、分组提交并普通推送新分支；不覆盖远端 main。新分支无需 force；旧文档“push 必须 force”结论作废。
- 后续执行 `git pull`、rebase 或改写历史前先检查祖先和工作区状态。不得因远端历史不同而默认强推。
- 认证通过本机交互或安全凭据机制处理；PAT 不贴聊天，不写文档、remote URL 或仓库。

## 必备命令

```bash
# 后端全量（改后必跑；清代理变量是硬要求）
env -u ALL_PROXY -u all_proxy -u HTTP_PROXY -u http_proxy -u HTTPS_PROXY -u https_proxy -u NO_PROXY -u no_proxy \
  .venv-local/bin/python -m pytest tests -q          # 以本次结果为准

# 前端（改 frontend/ 后）
cd frontend && npx vitest run                         # 以本次结果为准

# 移动端单测（改 mobile/ 后）
cd mobile/android && ./gradlew :app:testDebugUnitTest

# 工作区基线（不要 git add -A）
git status --porcelain -uall | wc -l                  # 现场获取当前计数

# 服务器运维（只在用户同意部署/排查时执行）
systemctl is-active xiaowo-web xiaowo-web-sidecar nginx
systemctl restart xiaowo-web
curl -s -m 5 http://127.0.0.1:8000/api/v1/health/ready

# 历史脚本仍有 9 个 scripts/verify_*.py，只作抽查，不再是“改后必跑”口径
```

## 铁律

1. **不造假**：接口不可用如实返回“暂无数据”，禁止编造/推测（空教室/成绩/冲突结论一律以工具结果为准）。
2. **来源标识**：降级/缓存数据必须带来源（实时数据/本地缓存/第三方工具），回答附官方 URL 只在工具返回时透出。
3. **git**：不自提交；改动清单 + 验证结果报给用户，经批准后 `git -c user.name="xiaowo-dev" -c user.email="xiaowo@local" commit`（message 用单引号）；新分支普通推送；覆盖共享分支或改写远端历史必须先说明范围并取得明确同意。
4. **密钥**：`.env`（LLM_API_KEY / YOUNG_TOKEN 等）、DSH API key、GitHub PAT 不进 git、不贴聊天/群、不写进文档。
5. **测试断言**：`any` 勿用问句回显词；`banned` 含 `.*` 时按正则匹配（`scripts/qa_consistency.py` 约定）。
6. **文档同步**：改行为必同步 `docs/tool-specs.md` / `docs/总纲与工具接口方案.md` / `README.md` 中相关描述；这几份漂移常见（见〈已知坑〉），改完顺手核对。

## 首次工作建议步骤

1. 读本文 → `docs/文档索引与时效.md`；要 2026-09 背景再读 `docs/部署规格与记录_2026-09-01.md`（只信顶部注记 + §21 起）。
2. 先看基数：`git status --porcelain -uall | wc -l` ；`git diff --stat` 看已跟踪改动。**别 `git add -A`**，会扫进两处垃圾（见〈已知坑〉）。
3. 只改任务声明的文件；改完按改动范围跑后端 pytest / 前端 vitest，记录实测数字，不沿旧文档计数。
4. 产品语义（推荐 / 身份 / 自动入库 / 意图）已由用户定案，不得重新引入排课偏好硬过滤、`force_calls`、跨用户身份兜底。
5. 部署类改动：先征得当轮同意，走 T2（备份 → 覆盖 → restart → health 200 → 真实问答抽查 → 清单/哈希/回滚），禁止不备份直接改线上。
6. 服务器排查：`systemctl is-active xiaowo-web xiaowo-web-sidecar nginx` + ready/live 两个端点，再看 `journalctl -u xiaowo-web`。

## 已知坑与红线

- 本轮已删除误建空 Chroma 目录、根 Vitest 缓存和旧 UI 字节码；精确忽略规则阻止残留再次进入提交。
- 运行素材外置，字体和音频也遵循同一恢复清单；不得按缓存删除源素材或已签名 APK。
- 不自动整体清空未跟踪文件；先分类检查，并保护本地数据、签名和知识索引。
- **`approved_index: false` 是常态**，不要当故障处理，也不要为了让 readiness 全绿去改审核数据。
- **`database/xiaowo.db` 是服务器活数据**：不同步、不覆盖、不提交。
- **外部小蜗包（云盘/旧机）不得解压覆盖工作区**，尤其 `data/` 与 `.env`（2026-09-03 曾致 `review.db` 损坏，已恢复）。
- **`docs/tool-specs.md` 头部日期与正文不符**：开头写“最后更新：2026-08-25”，正文已有 2026-10-27/29 修订，且“31 个内置工具”已过期（运行时 33）→ 以代码和本文为准。
- **服务器 8000 只在回环**，公网只经 nginx 443；改端口/绑定同时看 base unit 与 drop-in。

## 历史归档说明

- 2026-09 及更早的部署记录（旧服务器、旧沙箱、旧端口映射、常驻 worker、旧运维台、旧 Streamlit 回退、旧搜索 provider）**全部作废**，只在 `docs/部署规格与记录_2026-09-01.md` §1–§20 与 `docs/VM接手文档.md` 里作历史回溯，**不要当现状引用**。
- `deploy/server/` 下的旧脚本、`deploy/sidecars/` 旧编排同理：文件存在 ≠ 线上在跑。
- 本文本身也是快照：环境、端口、计数一变就更新本文件，并在改动处标注新的采集日期。
