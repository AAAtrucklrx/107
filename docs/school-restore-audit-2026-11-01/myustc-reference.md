# “我的科大”登录恢复参考核验（2026-11-01）

本文件仅记录公开资料和源码静态核验；未安装、运行或逆向“我的科大”，未使用学校账号，未修改小蜗业务代码或部署。代码永久链接固定到 `ccc1e8a1ae7960eb8b8297827ee5bf640abb2263`。

## 结论

已找到中国科学技术大学“我的科大”的公开源码仓库：[feixukeji/MyUSTC](https://github.com/feixukeji/MyUSTC)。不能再写成“未找到源码”或“只有闭源 APK”。当前源码使用新的 `id.ustc.edu.cn` 登录页面，主要做法是手机 WebView 保留站点会话、本地保存账号密码后自动填表、需要交互时展示学校网页，以及本地缓存课表/考试。它没有证明学校会话永久有效，也没有证明可以自动通过短信验证。

与小蜗尤其相关的差异是：这条学业同步链主要在手机 WebView 内直接访问学校，不能直接证明“小蜗手机取得 Cookie 后交给云服务器访问学校”的恢复效果。是否存在 IP、UA、设备信任或其他上下文约束，需要对照实测，不能据此断言 IP 绑定。

## 身份与版本证据

- [官网](https://myustc.feixu.site/)明确介绍“我的科大”Android App；[网页版](https://wdkd.feixu.site/)是另外的校园入口聚合页，不能把网页版的外站 GitHub 导航误当项目源码链接。
- 仓库 [README](https://github.com/feixukeji/MyUSTC/blob/ccc1e8a1ae7960eb8b8297827ee5bf640abb2263/README.md)明确定位 USTC 学生校园助手；[strings.xml L1–33](https://github.com/feixukeji/MyUSTC/blob/ccc1e8a1ae7960eb8b8297827ee5bf640abb2263/app/src/main/res/values/strings.xml#L1-L33)包含中文 App 名、官网地址和包内学校 URL。
- 官网[关于开发者页面](https://myustc.feixu.site/page/sxl.html)以 HTML refresh 指向 [Xulei Sun’s Homepage](https://sxl.feixu.site/)，后者直接链接 GitHub `feixukeji`。GitHub [仓库元数据](https://api.github.com/repos/feixukeji/MyUSTC)的 homepage 也指回同一官网。这与无关的 `my981101/myustc` 空仓库、河南科技大学“我 i 科大”不是同一项目。
- GitHub [提交](https://github.com/feixukeji/MyUSTC/commit/ccc1e8a1ae7960eb8b8297827ee5bf640abb2263)日期是 2026-10-13 21:43:57 UTC；[构建配置 L5–13](https://github.com/feixukeji/MyUSTC/blob/ccc1e8a1ae7960eb8b8297827ee5bf640abb2263/app/build.gradle.kts#L5-L13)是 `versionName=5.1.2`、`versionCode=32`。2026-11-01 直接读取官网 [VersionCode](https://myustc.feixu.site/version/VersionCode)得到 `32`；[更新代码](https://github.com/feixukeji/MyUSTC/blob/ccc1e8a1ae7960eb8b8297827ee5bf640abb2263/app/src/main/java/com/feixu/myustc/Update.kt#L11-L19)确实使用此地址。这里只能确认版本编号匹配，没有下载 APK 或比较签名、二进制，不能说线上 APK 与此提交逐字一致。
- 仓库元数据 `license=null`，完整树 249 个条目未发现 LICENSE/COPYING。这里称“公开源码”而不擅自认定已有可复制的开源授权；本次只提炼行为与设计经验。

## 已核验的机制与边界

| 机制 | 一手证据 | 能说明什么；不能说明什么 |
|---|---|---|
| 新统一认证入口 | [strings.xml L17–22](https://github.com/feixukeji/MyUSTC/blob/ccc1e8a1ae7960eb8b8297827ee5bf640abb2263/app/src/main/res/values/strings.xml#L17-L22) | 登录是 `https://id.ustc.edu.cn/cas/login`，成功页 `/gate/cas-success`，教务入口 `/ucas-sso/login`。变量虽叫 passport，URL 已不是旧 passport。 |
| WebView 接受 Cookie | [Browser.kt L157–159](https://github.com/feixukeji/MyUSTC/blob/ccc1e8a1ae7960eb8b8297827ee5bf640abb2263/app/src/main/java/com/feixu/myustc/Browser.kt#L157-L159) | 设置接受普通及第三方 Cookie。没有在这段定义 Cookie 存活期限，也不能保证所有会话 Cookie 跨强杀、重启都有效。 |
| 本地保存与恢复账号密码 | [Browser.kt L623–635](https://github.com/feixukeji/MyUSTC/blob/ccc1e8a1ae7960eb8b8297827ee5bf640abb2263/app/src/main/java/com/feixu/myustc/Browser.kt#L623-L635)、[L387–390](https://github.com/feixukeji/MyUSTC/blob/ccc1e8a1ae7960eb8b8297827ee5bf640abb2263/app/src/main/java/com/feixu/myustc/Browser.kt#L387-L390) | 首次填入后写 SharedPreferences；再次进入认证页读取并自动填表。因此“无需重新手输密码”不等于“学校原会话从未过期”。 |
| 自动提交表单 | [Browser.kt L696–738](https://github.com/feixukeji/MyUSTC/blob/ccc1e8a1ae7960eb8b8297827ee5bf640abb2263/app/src/main/java/com/feixu/myustc/Browser.kt#L696-L738) | 等待页面元素出现，填账号密码并点击 submit。依赖学校 DOM，属于自动填表，不是受支持的 refresh-token 接口。 |
| 信任设备与短信边界 | [Browser.kt L372–390](https://github.com/feixukeji/MyUSTC/blob/ccc1e8a1ae7960eb8b8297827ee5bf640abb2263/app/src/main/java/com/feixu/myustc/Browser.kt#L372-L390) | 观察到 checkbox 后点击，代码注释称勾选“信任此设备”。没有证明能自动完成短信校验、永久免校验或绕过学校安全策略。仓库文本搜索未命中 `RG-SourceID`/`APEREOCAS`，也不能反推实际 WebView 中不存在这些 Cookie。 |
| 隐藏同步与可见交互 | [StudySystemEmbeddedSync.kt L32–77](https://github.com/feixukeji/MyUSTC/blob/ccc1e8a1ae7960eb8b8297827ee5bf640abb2263/app/src/main/java/com/feixu/myustc/StudySystemEmbeddedSync.kt#L32-L77)、[L204–213](https://github.com/feixukeji/MyUSTC/blob/ccc1e8a1ae7960eb8b8297827ee5bf640abb2263/app/src/main/java/com/feixu/myustc/StudySystemEmbeddedSync.kt#L204-L213) | 同步中不重复启动；已有凭据可隐藏 WebView 同步；用户主动同步时延迟 3 秒显示页面；全隐藏流程有 60 秒超时。可借鉴“先恢复、需要操作再显示”的体验，但这里判定的是“有凭据”，不是“学校会话有效”。 |
| 手机中读取学校数据 | [Browser.kt L399–410](https://github.com/feixukeji/MyUSTC/blob/ccc1e8a1ae7960eb8b8297827ee5bf640abb2263/app/src/main/java/com/feixu/myustc/Browser.kt#L399-L410) | 在教务页上下文执行相对路径 fetch，并带 `credentials: 'include'`。这是同一手机浏览器上下文的取数链。不能直接外推到云端 HTTP 客户端。 |
| 人工清理入口 | [SettingsAdapter.kt L91–123](https://github.com/feixukeji/MyUSTC/blob/ccc1e8a1ae7960eb8b8297827ee5bf640abb2263/app/src/main/java/com/feixu/myustc/SettingsAdapter.kt#L91-L123) | “移除账号”清本地账号密码；“清除缓存”另行清网页数据及 Cookie，并 flush。另有[切换本科/研究生模式且账号类型不符时清账号](https://github.com/feixukeji/MyUSTC/blob/ccc1e8a1ae7960eb8b8297827ee5bf640abb2263/app/src/main/java/com/feixu/myustc/MainActivity.kt#L199-L204)，不能笼统说只有一个删除路径。 |

官网[隐私政策](https://myustc.feixu.site/page/PrivacyPolicy.html)标注更新/生效日期 2023-11-01，说明学校/邮箱凭据及课表考试保存在本地，相关信息不上传其服务器。这是发布者的政策声明，与上述客户端取数链一致；本次没有做全应用网络审计，不能把声明提升为已审计保证。网页搜索工具未能打开此页，随后使用普通 HTTPS GET 得到 HTTP 200 并阅读正文；没有下载 APK。

## 不宜照搬的部分

1. [Encrypt.kt L3–8](https://github.com/feixukeji/MyUSTC/blob/ccc1e8a1ae7960eb8b8297827ee5bf640abb2263/app/src/main/java/com/feixu/myustc/Encrypt.kt#L3-L8)把每个字符与常数 69 做 XOR，同一函数用于加解密。这是可逆混淆，不能作为小蜗凭据安全存储方案，也没有必要为了体验相似就新增保存学校密码。
2. [Browser.kt L357–370](https://github.com/feixukeji/MyUSTC/blob/ccc1e8a1ae7960eb8b8297827ee5bf640abb2263/app/src/main/java/com/feixu/myustc/Browser.kt#L357-L370)看见任意 `ant-alert-message` 就触发重新输密码，并非严谨区分密码错误、验证码、限流和故障；[L333–339](https://github.com/feixukeji/MyUSTC/blob/ccc1e8a1ae7960eb8b8297827ee5bf640abb2263/app/src/main/java/com/feixu/myustc/Browser.kt#L333-L339)主要处理 DNS 错误。不能把它当作 503 分类处理的成熟参考。
3. [Browser.kt L269–287](https://github.com/feixukeji/MyUSTC/blob/ccc1e8a1ae7960eb8b8297827ee5bf640abb2263/app/src/main/java/com/feixu/myustc/Browser.kt#L269-L287)在页面开始加载且 URL 符合条件时触发登录回调。小蜗恢复成功应以实际受保护接口及当前 owner 验证，不能只检查域名、URL 或“能显示姓名”。
4. “移除账号”与“清 Cookie”在该参考中分开，不意味着适合小蜗直接照搬。小蜗显式退出应统一处理自己的令牌、学校恢复材料和个人缓存归属，避免下一次自动恢复成刚退出的账号。

## 对本次小蜗现象的设计启发（建议，尚未实现）

- 将“小蜗身份已恢复”“学校会话正在恢复”“学校需要本人验证”“学校暂时不可达”明确分开。单个学校检查 503 不应直接解释为账号丢失、密码错误或必须退出。
- 冷启动先展示 owner 匹配的已有身份/本地数据，同时发起一个有时限、可取消且同一账号不并行重复的学校恢复流程。失败保留数据原时间并标明缓存，不能把刷新失败后的旧数据标成实时。
- 仅在获准的同次登录诊断窗口内，验证当时的学校浏览器会话在原设备上的访问结果。小蜗按既定约定清理临时 WebView，本建议不假设关闭重开后仍有学校浏览器会话，也不建议本轮改为长期保存学校 Cookie。学校明确要求短信时显示学校页面让本人完成，不承诺无条件免验证，也不需要自动发送短信或保存短信内容。
- 若继续采用手机取得 Cookie、服务端取数，必须独立对拍“同一手机 WebView 的学校受保护接口”与“服务端受保护接口”，区分 Cookie/过期元数据、重定向、UA、请求网络和设备信任状态；不记录 Cookie 值及密码。只记录阶段、HTTP 状态、最终 URL 的脱敏形式、是否出现交互挑战、owner 是否一致。只凭本参考无法判断哪一项是当前故障原因。
- 对 5xx/超时使用有限重试和明确的重试入口；只有明确会话失效或学校交互挑战才进入重新认证。新的恢复结果必须绑定当前账号及会话代次，防止切号/退出后的旧任务复活会话。

## 补充检索边界

本次检索过 GitHub 仓库名/描述“我的科大”、`myustc`、以及 Gitee 定向网页查询；认证与恢复结论全部来自上述已定位的真实项目，没有混入其他院校产品。

“学在科大”可定位到作者的[学校主页下载页](http://home.ustc.edu.cn/~linzihan322/download.htm)，但本次有限 GitHub 检索“学在科大”、`user:linzihan322`、`woke study USTC`未取得可用的登录源码；候选 `linzihan322/woke-study-cdn` 的 GitHub 内容接口返回空仓库。这里不称其闭源，也不使用其产品描述推断实现。已有同校“我的科大”实际代码，足够支撑本轮参考，无需 APK 逆向。
