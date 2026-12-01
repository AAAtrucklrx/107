# 中文域名请求兼容修复

2026-11-18 12:43:57 CST 已部署。用户从`https://www.中科奶蛙.com/`访问看到旧提示`Web access has been discontinued. Please use the app.`。此前仅验证Punycode请求正常，未覆盖原始中文Host这一兼容场景。

## 证据与修复

公共DNS和权威DNS核查一致：根域及www的A记录均为150.158.32.37，无AAAA；证书包含根域和www。正常浏览器标准化的Punycode请求返回200。

在保持相同服务器IP、TLS SNI及校验证书的情况下，仅将HTTP Host从`www.xn--fiqy8y78zk5k.com`替换为原始UTF-8的`www.中科奶蛙.com`，立即稳定返回410与相同旧提示。裸根域中文Host同样失败。有效配置仅在域名虚拟主机声明Punycode名称，未匹配的中文Host落到仍返回410的默认站点。访问日志中上线后也有410请求，但没有记录Host，不能据此确定用户设备实际发送的头；本次修复的是已复现且与用户症状吻合的兼容缺口。

仅修改`website/deploy/xiaowa-domain.conf`与对应服务器配置中的两个`server_name`指令，追加精确中文名称`中科奶蛙.com www.中科奶蛙.com`。保留Punycode标准名称、现有TLS证书、所有API块、默认IP站点和静态内容。HTTP重定向仍使用固定Punycode目标，不回显请求Host。

- 修复前配置SHA-256：`df04742ac6ecc6d61aeb536acce980e1e20fd6c70fa9e4862b5caccaa240410f`
- 修复后配置SHA-256：`2b636d10a9ebd43eb0f376fb8024f9243d814128c63d109290d8450c3bf02153`
- 远端备份：`/var/backups/xiaowa-website/idn-20261118T044355Z`
- 过程：校验基线与传输哈希 → 断言只替换两处名称 → 备份 → 原子替换 → `nginx -t` → reload → 等待中文Host首页哈希正确 → API健康检查。失败会恢复原配置。
- [部署回执](idn-deployment.json)；[服务进程证据](idn-services-after.txt)。API和侧车没有重启。

## 验收

`python3 scripts/verify-domain-aliases.py --report <路径>`请求真实服务器，覆盖根域/www × Punycode/原始中文Host × HTTP/HTTPS的8种组合，正常验证TLS，无跳过证书检查。

- 修复前：[idn-before.json](idn-before.json)，4种中文Host组合均410，脚本退出1。
- 修复后：[idn-after.json](idn-after.json)，8种组合均通过，HTTP首页308、HTTPS首页200且与发布清单SHA-256一致，脚本退出0。
- 正常DNS路径额外检查两种www Host：HTTP `/api/v1/health/live`均307，HTTPS health与privacy均200。
- 浏览器直接输入完整中文URL（带刷新查询参数避开旧410缓存）后正常显示官网，页面无旧提示；[截图](../qa/idn-fixed-20261118.jpg)。这次浏览器会自动将中文URL标准化为Punycode，不能替代上面的原始Host测试。
- 官网既有17项下载测试与4项Sites测试通过。没有重建/改动前端或APK。

用户随后确认电脑可访问；手机自带浏览器报`-105`。该错误在Chromium中定义为`NAME_NOT_RESOLVED`。粘贴完整`https://www.xn--fiqy8y78zk5k.com/`后，用户确认“粘贴编码网址后能打开”。当时根据这一对比暂时判断为浏览器中文输入/处理兼容问题，后续证据已纠正该判断。

**最终定位：用户提供手机实际地址`http://www.xn--fiqy8ydmaq46h.com/`，IDNA解码结果为`www.中科奶娃.com`（女字旁“娃”，U+5A03），与官网`www.中科奶蛙.com`（虫字旁“蛙”，U+86D9）不是同一域名。正确编码为`www.xn--fiqy8y78zk5k.com`。**因此此次手机失败的实际地址存在同音字差异，没有证据证明手机浏览器不支持正确中文域名。已向用户说明正确网址并纠正此前过早的兼容性结论。

原始中文Host落到410的问题是独立可复现的兼容缺口，其修复与测试记录继续有效，不能将其作为后来手机-105的根因。未添加、注册或绑定拼错的“中科奶娃.com”，未改DNS或系统代理。对外文字显示“中科奶蛙.com”，超链接与二维码使用对应的正确Punycode地址，避免同音字误输。

## 仅回滚此兼容修复

在服务器执行下面命令会恢复修复前已上线的官网配置，保留官网与APK，但中文Host将恢复旧的失败行为：

```bash
sudo -n install -m 644 /var/backups/xiaowa-website/idn-20261118T044355Z/nginx-before.conf /etc/nginx/sites-available/.xiaowa-domain-idn-rollback
sudo -n mv /etc/nginx/sites-available/.xiaowa-domain-idn-rollback /etc/nginx/sites-available/xiaowa-domain
sudo -n nginx -t
sudo -n systemctl reload nginx
```

未改DNS、系统代理、用户浏览器设置或App代码，未提交Git。
