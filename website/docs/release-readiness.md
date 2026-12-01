# 官网内容与下载资源交付记录

## 当前状态：2026-11-18 已正式发布

官网已于 **2026-11-18 12:24:56 CST** 发布至 [中科奶蛙.com](https://xn--fiqy8y78zk5k.com/)。用户已审阅官网及裁剪后的22张真机图，明确授权推送现有服务器，并确认运营署名“小蛙助手项目组”、支持和隐私/删除邮箱 [211277318@qq.com](mailto:211277318@qq.com)。此前待批准状态已解除，以下当前状态优先于后文历史准备记录。

[1.3.15 APK](https://xn--fiqy8y78zk5k.com/downloads/xiaowa-1.3.15-release.apk) 已公开下载，公开日期为2026-11-18，构建日期仍为2026-11-17。已补齐[独立隐私说明](https://xn--fiqy8y78zk5k.com/privacy.html)，核对DeepSeek与阿里云百炼实际接口、身份/问答/检索数据范围、保存期限、备份任务及日志轮换。已确认一台设备安装1.3.15，但覆盖升级、真实学校会话失效重登、验证码、网络切换和多机型测试仍未完成；本次公开发布没有将这些项目改为已验收。

| 发布项目 | 本次结果 |
| --- | --- |
| Release ID | `website-20261118T042900Z` |
| 上线时间 | 2026-11-18 12:24:56 CST |
| 发布文件 | 92个，共55,462,666字节 |
| 内容与构建检查 | `release:check`、build通过 |
| 自动化验证 | 下载测试17项通过，Sites测试4项通过 |
| 服务变更 | nginx reload；API进程未重启 |

公开包以白名单收录运行文件和已核验APK；APK不进入开发用public/dist，单独加入发布归档downloads目录。原始截图、内部清单、源码、环境配置与历史演示图不公开。实际部署结果、备份及回滚见[部署记录](deployment-2026-11-18/README.md)。

## 历史记录：初始本地准备阶段

以下保留初始准备阶段的取证与当时的缺口，不表示当前仍等待授权或尚未上线。公开批准、运营署名、联系渠道、隐私正文与下载地址已按上文完成；旧截图描述仅适用于当时的合成演示素材，当前公开图集为获授权的22张真机截图。

初始核对日期：2026-11-18。当时仅获授权建设本地网站，尚未获得正式上线或公开APK/素材文件的授权。官网页面、内容和本地下载已实现；在该准备阶段未修改 App、操作服务器、发布或提交 Git，候选 APK 不进入 public 或 dist。

### 当时的字段与消费约定

- `content/resources.json`：App平台信息、实测APK元数据、当地构建日期与文件时间、公开状态、本地预览下载路由、文档入口。
- `content/privacy-summary.json`：可展示的隐私摘要，`status=draft`，正式政策URL与未补齐字段保持`null`。
- `content/support.json`：`publicContact=211277318@qq.com`、`status=contact_provided`；区分App内回答反馈、自助数据操作和人工联系渠道。
- `content/guide.md`：对应候选版本的普通用户指南。
- `content/changelog.md`：1.3.15候选构建与11-17独立问答服务更新说明。

`resources.json`中的`apk.localPreview.repositoryRelativePath`以主仓库根目录为基准。已由仅监听回环地址的本地预览服务器显式提供`/__local-downloads/xiaowa-1.3.15-release.apk`，且只允许manifest指定文件。不要开放整个仓库、`mobile/artifacts/`目录或任意路径下载。

公开构建必须忽略`localPreview`，且不能把它回退成公开下载地址。只有`publiclyApproved=true`并且`publicUrl`已确认时，才将公开APK下载作为启用按钮。不要把候选APK复制进网站公开目录。静态页面可展示版本、平台和大小，但`publishedAt=null`时不得把`builtOn`或`fileModifiedAt`标为发布日期。

内容清单保留`/content/*`逻辑标识；页面通过构建导入源内容，在可关闭的阅读弹窗内展示，不将未部署的路径当作链接。不要为了填满卡片捏造邮箱、群号、用户数、正式发布日期、商店地址或iOS链接。

### 初始APK复核证据

文件：`mobile/artifacts/xiaowa-1.3.15-release.apk`。使用本机Android SDK 35.0.0的`aapt dump badging`与`apksigner verify --print-certs`，并以Python读取文件大小、mtime和SHA-256。

| 项目 | 本轮结果 |
|---|---|
| 标签 / 包名 | 小蛙助手 / `cn.xiaowo.app` |
| versionName / versionCode | `1.3.15` / `24` |
| minSdk / targetSdk | `28` / `35` |
| 大小 | 48,191,193字节（48.19十进制MB） |
| SHA-256 | `0cf477ab2861e332a26f34e84c998cd16cecd4d8642f9b7c414475c3efb4ab34` |
| 文件mtime | 2026-11-17T17:03:19.505299+08:00 |
| 签名验证 | 通过 |
| 证书SHA-256 | `d69536a1eb923ef1bdec984c3c7db74ea9688113c169998f78e2df44b5b12a1d` |
| 证书DN | Android Debug历史安装身份；APK本身为不可调试release构建 |
| 公开发布日期 / 公开批准 | 初始核对时未确认 / 未批准；当前状态见本文顶部 |

`aapt`包信息没有`application-debuggable`标记，源码release设置`debuggable false`，原构建验证记录同样为false。该包满足同包名/同签名覆盖升级条件；已只读确认一台设备当前安装此版本，覆盖升级及现场数据保留仍无本版验收证明。

2026-11-18 10:09:45 +08:00，本轮执行只读`adb shell dumpsys package cn.xiaowo.app`，实际返回`versionCode=24 minSdk=28 targetSdk=35`和`versionName=1.3.15`，系统记录的`lastUpdateTime=2026-11-17 17:16:02`。仅确认当前连接的一台设备已安装该版本，没有执行安装、启动应用、操作界面或真实学校登录。此证据更新当前安装状态，不把历史构建时未安装的记录改写成“当时已验收”。设备更新时刻也不是公开发布日期。

主要证据：

- [整合构建记录](../../docs/integration-release-2026-11-17/README.md)：第3行包信息，第11–14行整合内容，第44–50行签名、升级与真机边界。
- [构建验证数据](../../docs/integration-release-2026-11-17/validation.json)：版本、大小、签名；`device_installation=false`只表示该次构建任务未安装，是历史快照，当前安装状态以上述11-18只读设备结果为准。
- [包体badging记录](../../docs/integration-release-2026-11-17/apk-badging.txt)：第1–7行版本、SDK与标签。本轮直接读取实际APK再次一致。
- [问答服务记录](../../docs/qa-release-2026-11-17/README.md)：第47行起为后端部署和公网验收；不等同APK对外发布。

### 初始使用指南与隐私摘要来源

- [MobileLoginPage](../../frontend/src/components/MobileLoginPage.tsx)：匿名体验与学校登录按钮。
- [ProfileWorkspace](../../frontend/src/workspaces/ProfileWorkspace.tsx)：刷新个人数据、连接恢复、设置与数据入口。
- [SchoolAutofillSetting](../../frontend/src/workspaces/SchoolAutofillSetting.tsx)：默认未保存时的说明、状态与关闭删除操作。
- [DataManagement](../../frontend/src/data/DataManagement.tsx)：缓存、历史、偏好与退出所有设备的名称及范围。
- [PetControls](../../frontend/src/mascot/PetControls.tsx)：互动动作、声音、减少动画、收起召回。
- [ChatWorkspace](../../frontend/src/workspaces/ChatWorkspace.tsx)：第472–505行回答反馈类型与提交入口。
- [隐私草案](../../mobile/PRIVACY.md)：2026-11-11草案，不作为已经完成审核的公开政策；需按11-17恢复逻辑重新核对完整正文。

摘要没有照搬旧草案中具体自动重试时间与“不定时检查”措辞。保存期限因正式正文仍待运营者核对而未在网站摘要逐项承诺；这不是删除现有草案约定。正式页面上线前需公布完整政策及相应保留期限。

### 联系渠道核查历史

续建确认：用户已指定公开联系邮箱 `211277318@qq.com`，已显示在页脚并接入 `mailto:`。后续可能补充渠道；运营主体和专用隐私联系用途仍未指定。以下保留此前源码核查结果。

已检查当前`README.md`、`mobile/README.md`、`mobile/PRIVACY.md`、开发指南、前端设置/品牌/反馈组件，以及`frontend/src`、`mobile`、`docs`中明确的`mailto:`、支持邮箱、反馈邮箱、联系邮箱、QQ群、微信群、Telegram和Discord声明。没有找到已指定给小蛙用户支持的公开邮箱、群或人工反馈页面。

`mobile/PRIVACY.md`第57行仍为“运营主体：待填写。隐私/删除请求联系渠道：待填写。正式服务地址：待填写”。Git作者地址、远端仓库地址、学校服务联系人或个人资料不能自动转作用户支持渠道。

有源码证据的现有入口是回答内反馈与“数据与设备”自助操作；前者不代表人工客服承诺，后者不替代隐私或备份删除请求的人工渠道。

### 当时的发布准备清单（已由当前发布记录更新）

1. 确认公开APK版本、公开下载托管地址与发布日期，补齐该版真机/真实学校恢复验收结论。
2. 公开用户支持邮箱已补齐；运营主体、隐私与删除请求渠道仍需确定。
3. 对齐11-17代码的正式隐私正文，并确认模型服务提供方、地区、政策链接和数据保留说明。
4. 核实奶蛙角色、动作、声音及壁纸的官网展示和公开分发许可；本地来源记录不等于额外授权。
5. 产品截图已从真实 App 界面准备并标明演示数据，无真实姓名成绩；正式发布时保留该说明。
6. 取得本次实际公开上线/公开文件的授权后，再执行网站发布与下载启用。

以上是本地准备阶段的历史清单。该阶段只完成本地预览，后续已按用户授权完成本次公开部署；仍未完成的真机测试范围见本文顶部。
