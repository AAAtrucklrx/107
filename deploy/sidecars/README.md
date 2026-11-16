# 小蜗联网 Sidecar 部署模板

> 本文适用于当前部署；`DEPLOY-STEP-BY-STEP.md` 仅保留早期部署记录。
> 本目录只保存配置模板，不会在开发机安装或启动 Docker、SearXNG 或 Crawl4AI。
> 注意（2026-09-01）：`searxng/settings.yml` 引擎已按本服务器网络实测换为 baidu/bing/sogou/360search/mojeek（原 brave/duckduckgo/wikipedia 在本机不可达）。

## 边界

- SearXNG 和小蜗 Crawl4AI adapter 只绑定服务器回环地址。
- Crawl4AI 上游不发布宿主机端口，不接收浏览器、CAS 或校内凭证。
- adapter 固定核验 Crawl4AI `v0.9.5` 及本项目 `xiaowa-public-text-v1` 策略证明，只发送由模板生成的安全配置。官方镜像必须经过本目录 `crawl4ai_runtime` 的固定源码补丁构建。
- `XIAOWO_CRAWL4AI_RUNTIME_ATTESTED` 默认是 `false`。未完成运行探针时 adapter 健康状态为 `degraded`，小蜗 readiness 不会放行联网。Crawl4AI LLM extraction 在本 sidecar profile 中显式禁用；结构化声明提取由小蜗单独配置和探测。
- 正式部署应把镜像标签解析并固定为相同版本的 registry digest；变更镜像后重新探针。

## 服务器部署

1. 将 `.env.example` 复制为本目录 `.env`，分别生成三个独立随机密钥；`CRAWL4AI_REDIS_PASSWORD` 是唯一 Redis 密码来源，compose 会将它映射为上游要求的 `REDIS_PASSWORD`。
2. 检查 `compose.yml` 中镜像版本和回环端口；不要把 `8080`、`11235` 改成公网绑定。
3. 在服务器运行 `docker compose --env-file .env -f compose.yml config --quiet`；不要打印含密钥的展开配置。
4. 启动 sidecar 后，在 adapter 容器内运行：

```powershell
docker compose --env-file .env -f compose.yml run --rm crawl4ai-adapter python /app/verify_runtime.py
```

5. 只有版本、策略证明、云元数据 SSRF 阻断、真实导航集成探针、TLS 拒绝及运行参数核验通过后，将 `.env` 中 `XIAOWO_CRAWL4AI_RUNTIME_ATTESTED=true` 并重启 adapter。
6. 验证：

```powershell
Invoke-RestMethod http://127.0.0.1:8080/search?q=USTC&format=json
Invoke-RestMethod http://127.0.0.1:11235/health
```

adapter 健康响应必须同时包含 `egress_protection=true`、`robots=true`、`allow_internal_urls=false`、`peer_ip_verification=true`、`llm_disabled=true` 和 `upstream_version=0.9.5`。随后才可在小蜗 `.env` 中启用：

```text
XIAOWO_WEB_SEARCH_ENABLED=true
XIAOWO_SEARXNG_URL=http://127.0.0.1:8080
XIAOWO_CRAWL4AI_URL=http://127.0.0.1:11235
```

如任一健康项失败，保持联网关闭；本地问答仍可继续运行。

## 2 核 / 4 GiB 服务器（百度搜索）

只运行抓取上游与 adapter，不必启动 SearXNG：

```sh
sudo docker compose --env-file .env -f compose.yml -f compose.2c4g.yml config --quiet
sudo docker compose --env-file .env -f compose.yml -f compose.2c4g.yml build crawl4ai-upstream crawl4ai-adapter
sudo docker compose --env-file .env -f compose.yml -f compose.2c4g.yml up -d --no-build crawl4ai-upstream crawl4ai-adapter
sudo docker compose --env-file .env -f compose.yml -f compose.2c4g.yml run --rm crawl4ai-adapter python /app/verify_runtime.py
```

覆盖文件限制上游为 1536 MiB / 1 CPU，adapter 为 256 MiB / 0.5 CPU；配置仅允许一个并发页面。抓取上游没有宿主端口，adapter 仅绑定 `127.0.0.1:11235`。先实测内存与真实抓取，只有运行探针通过才把服务器独立 `.env` 的 `XIAOWO_CRAWL4AI_RUNTIME_ATTESTED` 设置为 `true`。不要输出展开后的 Compose 配置，其中含 sidecar 密钥；使用 `config --quiet`。

当前最低审计版本为 0.9.5（源提交 `838869bdda93f25e6d50b3f50ae9577d9b19a586`）。0.9.2 不满足当前的 robots、TLS 与浏览器沙箱要求，不能重用旧 attestation。可使用可信镜像服务，但镜像摘要须与官方注册表核验；adapter 构建支持 `--build-arg PYTHON_IMAGE=<可信来源@sha256:摘要>`。

官方 0.9.5 的 robots 异常处理、默认浏览器标识和导航跳数不完全满足本项目契约，因此衍生镜像做了以下有边界的补丁，版本或源码锚点变化会停止构建：

- 移除两处 `AutomationControlled` 隐藏标志，采用 `XiaowaAssistant/1.0`；禁用网页 JavaScript 和 service worker，仅采集公开正文。
- CDP 在每次主文档请求前检查 robots 和跳数，响应解析前添加限制 iframe/script 等的 CSP；页面关闭前不解除拦截。最终响应状态、地址、证明都来自同一导航检查，站点不能覆盖证明 header。
- 每次抓取独立 robots 客户端，只通过已有公网 IP 固定代理请求；Protego 固定版本和 wheel 哈希。每个落地路径重新判定，网络/TLS/5xx/解析异常拒绝，404/410 允许，2 秒总预算、512 KiB、最多 5 跳 robots 重定向。
- 公网代理在实际连接后核对 socket peer 与已验证 IP；禁止额外上游代理，避免把代理地址误当目标地址。保持证书校验、Chromium 沙箱、只读根文件系统和全部 capability 丢弃。自定义 seccomp 的来源与唯一增补见 `crawl4ai/seccomp-SOURCE.md`。

所有这些只用于公开网页抓取，学校登录继续使用原来的真实交互 WebView。失败只减少可用网页，不会自动放宽访问规则。

导航集成探针在独立进程内用本地合成代理和真实 Chromium 校验实际发出的请求计数，不改变生产代理或暴露调试接口。从仓库根目录执行：

```sh
sudo docker exec -i xiaowo-sidecars-crawl4ai-upstream-1 python - < tests/integration/verify_crawler_navigation.py
```

发布前还要查看实际 Chromium 参数：没有 `--no-sandbox`、`--ignore-certificate-errors`、`AutomationControlled`，存在代理及 `--proxy-bypass-list=<-loopback>`；公开 HTTPS 成功、无效证书失败、私网直连和跳转均被阻止。真实 DNS 重绑定攻击并未由该探针模拟，固定拨号与连接后地址核对另由源码审查和单元测试覆盖。

回退：先将 `XIAOWO_CRAWL4AI_RUNTIME_ATTESTED=false`，再停止这两个 sidecar；保留部署前的配置备份，不回退到已知漏洞版本运行。这个操作不修改或重启 `xiaowo-web`。
