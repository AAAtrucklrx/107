# “我的科大”机制能否迁入小蛙（2026-11-05）

本文件先记录公开源码核验与合成复现，随后记录本轮学校成功页兼容修复的独立复审，以及用户确认后的原生会话持久化实现。没有访问真实学校账号、读取真实 Cookie/密码、修改学校接口或部署服务器。前半“当前实现”指研究开始时的基线，末节为最新行为。

## 结论

可以学习“本机先展示已同步的数据、需要时再更新”和“学校网页登录与取数在同一设备完成”的设计，但不能把 MyUSTC 登录模块复制进小蛙就当作长期登录已经解决。原因有三项：它依赖本地自动填密码，小蛙目前不保存密码；其网页和取数在手机内，小蛙当前由服务端使用学校会话取数；本轮仍未找到允许直接复用项目代码的许可证。

“数据常在”与“学校一直在线”应分开：前者用本地缓存即可实现，后者受学校会话和人工验证控制。MyUSTC 的自动同步设置本身也提示可能频繁收到短信，不能据此承诺永久免验证。[MainActivity.kt](https://github.com/feixukeji/MyUSTC/blob/ccc1e8a1ae7960eb8b8297827ee5bf640abb2263/app/src/main/java/com/feixu/myustc/MainActivity.kt)

## 本次一手来源与版本边界

- 项目为 [feixukeji/MyUSTC](https://github.com/feixukeji/MyUSTC)，不是同名其他学校的项目；继续以 `ccc1e8a1ae7960eb8b8297827ee5bf640abb2263` 作可复核基线。
- 2026-11-05 通过公开 HTTPS 读取 `main/Browser.kt` 与固定提交相同文件，SHA-256 比较结果相同。没有把这一项比较扩张为“全仓库最新提交已确认”。GitHub API 本次返回匿名限流 403，未取得新的 HEAD 元数据。
- 当前 `main` 的公开 ZIP 树有 250 项（含根目录），路径名中未找到 LICENSE/COPYING/NOTICE；仓库主页 README 也未显示复用许可。未把第三方构建依赖的许可证当成应用源码许可。GitHub 的许可说明明确区分公开可查看与获准复用，因此本轮只提炼机制并独立实现，不复制 Kotlin 源码。[GitHub 许可说明](https://docs.github.com/en/repositories/managing-your-repositorys-settings-and-features/customizing-your-repository/licensing-a-repository)

## 机制对照

| 机制 | MyUSTC 源码事实 | 小蛙当前实现与适配判断 |
|---|---|---|
| 登录与取数位置 | 接受 WebView Cookie，学校页完成后，在同一个网页环境读取课表 JSON、考试与总学分。[Browser.kt](https://github.com/feixukeji/MyUSTC/blob/ccc1e8a1ae7960eb8b8297827ee5bf640abb2263/app/src/main/java/com/feixu/myustc/Browser.kt#L157-L266) | 小蛙先在独立学校进程登录，导入会话后由服务器取数。手机端成功不能直接证明服务器同一会话可恢复，亦不能由此断言学校有 IP 绑定。 |
| 减少重复输入 | 账号密码写入 SharedPreferences，再自动填入学校表单。[Browser.kt](https://github.com/feixukeji/MyUSTC/blob/ccc1e8a1ae7960eb8b8297827ee5bf640abb2263/app/src/main/java/com/feixu/myustc/Browser.kt#L623-L755) | 小蛙只存自己的加密令牌，不能将“不再手输密码”误认为 Cookie 不过期。参考中的 `Encrypt` 使用固定逐字符 XOR，不是 Android Keystore 保护方案，不应迁入小蛙。[Encrypt.kt](https://github.com/feixukeji/MyUSTC/blob/ccc1e8a1ae7960eb8b8297827ee5bf640abb2263/app/src/main/java/com/feixu/myustc/Encrypt.kt) |
| 本地数据 | 教务导入结果写应用私有文件，文件读写与在线登录独立。[FileHelper.kt](https://github.com/feixukeji/MyUSTC/blob/ccc1e8a1ae7960eb8b8297827ee5bf640abb2263/app/src/main/java/com/feixu/myustc/FileHelper.kt#L27-L47) | 小蛙已有 `PersonalDataVault`：Keystore AES-GCM、账号绑定、原子写入；直接复用这一层比再加一套存储轻。当前学业/Young 缓存保留 30 天，刷新失败不应清空仍有效缓存。 |
| 清理方式 | 移除账号与清网页 Cookie 是两个设置操作。[SettingsAdapter.kt](https://github.com/feixukeji/MyUSTC/blob/ccc1e8a1ae7960eb8b8297827ee5bf640abb2263/app/src/main/java/com/feixu/myustc/SettingsAdapter.kt#L91-L123) | 小蛙在登录前、完成/取消后清整个独立学校 WebView profile，并结束学校进程；显式退出另清令牌及个人缓存。这是用户之前选定的临时 Cookie 策略。 |
| 自动同步 | 可以配置启动及进入页面时同步；设置说明提醒自动同步可能触发短信。[MainActivity.kt](https://github.com/feixukeji/MyUSTC/blob/ccc1e8a1ae7960eb8b8297827ee5bf640abb2263/app/src/main/java/com/feixu/myustc/MainActivity.kt) | 小蛙沿用按需刷新、并发去重、短期失败退避，避免每次切页都重新恢复学校会话。 |

本地定位：`mobile/android/app/src/main/java/cn/xiaowo/app/SchoolProcessClient.java` 的 `open/cleanupInternal/deleteProfile`；`SchoolProfileFiles.java` 的 `delete`；`mobile/src/login/controller.ts` 的 `import` 流程（读取 Cookie→交换令牌→欢迎页→`school.close`）；`frontend/src/data/personalCache.ts` 的 `CACHE_TTL`；`PersonalDataVault.java` 的账号租约与加密写入。

## 已知成功路径与 unexpected_redirect

MyUSTC 的学校 URL 常量包含 `https://id.ustc.edu.cn/gate/cas-success`；浏览器代码把它列为成功落地路径之一，然后进入目标学业页面。[学校 URL 常量](https://github.com/feixukeji/MyUSTC/blob/ccc1e8a1ae7960eb8b8297827ee5bf640abb2263/app/src/main/res/values/strings.xml#L17-L24)、[成功页处理](https://github.com/feixukeji/MyUSTC/blob/ccc1e8a1ae7960eb8b8297827ee5bf640abb2263/app/src/main/java/com/feixu/myustc/Browser.kt#L268-L288)

研究开始时，小蛙 `services/jw_reconnect.py` 的路径集合未包含它。用仅含合成 Cookie 的 `CASClient`，将第一次 GET 替换成返回该路径的 302，未发生任何网络请求，结果为：

```json
{"case":"synthetic SSO redirect to documented success path","connected":false,"unavailable":true,"http_calls":1}
```

安全日志为 `stage=reconnect result=unavailable reason=unexpected_redirect http_status=302`。这证明了对一个已知学校成功页的静态兼容缺口；**尚不能证明线上 17 次 unexpected_redirect 的目标就是该路径**。另有 `CASClient.probe_jw_session` 自己的跳转分类，不能只改单处就宣布完整修复。

最小适配建议：

1. 记录允许域名及脱敏路径类别，不记录 query/fragment/ticket，先区分 `probe` 与 `reconnect` 的失败阶段。
2. 补已知 HTTPS 成功路径的兼容测试；成功页只是中转。若它返回 200，由程序继续访问固定教务入口并验证受保护接口和本人身份，不能把成功页 200 直接视为已登录教务，也不执行从页面中提取的任意跳转脚本。
3. 保持跳数/总时限、账号代次、Cookie 换发保存、最终身份一致检查。遇到学校登录页或短信挑战转人工；不要扩大为服务端任意 URL 跟随。
4. 在真实手机下一次正常学校连接时对拍“手机可用、服务端可用”的状态与失败类别。只记录状态和时延，不导出个人成绩或凭据。

## 初始建议与当时尚未授权的变化

本节保留研究时的决策依据；随后用户已明确选择长期保留学校会话，最新实现见末节。

**本轮可以直接推进：**沿用现有本地缓存，给活动列表增加先缓存后更新及手动刷新；补上述学校成功页的兼容性测试和必要适配；提高错误分类可见性。这样无需另起服务器取数体系，也不改变学校登录的密码/短信边界。

**若希望进一步改成“手机直连学校取数”，建议作为独立下一阶段：**新增窄的原生取数接口，把受保护的教务响应规范化为现有 `AcademicSchedule/AcademicOverview`，继续写现有 `PersonalDataVault`；服务器聊天使用自己的现有工具，或另行设计带来源/时间的用户本地数据上下文。不要同时维护两套不同的课表/GPA解析，也不能把客户端上传内容当作已核验身份。

这一阶段必须先确认学校浏览器会话是否允许在手机长期保留。用户此前明确接受的是“系统 WebView 临时存储，登录后/退出时清理”；本轮“学我的科大、数据常在”尚不能等同于同意保存学校密码或长期保留网页认证材料。若改为持久 WebView，应明确保留对象、退出/换号清理、设备备份排除及学校人工验证边界，确认后再改清理策略。参考项目可自动填表这一事实不构成保存密码的授权。

若“数据常在”指超过当前 30 天也能查看学业历史，可以独立调整展示数据的保留期，保持最后同步时间和陈旧提示；不需要为了查看旧课表延长 Cookie。活动具有截止时间，旧列表可作缓存预览，报名状态须刷新后确认。

本轮没有请求复制 MyUSTC APK 私有目录、跨应用搬运凭据或使用非公开接口；没有引入新服务器服务。

## 同轮兼容修复独立复审

主任务随后修改 `services/jw_reconnect.py`、`services/cas_client.py` 和 `tests/web/test_school_reconnect.py`。研究代理只读复审了这些改动：统一探测/恢复的已知学校路径；成功页 200 只引导至固定教务入口；仍以受保护接口和本人身份完成核验；不信任成功页 query 指定的目标，保留 HTTPS/域名/路径校验与 8 跳上限。

在既有回归测试之外，独立运行 5 个无网络合成场景，全部符合预期：

| 成功页后的情况 | 实测结果 |
|---|---|
| 返回需要本人操作的 CAS 页面 | `reconnect_required / interactive_login` |
| 教务接口可用但学号不匹配 | `reconnect_required / identity_mismatch` |
| 跳往其他域名 | `unavailable / unexpected_redirect`，未发送外域请求 |
| 跳往 HTTP 教务地址 | `unavailable / unexpected_redirect`，未发送 HTTP 请求 |
| 教务返回 503 | `unavailable / upstream_status` |

本次小范围复审未发现新增阻断问题。学校现场复测仍未完成；这些合成结果不构成“线上 17 次错误已全部解决”的证据，也未改变学校 Cookie 在手机端的保留策略。

## 用户确认后的持久学校会话实现

本轮用户随后明确答复：**“可以，长期保留学校会话，手动退出登录时清理。”** 该选择取代此前临时 WebView 用后清理的偏好；没有授权保存学校密码、代填短信或定时自动重登。

已在现有原生结构中实现：

- `SchoolLogin.close()`：关闭学校窗口、终止独立学校进程，但保留专用 WebView profile。应用启动准备、取消登录、进入匿名体验、设备 token 确认过期使用此操作。学校页面关闭前调用 CookieManager.flush；不延长学校签发的有效期。
- `SchoolLogin.cleanup()`：仅用于用户显式退出登录，关闭并确认学校进程不再存活后，删除其 Cookie/SQLite/WAL、WebStorage 和 HTTP 缓存所在的整个专用 profile；默认主 WebView 不受影响。
- noBackup 目录记录一次迁移标记与退出待删除标记。旧版临时 profile 遗留只在首次升级准备时清理一次；此后普通关闭、启动和重新连接保留学校会话。退出中途崩溃时，下次准备必须先完成待删除任务，清理失败则不能重新打开学校登录。
- 如果显式退出与普通关闭并发，清理要求会升级为删除，调用方在真正删除前不会收到成功；迟到的登录响应仍受代次检查，并撤销其新发令牌。
- 不新增桥接接口、后台定时器或手机教务 API 解析器。同一手机保留的会话只供用户主动打开学校登录时复用，服务端仍重新核验真实身份。小蛙 token 失效不会自行导入残留学校账号，防止无操作切换身份。

原有 `:school` 进程和 `school_login` WebView 后缀继续隔离学校与主应用。已核对 AndroidManifest `allowBackup=false/fullBackupContent=false`，data extraction rules 对 cloud backup/device transfer 排除 root/file/database/sharedpref/external；新增状态标记在 noBackup 中。原有 `setSaveFormData(false)`、禁止自动填充、无页面字段采集/密码注入继续保留。

验证记录：

- TS 生命周期契约先出现 6 项失败，再修复；最终定向前端 5 个测试文件 **71 passed**，类型检查通过。覆盖启动/取消/匿名/设备过期保留、登录成功后重开、明确退出删除与迟到 token 不复活。
- 新 Java 文件生命周期接口先因缺失方法编译失败（这一步不是运行时断言失败）；实现后全部 Android 单元测试 **36 passed**。其中 SchoolProfileFiles **8 passed**，覆盖一次迁移、普通关闭保留、退出待删标记跨重启恢复、清理失败后仍须删除、默认 profile 隔离。
- Android 仪器测试源码编译成功，新增“合成 HttpOnly Cookie→关闭进程→新进程读取→显式退出删除”用例。既有 debug-only、同 UID 的 NativeProbeService 仅增加固定合成标记存在性检查；无学校网络请求、不回传 Cookie 值、release source set 排除。
- 当前无 ADB 设备，**仪器测试未运行，真实学校会话跨划掉重开及厂商 WebView 持久性尚未实测**。源码/合成验证不能替代这一项。

日志：`persistent-school-red.log`、`persistent-school-green.log`、`persistent-school-java-red.log`、`persistent-school-java-green.log`、`persistent-school-typecheck.log`。主任务负责最终全套回归、APK 构建、发布说明与部署；本子任务未提交 Git 或部署服务器。
