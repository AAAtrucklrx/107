# 正式域名接入记录 · 2026-11-05

入口：[https://中科奶蛙.com](https://xn--fiqy8y78zk5k.com/)。
API：`https://xn--fiqy8y78zk5k.com/api/v1`。中文域名在浏览器 Origin 和证书中使用该 ASCII 形式。

## DNS 与证书

- 用户手动从原 DNSPod 账号取回域名后，本次在当前账号添加两条 A 记录：`@`、`www` → `150.158.32.37`，TTL 600 秒。
- 注册端 NS 从 farmer/claire 改为当前账号分配的 `surfing.dnspod.net`、`curitis.dnspod.net`。DNSPod 状态已变绿，权威 DNS 和服务器向 1.1.1.1 查询均返回正确结果。本机代理 fake-IP 不作为解析验收依据。
- 新证书 lineage：`xiaowa-domain`，覆盖根域与 www，使用既有 Certbot 生产账户、HTTP-01 webroot 和 classic profile。
- 有效期至 **2027-02-03 21:45:31（北京时间）**；原 IP 证书独立保留。
- 既有 `xiaowo-certbot-renew.timer` 每四小时检查续期，已有 deploy hook 验证并 reload nginx。域名续期 dry-run 含 deploy hook 成功，无需额外任务。

## 服务变更

- 新增 `/etc/nginx/sites-available/xiaowa-domain` 及 enabled 链接，配置副本见 [xiaowa-domain.nginx](xiaowa-domain.nginx)。HTTP 和 www 均 307 跳根域 HTTPS。
- `/opt/xiaowo/.env` 仅改 `XIAOWO_PUBLIC_ORIGIN=https://xn--fiqy8y78zk5k.com`，重启 `xiaowo-web` 加载。认证密钥、数据库、会话期限、CORS 保持原值。
- 旧 IP HTTPS 站点的原 proxy location 改为 `/api/`；其他网页路径 307 到域名，避免旧网页通过已不匹配的 Origin 发请求。ACME 和 API/SSE 原样保留。
- 已安装 APK **仍用 `https://150.158.32.37/api/v1`**，本次不重新打包，不迁移 token/cache owner。直接更改 APK API base 会导致现有会话绑定不匹配，后续版本需单独设计迁移。
- 旧 IP 已打开的网页需要刷新一次；域名网页不会继承 IP 的 host-only 浏览器 Cookie。手机原有凭据不受此次配置变更影响。
- 未操作旧服务器 `114.214.241.119`，未提交 Git。

## 验收

| 项目 | 结果 |
| --- | --- |
| 根域网页、`health/live` | 200；浏览器显示小蛙助手 |
| HTTP / www / 旧 IP 网页 | 307 到根域 HTTPS |
| TLS 主机名、系统信任链 | 正常，未绕过校验 |
| 根域浏览器匿名会话 + CSRF + 提问 | 实际发送公共提问并收到完整答案 |
| 域名 mobile HTTP 冒烟 | PASS，真实 SSE 完成 |
| 原 IP mobile HTTP 冒烟 | PASS；网页跳转变更后再次验证 |
| native Origin 白名单 | 正确 Origin 200、错误 Origin 400 |
| 未登录个人资源、退出后 token | 均 401；只创建/撤销测试自身匿名 token |
| Certbot 续期 dry-run | 成功，nginx hook 成功 |
| systemd | nginx、xiaowo-web、续期 timer 均 active |

健康检查返回 `status=ready`、`web_evidence=true`；意图 embedding 已初始化、125 句、1024 维，无 last failure。既有 `approved_index=false` 保留，不宣称所有子项全绿。本次不做学校账号重新登录或真机验收。

原始摘要：

- [域名移动接口测试](mobile-domain-check.log)
- [原 IP 测试](mobile-ip-check.log)
- [原 IP 网页跳转后的复测](mobile-ip-after-redirect.log)
- [HTTP 与跳转检测](http-check.log)
- [DNS 控制台截图](dns-records.jpg)

## 回滚

变更前已用既有独立备份密钥加密保存 `.env` 和 nginx sites 配置，写入并验证解密一致，文件权限 0600：

`/var/backups/xiaowa-encrypted/releases/domain-20261105T144732Z.tar.gcm`

封装为 `xiaowa-domain-v1\0` + 12 字节 nonce + AES-256-GCM 密文，AAD 为 `xiaowa-domain-v1`，key 为 `SHA256(XIAOWO_BACKUP_KEY)`；凭据仅从服务器 `/etc/xiaowa-backup.env` 读取，禁止复制或输出。

完整回滚需恢复原 public_origin 和原 IP nginx 配置、移除本次新增 domain enabled 链接，然后 `nginx -t`、重启后端并 reload nginx。恢复前检查是否有其他后续配置变更，不应直接覆盖整个目录。新增域名证书无需删除。

此次执行脚本 [deploy.py](deploy.py) 和后续 [canonical-ip.py](canonical-ip.py) 是一次性脚本，均含基线检查；不是可重复运行的通用部署器。
