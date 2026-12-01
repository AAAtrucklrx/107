# 1.3.16 Android 学校连接恢复

2026-11-29（Asia/Shanghai）。[同证书 release APK](../../mobile/artifacts/xiaowa-1.3.16-release.apk) · [SHA-256](../../mobile/artifacts/xiaowa-1.3.16-release.apk.sha256)。包名 `cn.xiaowo.app`，versionCode 25，48,191,193 字节。附 [ADB 增量安装签名](../../mobile/artifacts/xiaowa-1.3.16-release.apk.idsig)。

## 复现与实现

- 旧版 1.3.15 / code 24 在华为 PLA-AL10、Android 12、华为 WebView 114.0.5.302 上两次静默恢复分别于约 20.044 秒和 20.039 秒结束，结果均为 `unavailable`、`submitted=false`。旧版日志未显示表单就绪；具体是导航还是注入先卡住，旧版日志粒度不足以区分。
- 只读桌面 Chromium 复查真实 USTC 教务 SSO，导航经学校 Passport 跳至 CAS。公开的未登录 CAS 页面渲染后包含 `normalLoginForm`、`nameInput`、一个可见密码框和 `submitBtn`。旧脚本在此普通表单发出了 `ready`。该次页面 URL 无 fragment。
- 对照 [MyUSTC 5.1.2 源码](https://github.com/feixukeji/MyUSTC/tree/ccc1e8a1ae7960eb8b8297827ee5bf640abb2263) 的教务入口、观察器、输入事件、学校按钮点击、信任设备及 60 秒隐藏同步预算。小蜗依据实际主框架同步 nonce，仅在精确 CAS 登录页通过受限消息桥提供表单值。只有已授权时才勾选明确标注「信任此设备」一类的学校复选框。验证码和二次验证由用户完成。
- 旧控制器会永久锁住结果不明的提交，并在未提交失败三次后停止。新版每次最多自动提交一次，临时失败持续有上限地退避，明确要求人工处理的状态才暂停自动路径。网络恢复和在线传输方式切换会强制核对后端，使用现有设备身份和移动认证 API 验证同一学校账号。
- 后端 `connections/check` 的学校专用 503 可能源于旧学校 Cookie 的探测路径。新版此时可尝试本机 WebView，通用服务故障保持为暂不可用。Keystore、学校 Cookie 允许名单、PKCE 与同账号核验沿用原契约。

## 自动化和打包

- Vitest 54 文件、650 项通过。前端生产构建与 CSS 产物检查通过。
- Android JVM 10 套件、59 项通过。Release 编译、R8、lintVital、签名校验通过。
- 复核包内 API 基址为 `https://xn--fiqy8y78zk5k.com/api/v1`。对比 1.3.15 的签名证书一致，ADB `install -r` 返回 `Success`。应用启动日志显示 `LaunchState: COLD`。设备 base APK 的 SHA-256 与本地产物一致。
- SHA-256 `3de2d573c6a937326868c5fe865765c566a2284d13c7d684a34d42bc7d55d8f6`。

## 真机证据

[脱敏设备日志](device-validation.log)。

覆盖升级后冷启动的静默恢复，于 21:35:32 开始，1.733 秒内到达学校表单并发出 `ready`。可用已授权凭据检查结果为 `no_saved_consent`，随后为 `interaction_required`、`submitted=false`。该状态会提示用户进入学校验证。

- 21:36–21:37，用户在手机完成真实学校登录。同一学校账号经过核验后，浏览器报 `page_finish result=academic` 和 `save result=saved`。「我的」显示已连接教务和自动填充已开启。
- 将 App 置于后台 15 秒后恢复到同一进程，工作台仍可用。随后 `am force-stop` 并冷启动，新进程的「我的」仍显示已连接教务和已保存账号。
- 21:39，设备在仅 Wi‑Fi 有数据连接的条件下断开 Wi‑Fi，默认网络消失，界面显示离线并可使用本机数据。恢复原 Wi‑Fi 后默认网络恢复，界面重新显示已连接教务。本轮未切换到蜂窝传输。
- 21:40–21:41，从「我的 → 重新连接教务 → 用学校账号登录」开始，在真机直接到达教务页，日志为 `page_start result=academic`、`page_finish result=academic`、`save result=no_candidate`，期间无 CAS 密码提交。界面再次显示已连接教务，原保存凭据仍开启。该操作验证了真实学校 Cookie 复用和后端同账号核验。
- 锁屏休眠 35 秒后唤醒，由用户通过系统锁屏解锁。21:43 回到小蜗并确认「已连接教务」和本机保存已开启。
- 真实学校 Cookie 完全过期后的静默密码提交、学校触发的短信和信任设备勾选仍待复测。设备保持现有数据，当前学校会话仍可使用。业务 401/409、定时触发和在线传输切换已在自动化覆盖。

## 改动文件

| 文件 | 用途 |
| --- | --- |
| [school_autofill.js](../../mobile/android/app/src/main/res/raw/school_autofill.js) | 监听 CAS 表单，使用学校按钮，识别错误和人工验证并处理已授权的设备信任项。 |
| [SchoolBrowserSession.java](../../mobile/android/app/src/main/java/cn/xiaowo/app/SchoolBrowserSession.java) | 使用 60 秒预算、当前主框架注入和脱敏浏览器阶段日志。 |
| [SchoolAutofillState.java](../../mobile/android/app/src/main/java/cn/xiaowo/app/SchoolAutofillState.java) | 在重定向回调合并时同步当前文档 nonce。 |
| [SchoolPolicy.java](../../mobile/android/app/src/main/java/cn/xiaowo/app/SchoolPolicy.java) | 从教务 SSO 入口启动，提供固定 CAS 后备入口和导航分类。 |
| [SchoolProcessClient.java](../../mobile/android/app/src/main/java/cn/xiaowo/app/SchoolProcessClient.java) | Binder 恢复预算随 WebView 的时间上限调整。 |
| [SchoolAutofillStateTest.java](../../mobile/android/app/src/test/java/cn/xiaowo/app/SchoolAutofillStateTest.java) | 验证重定向会作废旧文档 nonce。 |
| [controller.ts](../../mobile/src/login/controller.ts) | 改用上限退避、明确人工状态和学校专用 503 的本机恢复路径。 |
| [mobile.ts](../../frontend/src/lib/mobile.ts) | 把 Android 网络传输类型变化转交给控制器。 |
| [App.tsx](../../frontend/src/App.tsx) | 需要人工处理时提供学校验证入口。 |
| [mobileAutofill.test.ts](../../frontend/src/lib/mobileAutofill.test.ts) | 覆盖暂时失败、服务器降级、权限变化与传输切换。 |
| [mobileLifecycle.test.ts](../../frontend/src/lib/mobileLifecycle.test.ts) | 验证原生网络事件携带传输类型。 |
| [schoolAutofillScript.test.ts](../../frontend/src/lib/schoolAutofillScript.test.ts) | 覆盖动态表单、信任设备选择和无关提示。 |
| [SessionProvider.mobile.test.tsx](../../frontend/src/session/SessionProvider.mobile.test.tsx) | 校验学校专用 503 与手机临时不可用时的界面和刷新。 |
| [build.gradle](../../mobile/android/app/build.gradle) | 将原生包版本更新至 1.3.16 / 25。 |
| [package.json](../../mobile/package.json) | 同步移动包版本。 |
| [package-lock.json](../../mobile/package-lock.json) | 同步移动包的锁文件版本。 |
| [README.md](../../README.md) | 更新项目说明中的移动端版本和恢复行为。 |
| [mobile/README.md](../../mobile/README.md) | 加入新包和恢复行为说明。 |
| [docs/tool-specs.md](../tool-specs.md) | 同步移动端学校连接契约。 |
| [docs/总纲与工具接口方案.md](../总纲与工具接口方案.md) | 同步学校连接恢复和重试规则。 |
| 本发布记录 | 保存构建、真机结果、证据边界和文件清单。 |
| [device-validation.log](device-validation.log) | 保存脱敏的真机 logcat、网络和锁屏状态证据。 |

该版本在原工作区增量修改。保留既有未提交工作、已暂存状态及 1.3.15 的 APK。Git HEAD 未变，后端代码和部署未改。覆盖安装使用 `install -r`。
