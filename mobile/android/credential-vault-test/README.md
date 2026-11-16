# 学校自动填充隔离设备测试

这是独立应用 `cn.xiaowo.vaulttest`，使用独立 Android UID 和 Keystore 命名空间，不读写正式应用 `cn.xiaowo.app` 的数据。测试开头强制核对包名；所有账号、密码、网页均为合成数据。此模块没有网络权限，WebView 请求由本地固定响应拦截，其余请求返回 403。

构建时复制当前产品的 `SchoolCredentialVault`、`SchoolCredentialPolicy`、`SchoolBrowserSession`、自动填充脚本及其页面/消息状态策略，防止测试副本与实际实现漂移。只有任务名显式包含 `credential-vault-test` 时才载入此模块；普通 root `assembleRelease` / `assembleDebug` 与 `:app:*` 任务不会构建它。测试包不属于正式 APK。

连接开发手机后，在 `mobile/android` 运行：

```sh
./gradlew --no-daemon :credential-vault-test:testDebugUnitTest :credential-vault-test:connectedDebugAndroidTest
```

需要 JDK 21 和 Android SDK。**不要改成 `:app:connectedDebugAndroidTest` 或根级 `connectedDebugAndroidTest`**：旧应用测试包含清理真实应用令牌和学校 WebView 目录的操作。

覆盖账号一致性、有界序列化、Keystore 密文、进程重开、主进程读写禁止、篡改/密钥丢失、原子文件恢复、暂时存储失败保留，以及真实 WebView 的主 frame 消息、重复提交保护、验证码回退、未同意时不捕获、外域与 iframe 拒绝。

`SchoolRecoveryWebViewDeviceTest` 通过独立 `:school` Service 直接运行生产 `SchoolBrowserSession`，不创建 Activity，不挂载窗口。测试只替换 HTTP 响应并把页面事件委托给生产 WebViewClient；凭据来自测试 UID 的真实 Keystore。它覆盖无保存密码时复用合成学校 Cookie、离屏 DOM/消息/JavaScript 按钮、不同账户拒绝、密码错误和验证码停止、人工模式只填不交，以及 JS 弹窗转人工。主进程和学校进程使用不同 WebView profile，测试开始前检查独立包名与 INTERNET 权限缺失。

`SchoolRecoveryIpcDeviceTest` 直接绑定复制的生产 `SchoolSessionService`，测试无效身份、并发恢复、人工登录占用、CLOSE 取消、一次结果回复及关闭后拒绝 Cookie/状态访问。该包没有网络权限，所以不会伪造生产 Service 成功登录；成功后的 Cookie/状态可用性在合成 Session 测试中单独验证。

这些测试不覆盖主进程 ProcessClient、后端身份确认和学校网站当前页面结构；不能将离线通过表述为真实学校登录已成功。普通非密码锁屏可能阻挡 Huawei 安装器，运行设备测试时应保持手机已解锁。

合成页面验证原生桥和脚本行为；实际学校认证成功、短信与风控由用户在学校页面完成，不能以这些离线测试代替。
