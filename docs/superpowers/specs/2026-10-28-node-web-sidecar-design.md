# DeepSeek 搜索与 Node HTTP 抓取

用户已授权核对 DSH 源码后实际适配、实施、验收与清理旧服务器组件。沿用已有工作区和未提交成果，不改校内工具/QA 图，不自动 Git 提交，只部署 150.158.32.37。

## 依据与选择

官方 deepseek-ai/deepseek-harness 固定提交 `22ddee3792402c3e70ec5f86a63c3e3e895a2f60`、MIT。Messages provider 使用 deepseek-v4-flash、thinking disabled、结构化 web_search_tool_result。摘要仅来自引用 cited_text；不能使用 encrypted_content 或从模型正文捞链接。HTTP provider 不提供私网/robots 防护；Markdown 转换位于 tool-web，采用 Turndown/GFM。

采用用户的 Node sidecar + 小范围 Python 适配。直接搬整个 DSH 会增加无关插件运行时；延续 Chromium/Crawl4AI 不符合此次轻量要求。独立 DeepSeek Search API 仅作真实能力对照，默认先验证用户指定 Messages 方案。行数/费用/内存为待测结果，不当验收事实。

## 运行与协议

源码 `web-sidecar/`，部署 `/opt/xiaowo-web-sidecar/`，Node >=22.19，只监听 127.0.0.1:11300，无公开 nginx 路由。独立 systemd 用户、只读代码、无学校凭证。DeepSeek key 从服务器既有配置安全提取到独立受限环境文件，只用于固定官方 HTTPS 端点。

- POST `/v1/search` 接受 query/maxResults；返回 results(title/url/snippet/publishedAt)、provider、truncated、tookMs。仅解析结构化结果，拒绝 provider redirect，硬总时限和响应上限，无结果块报 WEB_PROVIDER_ERROR。
- POST `/v1/fetch` 接受 url/maxBytes/timeoutMs；默认最多2MB/20秒/3次同源跳转，返回用户提议字段，并增加 title、robots_allowed、peer_ip_verified 两项实际证据。truncated 不进入已确认知识或入库。
- 错误统一 `{error:{code,message}}`，安全拒绝403，参数400，上限413，繁忙429，provider502，超时504；不返回完整上游错误/凭证。
- GET `/health` 返回能力与最近验证状态，不在每次健康请求重复计费搜索。启动一次限时公开预热核验，运行期间失败可观测；API 启用前另做真实搜索/抓取验收。

## 边界

DNS 所有地址须公网，实际连接固定解析IP并验证 socket peer；HTTPS 验证原域名/证书，禁用环境代理和 Cookie。只开放目标80/443，URL凭证与敏感参数拒绝，IPv4/IPv6特殊范围拒绝。所有跳转同源且重新验证目标路径，最多3次。robots默认启用，同样受 pinning/超时/大小控制，异常拒绝。DOM 不执行脚本；删除 active/hidden 内容，GFM 防放大，工作线程限制转换时间，内容始终 untrusted。

Python 将搜索/抓取映射至现有 SearchBatch/CrawledPage。Node启用时不进入百度 pure/smart捷径、公众号或shadow。保留公开查询脱敏、URL校验、原文引用核验、可信度与个人不联网门槛。失败不自动调用旧商家；总开关关闭回本地，关闭sidecar后旧路径只允许明确部署配置选择，线上不使用。worker/sentinel同选Node，不残留旧抓取调用。

## 验收与清理

隔离单测覆盖协议/无块/假snippet、DNS rebinding/私网/redirect/robots/类型/大小/取消/HTML恶意结构、个人0外发、Node选择与无旧fallback。服务器真实验收至少搜索两类公开校园问题、官方教务HTML转换、拒绝私网、Python公网Bearer/SSE联网完整问答、ready、重启恢复与资源读数。

只有新链路通过后，备份明确清单再移除本任务遗留的Crawl4AI容器、专属镜像和部署目录、临时诊断源代码。保留业务/知识/用户数据、证书、密钥和可回滚受限备份；不执行全局docker prune或删除其他项目运行时。回滚关闭联网，不重启旧抓取器。
