## 2026-12-04 · 1.3.20 奶蛙原声音效与全动作节点绑定

[同签名 release APK](artifacts/xiaowa-1.3.20-release.apk) · [SHA-256](artifacts/xiaowa-1.3.20-release.apk.sha256) · [官网版本清单](https://xn--fiqy8y78zk5k.com/downloads/latest.json)。版本号 29，包名 `cn.xiaowo.app`，45,215,242 字节。沿用 `1.3.19` 同签名证书，支持旧版应用内自动更新与直接覆盖升级。

全面移除违和电子 UI 音，替换为 17 段真实奶蛙原声切片；补齐拖动、贴边/弹出、落地、召回、换装、干饭、五连击奶蛋抢占与 422 帧大笑第 0 帧音画同步。

## 2026-12-04 · 1.3.19 奶蛙桌宠升级、多造型与全场景科大味互动

[同签名 release APK](artifacts/xiaowa-1.3.19-release.apk) · [SHA-256](artifacts/xiaowa-1.3.19-release.apk.sha256) · [官网版本清单](https://xn--fiqy8y78zk5k.com/downloads/latest.json)。版本号 28，包名 `cn.xiaowo.app`，45,022,792 字节（较 1.3.18 瘦身约 3.2 MB）。沿用 `1.3.18` 同签名证书，支持旧版应用内自动更新与直接覆盖升级。

包含奶蛙左右贴边吸附与探头、5 种常驻与场景自动换装造型、连击唤出奶蛋与查空教室偶发奶鼠客串、评课/导师/联网/早八/饭点/深夜等全场景科大味随机台词池、18 段分池音效与设置页非官方声明。

## 2026-12-03 · 1.3.18 对话气泡区分与长流式续写

[同签名 release APK](artifacts/xiaowa-1.3.18-release.apk) · [SHA-256](artifacts/xiaowa-1.3.18-release.apk.sha256) · [官网版本清单](https://xn--fiqy8y78zk5k.com/downloads/latest.json)。版本号 27，包名 `cn.xiaowo.app`，48,211,673 字节。沿用 `1.3.17` 同签名证书，支持旧版应用内自动更新与直接覆盖升级。

包含对话区用户/助手双色气泡区分、正文跳转链接显眼配色与下划线、问答 Markdown 排版层级优化，以及配套服务端长上下文与流式断点「继续生成」。

## 2026-11-29 · 1.3.17 应用内更新与备案

[同签名 release APK](artifacts/xiaowa-1.3.17-release.apk) · [SHA-256](artifacts/xiaowa-1.3.17-release.apk.sha256) · [官网版本清单](https://xn--fiqy8y78zk5k.com/downloads/latest.json)。版本号 26，包名 `cn.xiaowo.app`。

Android 冷启动就绪后在后台读取官网版本。「我的 → 版本与更新」可手动检查。确认更新后，App 下载并校验安装包，再打开系统安装器。首次更新若需要安装权限，点「打开安装权限设置」并允许小蛙助手安装未知应用，返回点「继续安装」，最后在系统安装器确认。也可从更新卡片打开浏览器下载。旧版可直接覆盖安装，保留原应用数据。

「我的」底部的 `湘ICP备2026051478号-2A` 在外部浏览器打开工信部备案网站。

## 2026-11-29 · 1.3.16 学校连接恢复

[同签名 release APK](artifacts/xiaowa-1.3.16-release.apk) · [SHA-256](artifacts/xiaowa-1.3.16-release.apk.sha256)。版本号 25，华为 PLA-AL10 已保留数据覆盖安装。具体测试和真机结果见[发布记录](../docs/school-recovery-release-2026-11-29/README.md)。

沿用教务 SSO 入口优先复用本机会话，在华为 WebView 的真实 CAS 主文档上等待表单。静默浏览器时限为 60 秒。临时故障按 30、60、120、240 秒至最高 5 分钟退避，验证码、明确的账号密码错误或账号不匹配提示人工处理。打开人工验证后，可自行选择把已核验的学校凭据存入本机 Keystore。前台期间持续检查学校连接。

## 历史构建：2026-11-17 · 1.3.15 界面与学校恢复整合

[release APK](artifacts/xiaowa-1.3.15-release.apk) · [SHA-256](artifacts/xiaowa-1.3.15-release.apk.sha256)，48,191,193 字节，versionCode 24，包名 `cn.xiaowo.app`。沿用1.3.14的既有证书，支持同签名旧版覆盖升级；本轮未安装、未清数据。

包含活动概览连续长页、图表和兴趣标签、四工作区统一透明材质、系统式偏好开关、服务目录与课程提醒、学业/服务整页滚动，以及提前监听填充、Cookie优先恢复、授权后一次提交与退出/关闭设置取消旧任务。保留悬浮异常提示、页面、聊天和详情弹层。

本次前端645项、后端2024项、Android JVM58项（强制重跑）、构建配置3项通过；隔离设备测试源码编译、release/R8/lintVital、签名及资源检查通过。543项外置素材匹配，APK中537项前端文件与dist逐字节一致。正式服务6个相关源码文件与本地一致，公网只读冒烟通过，无需本轮配套后端部署。

**未做本版真机安装、覆盖升级或真实学校失效重登验收。** 验证码、断网切网、真实WebView/Keystore时序、软键盘与现场数据保留仍需用户后续验收。源码、未提交修改、素材与签名溯源见[整合构建记录](../docs/integration-release-2026-11-17/README.md)。

## 历史源码：2026-11-17 · 本地学校自动恢复入口与安全边界

已统一启动、回前台、联网恢复和运行中断连检测。无保存密码也先复用学校会话；需要密码时才要求本机已授权凭据。在受信学校页提前监听，输入框可用即填充，按钮可用且无验证挑战/错误时再提交一次；人工入口同样允许一次，失败或取消后重开只填不自动提交。未提交失败最多三次（30/60秒退避），已提交或验证码等人工终态不再自动提交。关闭设置、退出和切号使旧任务失效；删除密码成功后允许后续Cookie复用。恢复保留当前页面、聊天与缓存。

下方1.3.14是此前签名包，不含本次1/2/3/5改动；这些修改现已纳入顶部1.3.15整合包。本次只构建安装无网络权限的独立测试包 `cn.xiaowo.vaulttest`，手机WebView/Keystore 35项通过；未覆盖正式APK，未完成真实学校失效重登验收。[对照与本次验证](../docs/school-comparison-2026-11-17/README.md)。

## 历史构建：2026-11-17 · 1.3.14 本地学校自动恢复

[已签名 release APK](artifacts/xiaowa-1.3.14-release.apk)，48.19 MB，versionCode 23，包名及证书与 1.3.13 一致，可直接覆盖升级，无需卸载。包含启动、前台、网络恢复与运行中断连统一恢复、有限重试和退出取消规则。

本次重新运行前端 628 项、Android JVM 58 项、构建配置 3 项，全部通过；Release/R8/lintVital、签名、版本、正式 API 与资源一致性校验通过。**没有进行新版真机安装或真实学校账号测试**，自动测试结果不代表以上现场验收。[构建与校验记录](../docs/school-recovery-release-2026-11-17/README.md)。

## 历史交付：2026-11-11 · 1.3.13 学校连接静默恢复

[签名 release APK](artifacts/xiaowa-1.3.13-release.apk)，48.18 MB，versionCode 22，同既有签名。未保存密码也会先恢复手机已有学校会话；需要密码时沿用主动授权的本机填充。自动恢复保留主界面和聊天，修复提前提示重验、重复提交及后台取消时登录记录丢失的问题。

前端 580 项、Android 单元 55 项、真机隔离测试 30 项全部通过。已同签名覆盖安装至 Huawei PLA-AL10，设备确认 1.3.13/code22；原账号、历史与本机资料保留，教务和青春科大显示已连接。没有部署后端、卸载正式应用或清除其数据。

后续问题正在调查：用户手动输入密码并勾选后仍显示未开启。当前源码补充保存失败原因和学校表单兼容，但首次保存真机测试尚未执行，不代表已修复现场问题；[调查和验证边界](../docs/school-autofill-save-investigation-2026-11-11.md)。手机仍为上述已交付版本。

[实现、验证边界和包体校验记录](../docs/school-recovery-release-2026-11-11/README.md)。

## 历史交付：2026-11-10 · 1.3.12 本机学校自动登录

[签名 release APK](artifacts/xiaowa-1.3.12-release.apk)，48.17 MB，versionCode 21。沿用既有签名，已保留数据覆盖安装至 Huawei PLA-AL10；设备版本及 MainActivity 进程已确认。

首次学校密码登录时主动勾选「在本机保存账号并自动登录」，后端核验同一真实学号成功后，才用独立 Android Keystore 密钥加密保存。学校连接明确失效时在前台自动尝试一次，遇验证码/错误转人工，不因普通网络故障反复登录。“我的”可关闭并删除；明确退出/切号会清除密码、学校会话和旧个人缓存。密码不传给小蛙后端。

包含此前所有界面调整：6px 毛玻璃、页面连续切换、默认折叠查询过程与来源、深浅主题适配。前端 559 项、原生 55 项、独立包真机合成测试 16 项、构建配置 3 项全部通过，release 构建及玻璃 CSS 校验通过。真实学校账号及短信由用户自行验收；测试未读取或清除现有用户数据。

[实现、验证与 APK 校验信息](../docs/school-autofill-2026-11-10/README.md)。

## 上一版：2026-11-10 · 1.3.11 云间闲趣背景

[签名 release APK](artifacts/xiaowa-1.3.11-release.apk)，45.86 MB，versionCode 20。包含全部近期客户端改动与默认云间闲趣壁纸，支持纯色、自选图片、本机保存及深浅主题。已覆盖安装至 Huawei PLA-AL10，保留数据。503项测试通过。

[发布记录](../docs/cloud-wallpaper-2026-11-10/README.md)。

## 上一版：2026-11-10 · 1.3.9 统一选框与课表刻度

[签名 release APK](artifacts/xiaowa-1.3.9-release.apk)，versionCode 18。统一所有下拉选框，并修复课表底部 22:00 / 22:15 标签重叠。全量前端 500 项通过；端点回归与学业测试 29 项通过。

[发布记录](../docs/ui-release-2026-11-10/README.md)。

## 上一版：2026-11-10 · 1.3.8 全局柔黄界面

[签名 release APK](artifacts/xiaowa-1.3.8-release.apk)，35.78 MB，versionCode 17。使用当前全部客户端源码构建，已覆盖安装至连接的 Huawei PLA-AL10，保留原数据，冷启动通过。

全局柔黄背景、本地 MiSans、彩色活动卡片、装饰筛选菜单与课程毛玻璃浮窗；背景图片继续留空。前端 500 项、原生 39 项、构建配置 3 项通过。

[发布和真机记录](../docs/ui-release-2026-11-10/README.md)。

## 上一版：2026-11-07 · 1.3.7 实际移动界面

[已签名 release APK](artifacts/xiaowa-1.3.7-release.apk)，约 31.20 MB，versionCode 16；保持正式 HTTPS 域名和现有证书，可覆盖安装 1.3.6，勿先卸载。此版来自实际 React 应用源码，没有把独立设计演示打包进 App。

活动按学校 module 显示德智体美劳分支，旧无分类缓存显示未分类，成功刷新后更新；课程只保留课名、学分、点评，点名称查看实际排课。成绩与方案更紧凑，周课表、单一问答和原始奶蛙继续使用。输入保持 16px，普通操作区不小于 44px。

[验证、截图及部署状态](../docs/real-mobile-compact-2026-11-07/README.md)。本轮尚未做真机覆盖安装和本人账号验收。

## 上一版：2026-11-05 · 1.3.6 正式域名与 API-only

[`artifacts/xiaowa-1.3.6-release.apk`](artifacts/xiaowa-1.3.6-release.apk)，**31.20 MB**，已签名，内置 `https://xn--fiqy8y78zk5k.com/api/v1`（中科奶蛙.com）。签名证书与现有安装一致，请直接覆盖安装，**不要卸载或清除应用数据**。登录凭据和本机缓存只允许从既有 IP API 迁移到这个固定正式域名，学校会话期限不因换地址延长。

服务器已配置 `XIAOWO_API_ONLY=true`：停止公开网页、浏览器 Cookie 登录和页面静态资源，保留 APK 的完整业务服务，包括学校 `mobile/authorize → exchange`、refresh/upgrade、连接检查、问答 SSE、学业/活动、历史与数据删除。`frontend/` 仍是 APK 必需的界面源码，`xiaowo_web/` 仍是完整后端；只移除服务器网页托管，不删除这些共用能力。

服务器部署、网页清理及正式域名/旧 IP 的公网手机 API 冒烟已通过，见[部署验收记录](../docs/apk-domain-release-2026-11-05/README.md)；尚未做真实学校账号和真机覆盖安装迁移验收。自动测试不保证学校会话永久有效，学校要求重验时仍需人工登录。

配置 JDK 21、Android SDK 和受保护的既有签名后，在仓库根目录运行：

```bash
XIAOWO_MOBILE_API_BASE=https://xn--fiqy8y78zk5k.com/api/v1 npm run build:release --prefix mobile
```

签名密钥不能提交进仓库；未配置签名时构建产生 `*-unsigned.apk`，不可作为本页的已签名交付包分发。界面已随 APK 打包，服务器停止网页不影响其显示。

## 上一版：2026-11-05 · 1.3.5 活动缓存与学校会话保留

[`artifacts/xiaowa-1.3.5-debug.apk`](artifacts/xiaowa-1.3.5-debug.apk)，**39.01 MB**，同签名覆盖安装，直连现有 HTTPS 后台。活动列表先显示本机缓存，15 分钟新鲜、最多保存 30 天；手动刷新、详情按点击获取，慢课表不阻塞活动。按本轮用户确认，正常关闭/重开保留独立学校 WebView 会话，手动退出时清理；学校仍可要求重新验证，不保存或代填学校密码。

前端 474 项、原生 36 项测试和构建通过；尚未做真机安装与学校会话跨重开实测。后端路由评估、部署与完整验证见[本次发布记录](../docs/campus-reliability-2026-11-05/README.md)。手机必须安装新包，服务端更新不能替换 APK 内的界面与原生登录桥。

## 上一版：2026-11-02 · 1.3.4 APK 优先恢复与按页同步

[`artifacts/xiaowa-1.3.4-debug.apk`](artifacts/xiaowa-1.3.4-debug.apk)，**39.12 MB**，沿用既有 debug 签名，可覆盖安装。先显示本机身份与缓存，冷启动保留一次学校恢复，短时间回到前台复用检查结果；课表、成绩、培养方案和青春科大按打开的页面同步。既有凭据与缓存期限保持不变，保留原始奶蛙素材、动作和原声。

前端 456 项、后端 1825 项测试通过。真机尚未复测，用户选择先交付 APK；新主机部署与公网冒烟已通过，原生 31 项测试与最终部署结果见[本次发布记录](../docs/school-restore-release-2026-11-02/README.md)。

## 2026-11-01 · 1.3.2 轻量问答

[`artifacts/xiaowa-1.3.2-debug.apk`](artifacts/xiaowa-1.3.2-debug.apk)，39.00MB，同签名，可覆盖安装，直连现有HTTPS后台。选课与大表默认两条摘要，详情可筛选、展开和追问；字号与间距更轻，系统返回先关详情。415项前端、1727项后端测试通过，浏览器及构建已验收，未真机安装。手机需安装新版才能更新内置界面。[完整记录](../docs/light-results-release-2026-11-01.md)。

# 小蛙助手 Android App

客户端现名“小蛙助手”，默认采用用户选定的奶家口袋界面，保留科大蓝与深浅色切换。技术命名、包 ID 和产物文件名保留兼容。见 [奶家口袋交付记录与截图](../docs/xiaowa-family-pocket.md)。

Android 图标及启动页共用 `drawable/xiaowa_mark.xml`。其中的 `drawable-nodpi/naiwa_portrait.webp` 与前端 `naiwa/portrait.webp` 字节一致，来自握石竹 / yugh6 的经典奶蛙待机帧。它保留原比例并裁去透明边距，随外置素材包恢复。详见[素材来源](../frontend/public/naiwa/THIRD-PARTY-NOTICES.md)。

同一 React 前端与 Capacitor 7.6.9 工程。APK 内只有网页资源、Android 容器和原生登录桥；不包含 Python、模型、向量库或学校凭据。iOS 尚未实现原生桥，不能把 Android 验证结果视作 iOS 支持。

## 历史版本：学业课表与成绩修复 1.2.4（2026-10-29）

[`artifacts/xiaowa-1.2.4-debug.apk`](artifacts/xiaowa-1.2.4-debug.apk)，38.99 MB，沿用原签名直连现有HTTPS后台。课表采用精确排课与官方校历、成绩采用教务统计；实验课共课教师归并、长列表可展开；点刷新会重新读取学校。保留奶蛙互动和安迪原声。当前ADB未连接，包已构建但未真机安装。见[验证与部署记录](../docs/academic-fix-release-2026-10-29.md)。

## 上一版：戳肚子“安迪”原声 1.2.3（2026-10-29）

[`artifacts/xiaowa-1.2.3-debug.apk`](artifacts/xiaowa-1.2.3-debug.apk)。用户反馈 1.2.2 的合成戳肚子音在手机上没有听到，并指定使用奶蛋“安迪”；本版改为完整 1.609 秒原声，移除合成音分支。只借用音频，角色仍只有奶蛙。自动互动、声音总开关、后台暂停与已部署课程点评修复均保留。前端 305 项测试通过，验证与包体信息见[记录](../docs/pet-feedback-course-review-2026-10-29.md)。

## 上一版：业务互动与课程点评 1.2.2（2026-10-29）

[`artifacts/xiaowa-1.2.2-debug.apk`](artifacts/xiaowa-1.2.2-debug.apk)，39.20 MB，直连现有 HTTPS 后台，已覆盖安装连接的手机。戳肚子改 180ms 弹性音；提问、回答完成、失败、切页触发不同动作与短音效，总开关仍可关闭，后台不补播。服务端已修复“点评我培养方案课程中的‘图论’”误取全量方案的问题。前端 305 项、后端 1,399 项测试通过；真实公开评课调用已验证，手机新声音听感待用户反馈。见[完整记录](../docs/pet-feedback-course-review-2026-10-29.md)。

## 上一版：奶蛙动效与声效修复 1.2.1（2026-10-29）

[`artifacts/xiaowa-1.2.1-debug.apk`](artifacts/xiaowa-1.2.1-debug.apk)，38.98 MB，直连 `https://150.158.32.37/api/v1`，沿用既有签名覆盖安装。修复应用手动关闭“减少动画”仍受系统设置强制关闭的问题；静态模式明确提示“不播放动作”，互动菜单可一键恢复。保留用户主动选择，不重置偏好。Canvas 无法初始化或绘制时改用同一套原始 PNG 逐帧播放。

449 个原始 PNG 与完整 422 帧大笑保持不变；原声增加至 5 段，菜单增加至 9 个动作，按头、招呼、跳跃、晃动、歪头等主动互动均有对应原声。自动问答反馈继续静音；开启声音时以招呼动作试听。277 项前端测试及 Android 构建通过，已覆盖安装连接的手机。细节、哈希与验收边界见[修复记录](../docs/floating-naiwa-fix-2026-10-29.md)。

## 上一版：应用内悬浮奶蛙 1.2.0（2026-10-29）

[`artifacts/xiaowa-1.2.0-debug.apk`](artifacts/xiaowa-1.2.0-debug.apk)，直连 `https://150.158.32.37/api/v1`，沿用既有 debug 签名以覆盖安装。奶蛙在问答、学业、个人页与 App 登录过渡中保持独立悬浮，可拖动、按头、戳肚子、双击完整大笑、休息、隐藏和召回。声音默认关闭；“我的 → 奶蛙桌宠”可设置。学校原生认证页面保持独立。

完整保留 449 个原始 PNG、422 帧大笑和 3 段原声。用户已取消旧 25 MB 目标，构建不再压缩动作帧以满足体积限制；仍执行 HTTPS 和私有文件扫描。构建前自动核验所有原始素材哈希。当前实测结果、包体与 SHA-256 见[本版交付记录](../docs/floating-naiwa-release-2026-10-29.md)。

构建：设置 JDK 21 与 Android SDK 后，在仓库根目录运行 `XIAOWO_MOBILE_API_BASE=https://150.158.32.37/api/v1 npm run build:debug --prefix mobile`。需要 Python 3 核验素材。普通构建使用已纳入工程的素材；只有重新同步原档案时才运行 `python3 mobile/scripts/build-pet-assets.py --source <预览目录>/assets`。未配置正式 release 签名，本轮交付可安装 debug 包。

## 上一版：登录加载、长登录态与截图（2026-10-28）

[`artifacts/xiaowa-login-update-debug.apk`](artifacts/xiaowa-login-update-debug.apk)，约17.12MB，直连现有 HTTPS 后台，可覆盖上一版。新增学校登录加载阶段与15秒慢加载提示/手动重试，允许主界面及学校窗口截图，移除登录后一次重复身份请求。后台新学校令牌为30天绝对期限，旧令牌不延期、学校可提前使会话失效。单测/构建通过，用户选择先拿 APK，实际手机速度和系统截图尚未复测。见 [验收、SHA-256 与部署记录](../docs/mobile-login-update-2026-10-28.md)。

## 个人缓存与青春科大（2026-10-29）

Android PersonalData使用独立Keystore AES-GCM密钥及no-backup原子文件，单账号最多1MiB、每项最多30天。启动从受保护的账号描述恢复只读缓存，后台验证和刷新。课表/成绩/方案/Young刷新间隔为30分钟/24小时/7天/15分钟；真实采集时间不因服务端缓存命中而重置。浏览器只保留页面内存。

退出、换号、明确设备撤销会清本机并作废写入lease；学校连接过期保留只读缓存。原生owner、lease与JS响应代次共同防止旧账号/退出后的晚到结果重新落盘。学校Cookie、Young token和CSRF不进入个人数据快照。

后端资源按账号/连接代次/资源/学期加密缓存，硬上限24小时；并发课表与成绩聚合使用single-flight。`GET/DELETE /api/v1/data/cache`用于元数据与独立缓存删除，`DELETE /data/preferences`删除显式偏好；不删除手动日程或历史。聊天删除覆盖关联在线副本。迁移脚本默认只读dry-run，必须先加密备份，不能将未知年龄旧快照标成今天。

青春科大页面为`GET /api/v1/academic/young`；问答使用`get_my_young_overview`/`get_my_young_pending`，正在报名列表使用`query_activities`。待参与不是完整历史，空结果/临时不可用/认证失败分别提示，不用公共网络猜测个人信息。

学校若提供面向本应用的 OAuth/OIDC 客户端注册，则改用 AppAuth + PKCE，移除学校 Cookie 读取与托管。现阶段不尝试把自定义学校 SSO 改造成 App 的 CAS callback。

隐私草案见 [PRIVACY.md](PRIVACY.md)，设计与实施记录见 `../docs/superpowers/`。

实现依据：[Android WebView 独立进程数据目录](https://developer.android.com/reference/android/webkit/WebView#setDataDirectorySuffix(java.lang.String))、[Capacitor Cookies](https://capacitorjs.com/docs/apis/cookies)、[Capacitor 安全公告 GHSA-rvm3-566m-v7fv](https://github.com/ionic-team/capacitor/security/advisories/GHSA-rvm3-566m-v7fv)。
