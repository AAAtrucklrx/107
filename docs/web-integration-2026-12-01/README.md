# 联网证据串行集成验收 · 2026-12-01

本地匿名 DeepSeek 问答覆盖六类场景、七个用户输入。最终一轮的 13 次 `search_web` 各自取到至少一份非空正文或摘要。七次 SSE 均收到 `answer.completed`，共 43 张来源卡，所有正文编号都能在对应回答的卡片中找到。线上服务未部署或重启。

## 契约与测试

- `fetch.js` 和 `robots.js` 共用 `parseRedirectUrl`。页面每一跳检查目标路径的 robots。Python 现与其对齐，接受相同源或同主机默认端口 HTTP → HTTPS，拒绝降级、换主机和非默认端口；规范化国际化主机名与 IPv6 后再比较。
- `retrieve()` 的顶层结构保持兼容。`third_party` 是来源的 `level`。`web_page`、`search_snippet` 和 `link_only` 是 `excerpt_kind`。Unified 分配跨轮唯一的 `citation_marker`，正文只消费实际引用的网页。长工具结果截断时，摘要保留标记、标题、URL、摘录类型、等级和摘录。Runner 单独投影网页来源；校内工具与网页共用 URL 时保留网页来源信息，同页多次搜索优先保留正文，其次为摘要。最终数字引用、来源卡和 claim 使用相同的来源 ID。
- 匿名短追问原先只将“错误”发到后端。修复后，当前客户端可以随明确的联网重查附带上一条经确认可公开的用户问题，最长 300 字；后端复核身份、模式和内容。正反用例覆盖同会话、跨会话、隐私、换题、长度限制以及匿名历史不入会话表。
- 最后一次全量依次运行 `cd web-sidecar && npm test` 和项目 `.venv-local/bin/python -m pytest`，后者按仓库约定清除了大小写代理变量。结果为 **Node 62/62**（1.46 秒）、**Python 2285/2285**（162.66 秒）。匿名客户端改动另经前端 **56 个文件、677/677 项**和 TypeScript 构建检查验证。

## 六类匿名问答

本地 Uvicorn、真实 DeepSeek v4 Flash 主模型、DeepSeek 原生搜索和回环 Node 侧车走真实 HTTP/SSE。问答均选 `mode=web`；a 与 c 使用同一匿名会话，其余问题分别创建匿名会话。耗时取 SSE 诊断里的每次工具执行时间，单位为秒，同一行的调用可并行。下表摘录按最终卡片分组，长度为 Unicode 字符数；可读页数取此次实际 HTTP 核查。

| 场景 | 每次 search_web 耗时 | 最终来源的 excerpt_kind 与 ex_len | 回答质量和来源可访问性 |
|---|---|---|---|
| a 中区食堂 | 8.31、9.26 | 正文 576；摘要 158、188、153、159 | 答出桃李苑、夜餐部，并单列糕点售卖点。2/5 个原页可读，另 3 个为微信摘要。首问返回招生办正文；饮食服务集团另作下述补测。 |
| b 曹晨红的研究方向和实验室 | 8.69、9.74 | 正文 1531、1800；摘要 145、152 | 两条学院正文支持物联网、无线网络、边缘计算和 UBIoT 组。3/4 个原页可读，另 1 个为校外 PDF 摘要。学院欢迎联系的信息不足以确认当前招生名额。 |
| b 龚伟的科研项目 | 11.85、10.12 | 正文 1800、848；摘要 182、145、186 | 列出三项主持基金，区分在研与结题。3/5 个原页可读，1 个被 robots 拒抓，科研部 PDF 原址 404。报奖信息只取得搜索摘要。 |
| c 同一会话追问“错误” | 8.81、9.16 | 正文 576；摘要 159、181、170 | 首轮绑定并实际调用 search_web，两条 query 分别为“中国科学技术大学 中校区 食堂 有哪些”和“中国科学技术大学 中区食堂 名称 位置”。复核后仍答出两处。2/4 个原页可读，另 2 个微信保留摘要。 |
| d 今天合肥天气 | 9.22 | 摘要 153、145、138、146、124、123 | 明示 12 月 1 日，列出气象台小雨与其他来源晴天的分歧，并给出对应引用。对“白天大概率晴”的综合结论把握偏强。5/6 个原页可读，1 个 robots 拒抓。 |
| e Python 3.13 新特性 | 9.16、9.96 | 摘要 480、197、306、355、354、360、394 | 给出新版 REPL，正确标注自由线程构建和 JIT 为实验特性。来源为文档和发布说明的摘要。3/7 个原页可读，另有 2 个侧车错误、1 个 HTTP 503、1 个 robots 拒抓。 |
| f 合肥博物馆或公园 | 10.88、10.55 | 摘要 156、155、155、129、150、148、132、142、153、156、131、136 | 列出安徽博物院、逍遥津等地点，标出预约或开放时间有分歧。12 张卡中 10 张为 third_party。5 个原页可读、6 个 robots 拒抓、1 个微信保留摘要。 |

**混排补测。** 原始食堂问句的搜索结果随上游排名变化。首次宿主 DNS 实测的同主题追问自然命中饮食服务集团。另以“中科大中区有哪些食堂？请用中科大饮食服务集团的公告核对。”发起真模型补测，两次工具调用耗时 15.63、16.05 秒。一次搜索中微信排第 1、官网排第 2–4；另一次微信排第 1–3、官网排第 4、6、7。微信没有发起正文抓取。官网寒暑期营业通知均为 HTTP 200，正文分别为 1599、1494 字，可见“中区 / 桃李苑 / 夜餐部”的表格行。历史假期安排只能佐证食堂名称及当时安排。

**PDF 补测。** 龚伟回答引用的原科研部 PDF 在 HTTP 和 HTTPS 上均为 404。另一份相关教务处大创立项 PDF 的 robots 检查通过，GET 200，取得 547166 字节，解析器提取出非空文本。名单包含学号，公开摘录过滤器按规则拦下了该文本。本次证实了真实 PDF 下载和解析，未取得一份可公开展示的相关 PDF 正文。

**DNS 与首轮偏差。** 宿主代理对多个校外域名返回 198.18/15 的合成地址，公网 URL 检查拒绝这些结果。首轮 Python 和攻略问题的工具结果为空，天气只剩 1 个摘要，模型遗漏引用标记，最终没有天气来源卡。复测在两端测试进程使用通过 TLS 校验的公网 DNS，保留全部 A/AAAA 答案及既有的 URL、IP、TLS、peer 和 robots 检查。宿主 DNS 和产品配置均未改动。发布环境需能解析真实公网地址。

**逐链接核查。** 最终 43 张卡涉及 39 个不同 URL。21 个返回 HTTP 200 且页面内容可辨，9 个被 robots 拒抓，2 个侧车提供方错误，1 个 HTTP 503，1 个 HTTP 404。按规则跳过 4 个微信链接和 1 个校外 PDF。摘要长度只表示搜索返回了内容，不保证原站此刻可读。

每次真实 query、原始命中顺位、各候选和最终卡的 URL、摘录种类与 ex_len、最终回答原文、耗时、访问结果及 PDF 检查见 [live-results.json](live-results.json)。记录分别保存宿主 DNS 首轮、公网 DNS 完整复测和食堂定向补测。示例摘录最多保留 100 字。

## 本轮文件清单

以下路径相对于 107_repo。本轮共修改 19 个已有文件，新增 2 个验收文件。开始核查前工作树已有其他改动。

| 用途 | 全部文件 |
|---|---|
| Node/Python 跳转契约 | `xiaowo_web/evidence/sidecar_client.py`、`tests/web/test_node_sidecar.py` |
| 来源映射和引用 | `xiaowo_web/evidence/excerpts.py`、`xiaowo_web/evidence/pipeline.py`、`xiaowo_web/chat/runner.py`、`tests/web/test_unified_runner.py`、`tests/web/test_live_tool_summaries.py` |
| 匿名追问 API | `xiaowo_web/api/schemas.py`、`xiaowo_web/api/routers/chat.py`、`xiaowo_web/chat/manager.py`、`xiaowo_web/chat/history_context.py`、`tests/web/test_api.py` |
| 匿名客户端 | `frontend/src/types.ts`、`frontend/src/workspaces/ChatWorkspace.tsx`、`frontend/src/workspaces/ChatWorkspace.test.tsx` |
| 契约文档 | `README.md`、`docs/tool-specs.md`、`docs/总纲与工具接口方案.md`、`web-sidecar/README.md` |
| 新增验收记录 | `docs/web-integration-2026-12-01/README.md`、`docs/web-integration-2026-12-01/live-results.json` |

## 发布顺序

1. 备份两服务的待覆盖文件、配置、当前前端产物及版本，保留可成对恢复的清单。本地工作树有此前批次的改动，按发布差异挑选文件。主服务发布包还须带上前置 Unified、工具摘要、证据管道和信任配置，核对 `requirements.txt` 与锁文件中的 PyMuPDF 和 Protego。保留服务器现有凭据、数据库与索引。
2. 将配套的 `web-sidecar/` 同步至 `/opt/xiaowo-web-sidecar`，按锁文件准备依赖，重启 **xiaowo-web-sidecar.service**。访问 `http://127.0.0.1:11300/health`，等待 `search.ready` 与 `fetch.ready` 均为 true。
3. 同步主服务代码至 `/opt/xiaowo`，在服务 venv 中核对依赖及联网开关，重启 **xiaowo-web.service**。检查 `http://127.0.0.1:8000/api/v1/health/ready` 为 HTTP 200 且 `web_evidence=true`。匿名短追问还依赖新版前端发送 `previous_public_question`；Web 部署需更新构建资源，内置该界面的 APK 需随客户端版本分发。
4. 经公网 HTTPS 检查 `/api/v1/health/live`，以匿名新会话通过 `/api/v1/chat/runs` 及其 SSE 事件流重测食堂、同会话“错误”和一个校外问题。核对 `answer.completed`、实际查询主题、非空摘录、数字引用与来源卡，确认校外域名解析到公网地址。若出现回归，按同一份备份恢复配套版本并复检。
