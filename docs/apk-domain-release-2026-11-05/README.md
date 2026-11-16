# 1.3.6：APK 正式域名与网页版下线

2026-11-05 已交付已签名 APK，并在新服务器 `150.158.32.37` 完成 API-only 部署。未操作旧服务器 `114.214.241.119`，未提交 Git。

## 安装包

- [小蛙助手 1.3.6 release APK](../../mobile/artifacts/xiaowa-1.3.6-release.apk)，31,199,293 字节；包名 `cn.xiaowo.app`，versionCode 15。
- 内置 API：`https://xn--fiqy8y78zk5k.com/api/v1`（中科奶蛙.com）。界面和奶蛙素材仍随 APK 本地打包。
- 沿用既有安装的签名证书，**覆盖安装，不卸载、不清除应用数据**。本次为关闭 debug 标志的 release 构建，但继续沿用现有证书，并非新建应用商店签名身份。
- SHA-256：`4c572965b73610bb1a67a0abfbd50bfa23fe224a861b32e5f22ecbd85e31992a`。
- 签名证书 SHA-256：`d69536a1eb923ef1bdec984c3c7db74ea9688113c169998f78e2df44b5b12a1d`。
- APK 不含 NativeProbe 调试组件及 Python/数据库/密钥文件；配置和签名核验见 [apk-verification.json](apk-verification.json)。

## 保留与移除

服务器不再托管网页；根路径、`/profile`、`/academic` 与静态资源路径由 nginx 返回 410。`/opt/xiaowo/frontend/` 中仅用于网页托管的 482 个文件、30,450,464 字节已删除。

`XIAOWO_API_ONLY=true` 关闭 SPA、Swagger/OpenAPI、浏览器 CAS/demo/导入 Cookie 登录路由及浏览器 Cookie 身份恢复。APK 的 PKCE 学校导入、token 兑换/续期/升级、连接检查、问答 SSE、课业、校园、活动、历史、反馈及数据删除 API 保留。`DELETE /auth/sso_cookie` 仍用于手机退出；浏览器的 POST 同路径返回 405。

本地 `frontend/` 是 APK 界面源码，`xiaowo_web/` 是完整业务后端，二者保留。数据库、学校会话库、搜索侧车、embedding、备份与证书续期保留。旧 IP 的 HTTPS API 继续服务已安装的旧 APK。

## 登录与缓存迁移

只允许 `https://150.158.32.37/api/v1` 到正式域名的单向精确迁移。原生 CAS 原子写入新的 API 地址与 revision；保留 access/refresh token、期限、未完成轮换 request。缓存 owner 使用稳定命名空间，不因域名变化清除个人缓存。其他来源、端口、路径和 HTTP 变体不能套用此映射。

暂时的 Keystore/读取/写入异常保留旧凭据供重试；退出并发不能重新恢复已清除身份。正常关闭 App 继续保留学校 WebView 会话，手动退出清理的既有行为不变。更换地址不延长学校自身的会话有效期。

## 验证结果

| 验证 | 结果 |
|---|---|
| 前端全量 | 490 passed（47 files），含迁移 16 项 |
| 后端全量 | 1924 passed；API-only 契约及相关测试 126 passed |
| 原生单元测试 | 39 passed |
| 构建 | TypeScript、release 构建、R8/lint、instrumentation 编译通过 |
| 独立审查 | V2 迁移、缓存隔离、退出竞争及 API-only 兼容无阻塞项 |
| 正式域名公网 | 原生 CORS、拒绝错误 Origin、匿名 token、session、未登录学业 401、公共问答 SSE 完成、退出及撤销后 401 通过 |
| 旧 IP 公网 | 同一套手机冒烟全部通过 |
| 网页与浏览器 API | 页面/资源停止服务；浏览器路由及 OpenAPI 关闭；无浏览器 Set-Cookie |
| 健康 | live 200、ready 200；意图 embedding 已初始化 125 条/1024 维 |
| 独立服务器验收 | 根域/www/IP 共 18 项 HTTPS 检查通过，后端静态入口 404，网页目录及隔离目录不存在 |
| 证书续期 | `xiaowo-certbot-renew.timer` active；三个入口 HTTP-01 自有临时探测均 200 且正文一致，探测文件已清理 |

证据：[正式域名冒烟](smoke-domain.log)、[旧 IP 冒烟](smoke-ip.log)、[公开路由与 readiness](public-route-verification.json)、[构建日志](build-release.log)、[后端全量](backend-tests.log)。readiness 中 `approved_index=false` 是原有状态，整体为 ready；不将所有子项宣称为通过。

独立验收完整结果：[server-verification.json](server-verification.json)。域名证书有效至 2027-02-03 21:45:31（北京时间）；兼容旧 APK 的 IP 证书采用短期证书，有效至 2026-11-10 07:08:40，由既有续期任务负责。未修改证书或关闭 TLS 验证。

首次后端全量测试因测试环境把模型密钥设为空导致 SDK 构造用例失败。改用合成占位密钥，继续使用回环假地址、离线模型和禁用搜索后重跑全量通过；首次日志保留在 `backend-tests-initial-empty-key.log`。

**未完成的设备验收**：本轮未安装到真实手机，未使用真实学校凭据验证覆盖安装、登录或本人课表。Instrumentation 仅编译，没有在用户设备上执行会清除数据的测试。连接的手机只读取了已安装版本信息。自动测试不能替代学校登录验收。

## 部署与恢复记录

只替换 5 个后端文件、3 个 nginx 配置，并增加 API-only 开关。部署前校验机器、基线哈希与无运行中聊天；先用独立备份密钥加密旧配置、代码及全部网页资源。未导出真实用户凭据。

首次部署因 nginx reload 返回后约 189ms 即检查根路径，仍命中旧代理而返回后端 404；脚本完整回滚，健康正常。增加最多 10 次、间隔 0.5 秒的路由收敛检查后再次部署成功；最终仍严格要求网页 410。所有候选文件哈希一致后才清理网页文件。

- 成功记录：[deploy-retry.log](deploy-retry.log)；首次回滚：[deploy.log](deploy.log)。
- 成功前备份：`/var/backups/xiaowa-encrypted/releases/apk-domain-20261105T152940Z.tar.gcm`。
- 首次回滚备份：`/var/backups/xiaowa-encrypted/releases/apk-domain-20261105T152154Z.tar.gcm`。
- 本次 `/tmp/xiaowa-api-only-60yOAK` 上传临时目录和打包文件已校验清除；加密备份保留。
- 备份封装：AAD `xiaowa-apk-domain-api-only-v1`、NUL、12 字节 nonce、AES-GCM 密文；密钥从既有独立备份配置读取。恢复须解密到受保护目录，检查清单后恢复旧 5 文件、环境、3 nginx 配置及 frontend，重新检查 nginx 与 API 健康；不能仅改回开关就认为网页资源已恢复。

生产与本地预览配置分离：本地仍可 `XIAOWO_API_ONLY=false` 做 APK UI 开发，生产保持 true。
