# 小蛙联网侧车

DeepSeek 原生搜索工具 + HTTP/Turndown 抓取。仅服务本机 Python，不接收学校凭证，不承载登录。

## 源码依据与调整

参照 [DeepSeek Harness 固定版本](https://github.com/deepseek-ai/deepseek-harness/tree/22ddee3792402c3e70ec5f86a63c3e3e895a2f60/packages/web)：Messages provider 的 `web_search_20250305` 和 tool-web 的 Markdown 转换。MIT 声明见 `THIRD_PARTY_NOTICES.md`。

只有 `web_search_tool_result` 内的结果才是搜索结果；摘要优先取同一 URL 的 `cited_text`，缺失时使用搜索条目自带的 `snippet`。`encrypted_content` 不作正文，模型回答不作搜索证据。新版独立 Search API 未被悄悄替换进来。

DSH HTTP provider 本身不拦私网、没有 robots 检查，本项目补充实际连接固定、peer IP 核对、同源跳转、robots 和工作线程限制。undici 使用修复版 **8.12.3**；没有照搬 DSH 的 8.11.2 依赖。

## 本地验证

Node >=22.19（部署固定22.23.4）：

```sh
npm ci --ignore-scripts
npm test
npm audit --omit=dev
# 在当前环境安全配置 DEEPSEEK_API_KEY 后：
npm start
curl http://127.0.0.1:11300/health
curl -H 'Content-Type: application/json' -d '{"query":"中国科学技术大学 选课退课规定","maxResults":5}' http://127.0.0.1:11300/v1/search
curl -H 'Content-Type: application/json' -d '{"url":"https://www.teach.ustc.edu.cn/"}' http://127.0.0.1:11300/v1/fetch
```

服务器固定监听127.0.0.1；拒绝浏览器 Origin、跨站请求和其他 Host，不提供CORS或公网反代。请求体上限8KiB，搜索并发2、抓取并发8；超额返回429。没有请求/正文/URL/凭证日志。启动日志只含能力状态。

## 接口与限制

- `POST /v1/search`: `{query,maxResults?}`，query非空≤2000字符，结果1..20。返回 `{results:[{title,url,snippet,publishedAt?}],provider:"deepseek",truncated,tookMs}`。45秒总时限、2MiB上游JSON上限、固定官方HTTPS端点、最多3次native search调用、不重试已发送请求。
- `POST /v1/fetch`: `{url,maxBytes?,timeoutMs?}`，默认/最大5,000,000字节与20,000毫秒；仅目标默认80/443。返回 `{url,finalUrl,status,contentType,title,markdown,bytes,truncated,untrusted:true,robots_allowed:true,peer_ip_verified:true,tookMs}`。`status`保留目标站HTTP状态；Python 对 2xx 页面校验安全证明与 UTF-8 字节上限，并保留布尔型截断标记。
- `GET /health`: `{ready,status,search:{ready,provider,lastSuccessAt,lastFailureAt,lastError},fetch:{ready,...安全能力字段,...时间与错误}}`。启动一次付费搜索和公开抓取预热；健康轮询不会触发付费搜索。首次抓取失败每60秒恢复探测一次；成功后停止此恢复探测。ready表示实际能力已验证，抓取目标的最近失败单独展示，不把某站robots拒绝等同整个服务失效。
- 错误：`{error:{code,message}}`。400参数、403安全/robots、413大小、415类型、429并发、502上游/转换、503未配置、504超时。消息使用安全常量，不透传上游正文。

所有DNS答案须公网，连接固定选中的IP并核对实际socket peer，TLS验证原主机名。禁用环境代理与Cookie；阻止凭证URL、敏感查询参数、私网/保留/元数据/IPv6过渡地址。页面和 robots 均允许同源跳转及同主机默认端口的 HTTP → HTTPS 升级，拒绝降级和跨主机。页面跳转最多 3 次，每个目标路径检查 robots。robots超时、格式异常等均拒绝；404/410按无规则处理。

抓取仅支持HTML和纯文本，不支持PDF、Office文档、图片OCR或需浏览器执行JS的页面。流式字节上限适用于解压后的内容；截断正文可作为统一问答的有界摘录展示，完整快照入库与重新抓取仍要求完整页面。移除脚本、隐藏元素、活跃内容，图片只保留alt。HTML 转换在独立 worker 执行，限时 6 秒，老生代内存上限 128 MiB。robots 匹配沿用独立的较小预算。网页始终是“不可信资料”，既有证据提取提示词与逐字引用核验继续生效。

## Python 接入

```dotenv
XIAOWO_WEB_SEARCH_ENABLED=true
XIAOWO_WEB_SIDECAR_ENABLED=true
XIAOWO_WEB_SIDECAR_URL=http://127.0.0.1:11300
XIAOWO_WEB_SIDECAR_SEARCH_TIMEOUT_SECONDS=45
XIAOWO_WEB_SIDECAR_FETCH_TIMEOUT_SECONDS=20
XIAOWO_GENERATION_TIMEOUT_SECONDS=120
XIAOWO_RUN_TIMEOUT_SECONDS=150
XIAOWO_WECHAT_ENABLED=false
XIAOWO_SHADOW_COMPARE=false
XIAOWO_INGESTION_WORKER_ENABLED=false
```

Node 启用时绕过百度 pure/smart、公众号抓取和 shadow。统一问答保留微信检索摘要和经 URL 校验的第三方来源。HTML 抓取最多三页。校内官方 PDF 缺摘要时，Python 在独立预算内最多下载两份，检查 robots、大小、类型后提取文本。新服务错误不会自动转旧服务。个人问题和凭证不送搜索；抓取前后仍经过原URL与可信度检查。连接建立失败至多重试一次；读取/写入/协议失败不重试，以免重复消费模型turn。worker与sentinel也支持Node选路，但本次不自动开启独立入库worker。

## 部署与回滚

代码放 `/opt/xiaowo-web-sidecar`，root拥有且运行用户不可写；独立用户`xiaowa-sidecar`。Node固定安装`/opt/node-v22.23.4-linux-x64`。`xiaowo-web-sidecar.service`读取`/etc/xiaowo-web-sidecar.env`（root:root,0600），只包含DeepSeek凭证与模型名，不给Node整份Python `.env`。

先`npm ci --ignore-scripts --omit=dev`、跑测试、启动侧车和真实公开探针，再切Python开关并验证公网完整SSE。`systemctl status xiaowo-web-sidecar`及`/health`是运行检查；主API `/api/v1/health/ready`在联网开启时必须`web_evidence=true`，不能用关闭功能后的ready冒充验收。

回滚：在Python配置同时关闭`XIAOWO_WEB_SEARCH_ENABLED`、`XIAOWO_INGESTION_WORKER_ENABLED`、`XIAOWO_WECHAT_ENABLED`、`XIAOWO_SHADOW_COMPARE`，重启主API并停止独立worker及侧车。保留`XIAOWO_WEB_SIDECAR_ENABLED=true`作为选路标记，避免误选遗留提供商。普通问答、校内工具和本地知识保留。不要只关sidecar开关而让总联网开关保持开启。

验收后的服务器清理仅针对明确的旧Crawl4AI容器、专属镜像、部署目录与本次临时源码；不运行全局Docker prune，不删除学校会话/业务数据/证书/密钥/私有回滚备份。
