# 中科奶蛙.com 官网发布记录

结果：**2026-11-18 12:24:56 CST 已上线并完成公网验收**。

后续更新：**12:43:57 CST 修复中文Host请求误入旧410站点**，见[中文域名兼容修复](idn-fix.md)。当前nginx配置SHA-256为`2b636d10a9ebd43eb0f376fb8024f9243d814128c63d109290d8450c3bf02153`；下面原发布清单和哈希保留为首次上线证据，静态内容未变。

- 官网：[中科奶蛙.com](https://xn--fiqy8y78zk5k.com/)，`www`同样支持HTTPS。
- 下载：[Android 1.3.15 / versionCode 24](https://xn--fiqy8y78zk5k.com/downloads/xiaowa-1.3.15-release.apk)。
- 隐私：[完整隐私说明](https://xn--fiqy8y78zk5k.com/privacy.html)。运营署名“小蛙助手项目组”，支持、隐私及删除请求邮箱`211277318@qq.com`。

用户已审阅本地页面与22张裁剪真机图，明确要求推送现有服务器并使用中科奶蛙.com，随后确认运营署名和邮箱用途。此授权覆盖当前官网、选定图集和1.3.15 APK；未扩大到其他原始截图、源码或资料。

## 发布范围与运行状态

服务器为现有`150.158.32.37`。域名此前已解析到此服务器并有有效证书，无需购买域名、修改DNS或重签证书。IDN ASCII名称为`xn--fiqy8y78zk5k.com`。核对的证书SAN覆盖根域和www，有效期2026-11-05至2027-02-03。

发布ID为`website-20261118T042900Z`，只是目录标识；实际生效时间以[部署回执](deployment.json)的`deployed_at`为准。92个白名单文件共55,462,666字节，包括编译HTML/JS/CSS、本地字体、选定图片、隐私页、robots/sitemap与已签名APK。原始截图、内部素材清单、历史演示图、开发源码、环境文件、数据库和密钥均未进入公开包。

| 项目 | 路径或校验值 |
|---|---|
| 当前静态入口 | `/var/www/xiaowa-website/current` |
| 发布目录 | `/var/www/xiaowa-website/releases/website-20261118T042900Z` |
| 修改的nginx配置 | `/etc/nginx/sites-available/xiaowa-domain` |
| 配置与回滚备份 | `/var/backups/xiaowa-website/website-20261118T042900Z` |
| 归档SHA-256 | `6c5d0bdb36b50def6210528d4d57781d50275a8abb32921179c5dd694ca3fc4d` |
| 配置原SHA-256 | `458624fd0a0b3ff982625991dff7098108cee39bf65d0472cb0dbfaf48f2e044` |
| 配置新SHA-256 | `df04742ac6ecc6d61aeb536acce980e1e20fd6c70fa9e4862b5caccaa240410f` |
| APK字节数 | 48,191,193 |
| APK SHA-256 | `0cf477ab2861e332a26f34e84c998cd16cecd4d8642f9b7c414475c3efb4ab34` |

完整逐文件哈希见[release-manifest.json](release-manifest.json)。本地发布归档位于仓库外`../../../../调研/小蛙官网发布_20261118/website-20261118T042900Z/`，APK未复制进开发用public/dist或Git。

HTTP网站路径308跳转HTTPS。nginx的`/api/`代理配置与原配置逐字一致；原有SSE缓冲与超时配置保留。静态路由找不到文件时404，不回退覆盖API；本地下载命名空间返回404。APK提供正确MIME、attachment下载头及Range支持。

此次只执行`nginx -t`和`systemctl reload nginx`。未重启或修改App API、联网侧车，未改数据库或环境。发布后[服务证据](services-after.txt)：nginx主进程158404、API主进程3087564、侧车651135，启动时间均与发布前一致，三个单元均active。

## 实际验证

- `npm run build`通过；17项下载测试、4项Sites测试通过；`npm run release:check`通过。
- 22张WebP资产校验通过，均裁去顶部138px系统栏，输出780×1597；原始PNG保留，公开授权与选入ID一致。
- 远端验证归档、配置及92个文件的哈希后才切换当前目录；切换后比对实际HTTPS首页哈希并完整下载APK复核。
- 外部客户端通过正常TLS完整下载APK，字节数和SHA-256与原包一致；首页、隐私页、图片、字体、编译JS/CSS均与发布清单一致。
- HTTP→HTTPS、www HTTPS、APK HEAD/Range、缺失文件404和本地专用路径404通过。公网live/ready均200；ready中的`approved_index=false`是既有软检查状态，未修改索引。
- 新建临时匿名会话，真实提问“你好，请用一句话打个招呼。”，0.98秒收到SSE `answer.completed`，回答“你好呀，我是小蛙助手，很高兴见到你！”。随后退出200，再查会话401；令牌仅在验证进程内存中，没有写入记录。
- 浏览器公网验收：实际CSS宽1080的桌面与320的手机页均无横向溢出；已加载图片无破图，二维码正常加载；下载入口指向正式URL。隐私弹窗和独立隐私页可访问，320宽隐私页无溢出。
- 手机导航、同类横向翻页（问答轨道scrollLeft从0变165）、截图放大、关闭后焦点恢复均通过；浏览器console error/warn为空。临时viewport已恢复，正式官网标签页保留。

验证数据：[public-verification.json](public-verification.json)。浏览器证据：[桌面首页](../qa/public-home-desktop-20261118.jpg)、[320手机首页](../qa/public-home-mobile-20261118.jpg)。图集全量交互的前序验收见[design-qa](../../design-qa.md)。

没有将网站发布验收表述为App覆盖升级、真实学校失效重连或多机型验收；这些既有边界仍保留。

## 首次尝试和回滚

12:20:05 CST首次尝试在nginx接收reload信号后立即验首页，旧worker仍短暂返回410，触发自动回滚。配置哈希恢复原值、根路径恢复410、API健康正常，见[回滚回执](attempt-1-rollback.txt)。nginx日志和文件权限核对表明不是缺文件或权限失败。

部署脚本随后改为最多8秒等待“实际HTTPS首页哈希匹配新版”这一条件，再做后续验收；第二次执行经过2次探测成功。首次失败目录`website-20261118T043000Z`及其备份保留用于追溯，未作为当前入口。另一准备目录`website-20261118T042052Z`未执行部署；最终选用的发布ID如上。

必要时在服务器执行以下已生成的回滚脚本，会恢复发布前nginx配置与原静态链接状态，并reload nginx，不重启App后端：

```bash
sudo -n python3 /var/backups/xiaowa-website/website-20261118T042900Z/rollback.py
```

回滚后该域名根路径会回到发布前的410页面，API代理继续保留。后续部署前应重新读取当前配置哈希，不能继续把本次“发布前SHA”当作当前基线。构建、打包、部署脚本分别位于`../../scripts/package-public-release.py`、`../../scripts/deploy-website-remote.py`和`../../scripts/verify-public-site.py`。未执行Git提交或推送。
