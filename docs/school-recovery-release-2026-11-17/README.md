# 本地学校自动恢复 APK · 2026-11-17

按用户要求，将当前客户端源码打包为 **1.3.14 / versionCode 23**。包含 [本地学校自动恢复修改](../local-school-recovery-2026-11-16.md)：统一启动、前台、网络恢复和运行中断连入口；授权且有有效本机凭据时先复用会话，再按需填充；保持页面、聊天及缓存；限制并发、重试及自动提交；关闭、退出、切号取消旧流程。

## 包体

- [已签名 APK](../../mobile/artifacts/xiaowa-1.3.14-release.apk)：48,187,097 字节（48.19 MB）。[SHA-256 文件](../../mobile/artifacts/xiaowa-1.3.14-release.apk.sha256)。
- SHA-256：`fe18540f5fce04c19629ff7ad7d53166d4441a0593e09c49c9785794cdd9ab71`。
- 包名 `cn.xiaowo.app`，release 模式，`debuggable=false`，启用 R8 和资源收缩。
- 内置 API：`https://xn--fiqy8y78zk5k.com/api/v1`。
- 证书 SHA-256：`d69536a1eb923ef1bdec984c3c7db74ea9688113c169998f78e2df44b5b12a1d`，与 1.3.13 一致。沿用既有 Android Debug 证书签署 release 构建，保证现有安装升级兼容；没有换成新的发行证书。可直接覆盖升级，无需卸载或清除数据。
- 基于提交 `edd5c5a7e7a5098563fbeae0e9edc94f4bd74cfc` 加当前未提交客户端修改构建，并非该提交的干净构建。源码、配置及测试输入摘要见 [build-inputs.json](build-inputs.json)；素材清单为 `docs/assets/runtime-assets-20261116.json`。未自动提交 Git。

## 本次实际验证

| 验证 | 结果 |
| --- | --- |
| 前端完整 Vitest | 54 文件 / 628 项通过 |
| Android `:app:testDebugUnitTest` | 58 项通过，0 失败/错误/跳过 |
| 移动构建配置 Node 测试 | 3 项通过 |
| 外置运行素材清单 | 543 文件 SHA-256 一致 |
| TypeScript、Vite mobile-release | 通过 |
| 生产玻璃 CSS 校验 | 4 样式表 / 18 规则通过 |
| Gradle release / R8 / lintVital | 构建成功 |
| apksigner、zipalign、aapt | 签名、16 KB 对齐检查、包名、版本和不可调试检查通过 |
| APK 与前端 dist | 537 个文件逐字节一致 |
| 包体资源检查 | 正式 HTTPS API 正确，未含数据库、密钥文件或合成测试素材 |

机器可读结果见 [validation.json](validation.json)，签名结果见 [apk-signature.txt](apk-signature.txt)。构建使用本机 JDK 21 和 Android SDK，通过 `XIAOWO_MOBILE_API_BASE=https://xn--fiqy8y78zk5k.com/api/v1 npm run build:release --prefix mobile` 生成 unsigned 包，再以现有本地证书签名；密钥未进入仓库或 APK。

## 验证边界

本次只打包与本地自动验证，**未安装至真机或模拟器，未执行设备测试，未访问真实学校账号**。真实会话过期、断网切网、验证码、Keystore/WebView/Binder 时序和覆盖升级后数据保留仍需现场验收。旧版设备验证不能当作新版验收。

本次没有修改或部署后端，没有重新运行后端测试；其他任务的后端部署记录独立见 [统一问答发布记录](../qa-release-2026-11-17/README.md)。
