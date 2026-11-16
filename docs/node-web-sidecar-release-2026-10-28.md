# Node 联网层交付记录 · 2026-10-28

用户明确授权核对 DeepSeek Harness 后适配、实施、验收，并清理服务器旧组件。本次替代此前的“暂停联网”决定；只操作新服务器 **150.158.32.37**，没有操作旧服务器或自动提交 Git。

## 已部署状态

- 主API：`https://150.158.32.37/api/v1`，systemd `xiaowo-web`。
- 新侧车：`/opt/xiaowo-web-sidecar`，systemd `xiaowo-web-sidecar`，**只监听127.0.0.1:11300**。独立无登录用户、只读代码、systemd资源限制。Node **22.23.4**，undici **8.12.3**。
- Python总联网开关和Node选路开关均开启；公众号、shadow和独立入库worker保持关闭。失败不自动调用百度、Jina或Crawl4AI。
- `ready`：200，`web_evidence=true`、`evidence_extractor=true`，数据库/审核库/已发布索引/检索质量同时通过。这是在联网开启状态下的检查。
- API兼容，未改学校登录或校内业务工具。本次无需重装APK；重开现有新服务器版App可刷新联网配置。自动验证使用移动Bearer协议；没有将本次API验证冒充人工手机操作。

## 与原提案的实际差异

源码依据：[DSH Messages搜索provider](https://github.com/deepseek-ai/deepseek-harness/blob/22ddee3792402c3e70ec5f86a63c3e3e895a2f60/packages/web/web-search-deepseek/src/provider.ts)、[HTTP抓取说明](https://github.com/deepseek-ai/deepseek-harness/blob/22ddee3792402c3e70ec5f86a63c3e3e895a2f60/packages/web/web-fetch-http/README.md)、[Markdown转换](https://github.com/deepseek-ai/deepseek-harness/blob/22ddee3792402c3e70ec5f86a63c3e3e895a2f60/packages/web/tool-web/src/fetch.ts)。本地保留MIT声明。

1. 模型采用实际可用的`deepseek-v4-flash`、thinking disabled、native `web_search_20250305`；固定官方Messages端点。没有改用新版独立Search API。
2. `encrypted_content`不可作摘要；只使用结构化结果和引用`cited_text`。本次真实查询无引用摘要时保留空字符串，再抓原网页核验。
3. DSH HTTP provider未提供所需私网/robots保护；本项目补DNS全回答检查、连接固定及peer验证、原TLS域名验证、同源三跳、robots异常拒绝、解压后字节上限和隔离worker转换。
4. 审计发现DSH固定undici8.11.2已有漏洞，升级至8.12.3；[官方修复公告](https://github.com/nodejs/undici/security/advisories/GHSA-xjj6-f33q-929c)解释了恶意Content-Encoding导致进程崩溃的风险。最终`npm audit`为0漏洞。
5. Node失败不回旧商家。回滚采取同时关闭总联网/独立入库/公众号/shadow并停止相关进程，保留本地问答与校内工具。
6. Node候选在相同信任级保持原生相关顺序，仍支持原语义精排；跳过明确附件并按规范化URL去重，再使用三页抓取预算。每轮证据判定说明独立，后轮成功不会夹带前轮不足提示。
7. 补齐学校凭证名及JSON/CookieJar等表示的出网拦截。仅连接建立失败重试一次，读取/写入/协议失败不重试，避免重复消费模型turn。

接口、配置、运行方式及限制见 [web-sidecar/README](../web-sidecar/README.md)。Python适配8个生产文件，不改QA图、31个校内工具或登录流程。新增Node与Python回归、单独Node CI；CI文件已准备，本次验证是本地及服务器执行，未声称GitHub远端CI已运行。

## 真实验收

| 项目 | 实际结果 |
|---|---|
| 服务器直接Messages预检 | 两题各10条结构化结果，4.59秒/3.91秒 |
| 正式侧车搜索 | “选课退课规定”“教务校历”均HTTP200、5条结果；6.503秒/3.868秒 |
| 教务处首页抓取 | HTTP200，41,202字节HTML→9,106字符Markdown；服务器630ms；无截断，robots/peer均true、untrusted=true |
| 私网阻断 | 127.0.0.1、169.254.169.254、IPv6 ::1均403 `WEB_BLOCKED_URL` |
| 上游拒绝 | `/wp-admin/`目标返回403，侧车保留目标status，不伪装可用页面；Python拒绝非2xx证据 |
| 公网移动Bearer+SSE | 重修/放弃成绩政策题`web_evidence_confirmed`、非缓存、非截断；最后一轮25.394秒，2个来源含教务处一手原文，最终仅保留附件能力限制 |
| 证据不足场景 | 2026本科招生章程题返回招生官网相关页/栏目，但未取得符合现有信任规则的章程正文，因此明确`EVIDENCE_INSUFFICIENT`；未降低证据门槛来凑通过 |
| 移动协议烟测 | Origin允许/拒绝、bootstrap、session、匿名个人接口401、完整SSE（45个增量）、logout200、旧token401全部通过 |
| 重启恢复 | 侧车重启后4秒ready，主API恢复全部健康；无异常自动重启 |
| 资源 | 代码及依赖12MB；空闲cgroup约54MiB，验收中峰值约102MiB；不同负载会变化 |

来源链接由SSE的`display_url`交给现有前端来源组件。验收中确认的教务页面为 [关于成绩记载有哪些相关规定](https://www.teach.ustc.edu.cn/service/svc-student/13801.html)。没有把搜索返回的PDF片段或模型回答当成已抓取原文。

## 自动测试与已有检查问题

- 最终Python `pytest tests/web -q`：**1136 passed**，1条既有Chroma弃用提示。
- Node22.23.4完整测试：**50 passed**，包括真实socket错peer、TLS主机名错配在发送HTTP前拒绝，以及DNS混合地址、压缩流、超时取消、robots编码、隐藏DOM、表格放大、provider协议、重试和健康恢复。
- `git diff --check`通过；依赖锁定，安装关闭生命周期脚本。
- 仓库其他脚本：test_fixes49/49、verify_nodes66/66、course_db9/9、links12/12、profile10/10（真实Young项跳过）、time_parser17/17。activities脚本8/8，但实为1条本地快照，不能称实时验证。
- 两项旧脚本仍失败，未用本次变更掩盖：verify_tools37项后依赖伪登录/历史选课数据的冲突断言失败；verify_security_ui8项后导入已删除的旧Streamlit `ui.chat`失败。init_check裸环境遇旧`/root/Desktop`路径，按现有本地启动脚本配置Chroma目录后通过，1001向量、检索命中。
- 没有执行向外发送个人画像的qa_consistency/qa_new_docs；没有重新验证个人学校数据。本轮学校凭证未导出、未撤销。

## 清理与备份

真实验收通过后清理：

- 两个旧Crawl4AI容器，原compose项目`xiaowo-sidecars`；没有运行中的其他Docker容器。
- 旧专属Crawl4AI/adapter/base镜像；没有运行全局prune或卸载Docker。
- `/opt/xiaowo/deploy/sidecars`及明确的旧core/followup/node暂存目录和包、一次性审计源码、已校验Node安装压缩包。
- 原`/tmp/xiaowo_deploy.tgz`移入root私有备份，消除公共临时目录中的旧部署包。业务/知识库/学校会话/证书/密钥保留。
- 文件系统净释放 **6,092,308,480字节，约5.67GiB**。备份仍保留。

清理后复核：29个生产文件SHA-256与本地一致、侧车凭证文件0600、旧部署目录已消失、Docker容器/镜像列表为空；主API全部ready检查仍true。移动协议再次烟测通过（36个SSE增量、完成、退出200、旧token401）。

服务器私有回滚记录（目录0700，敏感文件0600；未下载到仓库）：

- 首次Python与配置备份：`/var/backups/xiaowa-node-evidence-20261028T003838Z`
- 两次窄范围源码补丁：`/var/backups/xiaowa-node-followup-20261028T004311Z`、`/var/backups/xiaowa-node-followup-20261028T004704Z`
- 旧组件源码/临时包和清理清单：`/var/backups/xiaowa-retired-web-20261028T004821Z`

旧Python兼容适配器暂留在共享代码内，供显式离线回滚和既有测试使用；生产选路不调用它们。没有粗暴删除仍被导入的共用模块。回滚不会重新启动已经退役的Crawl4AI。

## 能力边界

仅支持允许抓取的公开HTML/纯文本；PDF/Office、图片OCR、动态JS页面不在此次范围。robots拒绝、站点限流、没有可靠来源时返回限制或不足，不保证所有查询都能得到确认答案。尚未拓宽招生站的审核信任规则；这与搜索/抓取接口是否连通是不同层面的结果。原提案费用估算未做账单核验，不作为实测结论。
