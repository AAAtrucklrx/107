# Node 联网层实施计划

> For agentic workers: use test-driven-development and verification-before-completion. 用户已授权实际适配实施，按文件分工；不自动提交。

**Goal:** 上线经真实验证的 DeepSeek 搜索 + Node HTTP 抓取，替换旧联网运行依赖。
**Architecture:** Node loopback sidecar 提供窄搜索/抓取接口，Python 复用原证据管道与隐私门槛，验收后切换和清理。
**Tech Stack:** Node >=22.19、undici、Turndown/GFM、Python httpx/FastAPI、systemd。
**Spec:** `docs/superpowers/specs/2026-10-28-node-web-sidecar-design.md`。

## Global Constraints

固定官方DeepSeek HTTPS；不记录/复制学校凭证；只部署新服务器；先验收后启用和清理；保留既有未提交工作与备份。

## Review Focus

DNS校验与实际连接不一致；结构化块缺失被模型正文伪装；robots/重定向失败后降级绕过；Python pure路径绕过新sidecar；禁用/重启后旧worker仍请求旧服务。

## 任务

- [x] `web-sidecar/src/search.js` 与 Node tests：先红后绿验证官方wire、引用片段、去重/截断、取消/错误；真实服务器核验结果块。
- [x] `web-sidecar/src/fetch.js`、network/robots/markdown worker 与 tests：先红后绿覆盖网络和转换边界；真实官方页面与内网拒绝验证。
- [x] `web-sidecar/server.js`、package/lock、systemd：请求体/并发/总超时/健康状态/安全错误；启动和停止无凭证日志。
- [x] `xiaowo_web/evidence/sidecar_client.py`、settings/main/pipeline/worker、sentinel 与 tests：协议严校验，绕过百度捷径，错误不启旧通道，个人数据不外发。
- [x] 独立审查，Node全套与Python `tests/web` 全量；公开真实搜索/抓取、私网拒绝、API联网SSE与普通移动烟测。
- [x] 新服务器备份/哈希/部署、独立环境文件、健康核验后开启；记录真实延迟与RSS。
- [x] 清理经过依赖确认的旧Crawl4AI运行组件和本任务临时源文件，保留数据与回滚备份；同步文档和最终验收边界。

## 收尾证据

实施、真实公开API与SSE验收、服务器旧组件清理已完成。最终自动测试Python1136/Node50；限制与既有检查失败明确记录于 `docs/node-web-sidecar-release-2026-10-28.md`。未自动提交Git。
