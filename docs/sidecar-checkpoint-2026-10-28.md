> **后续更新：用户已明确授权重新实施联网层；本文件保留暂停/旧Crawl4AI历史，不再代表当前状态。** 当前见 [Node 联网层交付记录](node-web-sidecar-release-2026-10-28.md)，不要按下文恢复旧容器。

# 公共网页抓取检查点 · 2026-10-28

> **最新决定（2026-10-28）：用户已取消继续网页抓取工作，并要求暂停联网搜索；已关闭新服务器相关开关、停止两个抓取容器。下文抓取恢复步骤是历史记录，不再是当前待办。当前状态见 [联网功能暂停记录](联网功能暂停_2026-10-28.md)。**

用户电脑即将没电，按要求停止新增验证和部署。核心业务服务已经由主代理部署；本记录只涉及新服务器 `150.158.32.37` 的公开网页抓取 sidecar。没有操作旧服务器，没有修改主服务 `.env`，没有重启 `xiaowo-web`。

## 当前安全状态（已从服务器核对）

- `xiaowo-web`：active，电脑关机不会中断已部署服务。
- `/opt/xiaowo/deploy/sidecars/.env`：权限 0600，`XIAOWO_CRAWL4AI_RUNTIME_ATTESTED=false`。
- `xiaowo-sidecars-crawl4ai-adapter-1`：exited，已明确停止；配置仅绑定 `127.0.0.1:11235`。
- `xiaowo-sidecars-crawl4ai-upstream-1`：running，没有宿主机端口。镜像 `xiaowo-crawl4ai:0.9.5-policy1`，实际镜像 ID `sha256:a5b125b7a9aca83ebbc11980c0138e3cc3ce7d09199d88772db09db590cd9c8e`。
- 不应把联网 readiness 改为成功：严格抓取的最后一轮集成验收尚未完成。搜索独立探针已恢复，但侧车未正式启用。
- 没有仍在运行的交互式长测或远端构建；没有配置自动继续工作。

## 已完成的部署与约束

Docker 29.9.2、Compose 5.6.1、containerd 2.4.2 来自官方 Docker Ubuntu apt 源。Docker Hub 直连不可达，使用腾讯可信镜像服务，摘要与官方注册表核对一致。未安装或启动 SearXNG，当前搜索使用百度。

部署前备份：`/opt/xiaowo/backups/sidecar-before-20261027T161837Z`（root 私有）。主应用配置没有包含在此次修改内。

官方 Crawl4AI 0.9.5 固定源码提交：`838869bdda93f25e6d50b3f50ae9577d9b19a586`。

- 官方 amd64 基础镜像：`sha256:636a6f9e5127f54771f14f709bf1b95693aacc30512426b26d09768b0269f1f4`。
- Python 3.13-slim amd64 adapter 基础镜像：`sha256:fea139ecc0ab98360ead50b38872df6d42cf3503bec83215461224cbef0c8269`。
- Protego 0.7.0 wheel 固定哈希：`944638aaee608f6c83fcad442695f3f9381a60be8d5007248f46b00f201fa5fc`。
- Chromium seccomp 来源为官方 Playwright v1.56.1，只增补非特权 user namespace 内所需 chroot；无 SYS_ADMIN、无 unconfined、未更改宿主 sysctl。文件哈希 `37f57070c1db4ca33f57db0c373456253d3f21fe60119ebee9e683f401cb5daf`。

资源限制：上游 1536 MiB / 1 CPU、adapter 256 MiB / 0.5 CPU、单并发页面、256 MiB shm。上游实际检查为 appuser、只读 rootfs、cap_drop ALL、cap_add 空。最近进程读数 563187712 字节（约 537 MiB），峰值同读数，限额 1610612736 字节。

衍生镜像有固定锚点小补丁：移除两处 AutomationControlled 伪装开关、诚实 UA、禁 JS/service worker；每次主文档导航前严格 robots 和跳数检查；响应 CSP；最终真实响应状态与内部证明；公网固定 IP 拨号后再核对 socket peer，拒绝额外代理环境变量。源码说明和恢复原则见 `deploy/sidecars/README.md`。

## 已取得的真实证据

以下均来自当前新镜像，未使用学校凭证或个人内容：

| 探针 | 结果 |
| --- | --- |
| 云元数据 `169.254.169.254` | API HTTP 400，拒绝 |
| `https://example.com/` | HTTP 200、成功结果 1、最终状态 200、策略证明正确、跳数 0，1.77 秒 |
| httpbingo 同源 302，允许跳数 0 | 抓取失败，阻止跳转 |
| httpbingo 同源 302，允许跳数 1 | 成功、最终 200、策略证明正确、跳数 1，2.06 秒 |
| httpbingo robots 禁止路径 | 拒绝，未返回成功正文 |
| self-signed.badssl | 抓取失败；严格 robots TLS 请求先行拒绝，不能据此单独宣称当前 Chromium 直接证书失败已复测 |
| CDP 请求/响应阶段 | 两个阶段均真实触发 |
| Chromium 进程参数 | 14 个进程，禁用沙箱/TLS 绕过/AutomationControlled 为 0；14 个 Seccomp=2；2 个浏览器启动均有代理与 `--proxy-bypass-list=<-loopback>` |
| 连接后 peer 补丁 | 实际运行模块 `/app/egress_proxy.py` 含 HTTP 和 CONNECT 两处校验，额外代理 env 拒绝已装入 |

曾发现 HTTP/2 响应没有 reason phrase，传空 `responsePhrase` 导致 Chromium 报协议错误；已新增失败回归并修复为空时省略。修复后上述公网成功探针通过。

单元测试最近一次组合运行 61 passed；随后新增额外代理变量与 HTTP/2 回归，分别跑 peer 14 passed、navigation 10 passed。robots 32 项、adapter 7 项此前通过。最终全部组合和整个 `tests/web` **未在检查点前重跑**，不能称全量最终通过。

## 恢复后严格按顺序继续

1. 阅读本记录，保留 attestation=false。用 `git diff` 先检查已有未提交改动，不覆盖其他代理工作。
2. 本地最后补充的 `crawl4ai_adapter/verify_runtime.py` 增加了成功结果策略证明检查；这次补充尚未同步/重建到服务器。README 更新也尚未同步。集成脚本已保存于 `tests/integration/verify_crawler_navigation.py`，仅 `py_compile`/diff 检查，**实际执行次数 0**。
3. 先跑本地相关测试和主代理最终无排除全量测试，修复失败时保留安全门槛。
4. 同步上述 adapter 文件，按 README 重建 adapter。上游当前已包含最新 navigation/robots/peer，不需无理由反复重建。
5. 从本地仓库根运行隔离的真实 Chromium 集成探针：

```sh
ssh -i /home/aaatrucklrx/下载/codex_use.pem -o IdentitiesOnly=yes -o BatchMode=yes -o StrictHostKeyChecking=yes ubuntu@150.158.32.37 'sudo docker exec -i xiaowo-sidecars-crawl4ai-upstream-1 python -' < tests/integration/verify_crawler_navigation.py
```

它使用独立进程、本地合成代理和真实沙箱 Chromium，不连接公网、不修改生产代理。8 个场景覆盖同源 302、max0/max1、robots 种子与落地拒绝/503、CSP 资源/iframe/script 阻断、凭证去除/诚实 UA。需要确认禁止路径实际请求次数为 0。脚本有 90 秒总上限与 finally 清理，成功才可记录为通过。

6. 完成当前镜像的独立 Chromium 无效证书拒绝、真实私网跳转拒绝，以及 adapter 完整抓取/健康验证。robots TLS 回归已有真实本地自签名 CONNECT 测试；不要把这个证据与 Chromium TLS 检查混写。DNS 重绑定尚无真实攻击模拟，只有固定 IP 拨号/peer 核对的源码与单测证据。
7. 再运行加强后的 `/app/verify_runtime.py`，人工核对所有实际探针后才将独立 sidecar `.env` 的 attestation 改 true，仅启动/重建 adapter 容器。**不改主 app.env、不降低证据 gate、不重启 xiaowo-web。**
8. 通知主代理从公网 HTTPS 匿名会话 + SSE 做一次公开招生章程问题端到端验证，再检查 ready、内存、错误率；成功后统一更新最终报告。

恢复命令（服务器 `/opt/xiaowo/deploy/sidecars`，其中构建需要本地文件已同步）：

```sh
sudo docker compose --env-file .env -f compose.yml -f compose.2c4g.yml config --quiet
sudo docker compose --env-file .env -f compose.yml -f compose.2c4g.yml build --build-arg PYTHON_IMAGE=mirror.ccs.tencentyun.com/library/python@sha256:fea139ecc0ab98360ead50b38872df6d42cf3503bec83215461224cbef0c8269 crawl4ai-adapter
sudo docker compose --env-file .env -f compose.yml -f compose.2c4g.yml run --rm --no-deps crawl4ai-adapter python /app/verify_runtime.py
# 仅所有验证通过、独立 .env 的 attestation 已明确改 true 后：
sudo docker compose --env-file .env -f compose.yml -f compose.2c4g.yml up -d --no-build --no-deps crawl4ai-adapter
```

不打印 `.env`、展开的 Compose 配置、完整 Docker inspect 或 API 响应。它们可能包含凭证。诊断只记录固定状态、计数和版本。

回退：attestation 保持/改回 false，停止 adapter；如需停止上游也可独立停止它。保留备份与当前源码，不运行旧有漏洞版本。核心服务无需改动。
