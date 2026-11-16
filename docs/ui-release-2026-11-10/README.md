# 小蛙助手 1.3.8 · 2026-11-10

[签名 APK](../../mobile/artifacts/xiaowa-1.3.8-release.apk)，35.78 MB，versionCode 17。

从当前实际 frontend 与 mobile 工作区构建，包含累计客户端改动：学校连接与缓存兼容、校园导航、紧凑学业视图、全局柔黄与本地 MiSans、轻透面板及动效、彩色活动卡片、筛选菜单、课程毛玻璃详情。保留奶蛙互动与声音；背景图片留空。独立预览与合成数据未进入 APK。

- 前端 500 项、原生 JVM 39 项、打包配置 3 项通过。release 构建、R8 和签名验证通过。
- 正式 API：https://xn--fiqy8y78zk5k.com/api/v1。无调试标记；APK 不含私钥、数据库或测试夹具。
- 沿用既有 Android 开发证书身份，SHA256 与手机旧包一致；这是关闭调试的 release 构建，并非新商店证书。
- Huawei PLA-AL10 从 1.3.4 覆盖安装至 1.3.8 成功，未卸载或清除数据；冷启动 Status ok，392ms。
- 本轮未操作真实学校登录或逐项验收本人数据；未进行应用商店/GitHub 上传、Git 提交或服务器重部署。此前活动 module 服务端补丁见 2026-11-07 发布记录。

校验与安装结果见 apk-verification.json；构建见 build.log、native-tests.log、signature.txt。

## 1.3.9：全应用下拉菜单与课表时间轴

- 将成绩学期、工具类别、申请状态、反馈类型、审核/管理筛选的所有原生 select 替换为共享 Radix 单选菜单；保留原有筛选与提交逻辑。
- 课表时间范围不变，端点附近小于 30 分钟的中间标签不再显示，防止 22:00 与 22:15 重叠；数字使用 9px / 12px 行高。
- 全量 500 项通过；新增端点间距回归断言后学业 29 项通过；release 构建见 build-1.3.9.log。
- 1.3.9 已同签名覆盖安装至连接的 Huawei PLA-AL10，adb install -r 返回 Success，冷启动 Status ok，系统版本核对为 1.3.9 / 18。保留原有应用数据。
