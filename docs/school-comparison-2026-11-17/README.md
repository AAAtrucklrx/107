# 小蜗与“我的科大”：自动填充和连接恢复对照

## 选定方案实施更新（2026-11-17，聊天中的1、2、3、5）

已提前安装表单监听，输入框可用即填、按钮可用再提交；无保存密码也先复用Cookie；已授权人工入口允许一次提交，重开/失败/取消不重复提交。统一控制器与后端同账号核验继续生效。删除密码取消旧任务，后续仍可复用Cookie。未实施第4项跨重启失败标记。

修改入口：`controller.ts` 的 `recoverSchool/start/disableAutomaticLogin/exchange`；原生 `SchoolBrowserSession.installAutofill/configureAutofill`；`school_autofill.js` 的 `fields/inspect/receive/onSubmit`。人工入口参数经 `SchoolLoginPlugin → SchoolProcessClient → SchoolLoginActivity` 传递，和隐藏窗口标志分开。密码仍只通过本机受信主框架消息传递，沿用Keystore及保存授权。

```mermaid
flowchart LR
    A[统一入口发现学校失效] --> B[打开学校页复用Cookie]
    B -->|已有会话| G[后端核验同一学校身份]
    B -->|出现密码表单| C{本机授权且账号匹配?}
    C -->|否| H[保留当前页面，提示人工连接]
    C -->|是| D[输入框可用即填充]
    D --> E{按钮可用、无挑战错误、预算允许?}
    E -->|是| F[自动提交一次]
    E -->|超时或需人工| H
    F -->|学校落地| G
    F -->|失败或取消| H
    G -->|身份与会话确认| I[连接成功，刷新状态]
```

验证：前端54文件/644项、类型检查、Android JVM 58项、后端2024项通过；隔离手机WebView/Keystore **35项全部通过**。改前设备复现3项失败，改后对应通过：无密码Cookie恢复、提前手动提交保存、人工入口自动提交。新增禁用按钮先填后交通过。设备使用合成页面、无网络权限，身份确认由合成回调模拟；**不代表真实学校失效重登已通过**。Gradle设备安装最初超时，改用普通ADB安装独立测试包并执行相同Instrumentation用例成功。证据见 [implementation-validation.json](implementation-validation.json) 及 `implementation-*.log`。正式APK版本和更新时间未变；MyUSTC源码未修改；无服务器部署、发布、Git提交或推送。

---

**以下是实施前的原始调研快照，旧策略、待选项和失败数仅用于对照；当前结果以上方更新为准。**

核验日期：2026-11-17（Asia/Shanghai）。这是当前源码、安装包元数据、本次运行和测试的报告；历史文档只用于寻找线索。

**先给结论：小蜗已有集中恢复入口，不能再按旧文档描述成“只有手动重登”。我的科大也不是无条件、永不失效的自动登录。两者都分为复用会话、填表、提交和确认结果，但触发器、授权门槛、确认标准明显不同。**

本轮按用户已明确的要求修复两处控制器状态错误。涉及提前填充、人工入口自动提交、无凭据自动复用 Cookie 的产品选择仍未实施，等待用户取舍。另发现一项真实 WebView 隔离测试失败，见后文；本报告不宣称登录链路全部验证通过。

## 1. 对比对象和证据等级

| 对象 | 本次确认的版本/位置 | 确认范围 |
|---|---|---|
| 小蜗开发源码 | `107_repo`；基准 HEAD `edd5c5a7e7a5098563fbeae0e9edc94f4bd74cfc`，叠加进入本轮前已有的未提交修改 | 本报告分析当前工作文件，不能把 HEAD 当成当前全部源码；原有恢复改动不是本轮新实现 |
| 小蜗正式安装 | `cn.xiaowo.app`，1.3.14 / code 23；设备报告最近更新 2026-11-17 13:35:22 | 本轮未覆盖安装；安装包不包含本轮后续修改 |
| 小蜗预览安装 | `cn.xiaowo.app.preview`，1.3.14 / code 23 | 只核对版本；实际冷启动观察使用正式安装 |
| 我的科大源码 | [feixukeji/MyUSTC](https://github.com/feixukeji/MyUSTC/tree/ccc1e8a1ae7960eb8b8297827ee5bf640abb2263)，本次直接 clone；HEAD `ccc1e8a1ae7960eb8b8297827ee5bf640abb2263` | `app/build.gradle.kts` 为 5.1.2 / code 32；工作树未修改 |
| 我的科大安装包 | `com.feixu.myustc`，5.1.2 / code 32；设备报告最近更新 2026-10-30 22:20:45 | 从设备只读提取 APK；SHA-256 `0748f7c8fdf65ba427db2fa561d2f03ce66a2940ab2eafbd74703be6d422faf6` |
| 排除的对象 | `调研/traintime_pda`，BenderBlog/traintime_pda，watermeter 1.6.7+51 | 明确是西电项目，不是本次“我的科大”；`app.cn.edu.ustc.portal` 也不是本对照包 |

官网 [我的科大](https://myustc.feixu.site/) 的产品名、仓库的包名/资源、设备的包名/版本相互吻合。安装包 DEX 还能找到 `fillPasswordAwait` 所用观察器脚本片段、`submitBtn.click()`、`myustc-autofill-hint`。这是相关实现存在的旁证，**不是整包与公开提交逐字等同的证明**。学校 URL 在 Android 资源中，DEX 字符串未命中不代表 URL 不存在。机器可读记录：[reference-identity.json](reference-identity.json)。

下文标记含义：**源码**=本次读到的实现；**DOM 实验**=执行真实脚本、使用合成网页；**设备隔离测试**=实际手机 WebView/Keystore，但无真实学校网络；**真机观察**=已安装应用的真实学校访问。前三者不能替代第四者的完整登录验收。

设备为华为 PLA-AL10，测试报告 Android 12，当前 WebView 为 `com.huawei.webview` 114.0.5.302。账号、密码、Cookie、成绩明细和带身份的截图均不进入本报告附件。

## 2. 我的科大现状流程

```mermaid
flowchart TD
    A[启动 MainActivity 或进入课表/考试页面] --> B{AutoSync 开启?}
    B -- 否 --> U[等待手动同步或打开学校入口]
    B -- 是 --> C[创建对应 Browser / 页面自己的 EmbeddedSync]
    U --> C
    C --> D[WebView 请求教务入口，复用 Cookie]
    D --> E{重定向到 CAS 登录页?}
    E -- 否 --> K[学校首页/成功地址触发导航回调]
    E -- 是 --> F[进度到 100 且当前 URL 前缀匹配]
    F --> G[读取 SharedPreferences 并解码密码]
    G --> H{有本地账号?}
    H -- 否 --> I[准备输入框；可见时请用户填写和确认]
    H -- 是 --> J[注册 MutationObserver，等待子节点变化且 submitBtn 存在]
    I --> L[填写账号密码]
    J --> W[等待 50 ms]
    W --> L
    L --> M[调用学校 submitBtn.click 自动提交]
    M --> N{学校下一步}
    N -- 短信/验证 --> O[学校网页继续交互；无自动完成验证码机制]
    N -- 检测到 ant-alert-message --> I
    N -- 成功重定向 --> K
    O --> K
    K --> P[目标学校页面取数；导入课表/考试并更新本地文件]
    C -. 全隐藏 EmbeddedSync 60 秒仍未完成 .-> Q[停止该次加载并报告超时]
```

主要源码：[MainActivity.kt](https://github.com/feixukeji/MyUSTC/blob/ccc1e8a1ae7960eb8b8297827ee5bf640abb2263/app/src/main/java/com/feixu/myustc/MainActivity.kt)、[Browser.kt](https://github.com/feixukeji/MyUSTC/blob/ccc1e8a1ae7960eb8b8297827ee5bf640abb2263/app/src/main/java/com/feixu/myustc/Browser.kt)、[StudySystemEmbeddedSync.kt](https://github.com/feixukeji/MyUSTC/blob/ccc1e8a1ae7960eb8b8297827ee5bf640abb2263/app/src/main/java/com/feixu/myustc/StudySystemEmbeddedSync.kt)。

- `MainActivity.onCreate`（约 L132）在 AutoSync 开启时创建隐藏 Browser。本科是考试同步，登录地址回调还会创建成绩 Browser；它不是先请求统一“连接状态 API”。这条启动路径也**不受 EmbeddedSync 的 60 秒超时统一管理**。
- `CourseTableActivity.onResume`（L115）只在该 Activity 第一次 resume 时自动同步；后续 resume 只加载本地课表。`ExamArrangeActivity.onCreate` 自动同步，`onResume` 读取本地考试；下拉刷新和菜单另可同步。主界面 `OneFragment.onResume` 刷新本地信息。不能概括成“每次回前台都会重新登录”。
- `Browser.onProgressChanged`（L344）在进度达到 100、`pageFinished=false`、登录 URL 前缀匹配时读取凭据并安装脚本。`fillPasswordAwait`（L715）只监听后续 `childList/subtree`，检测到按钮后等 50ms 再填表和点击。它没有安装时立即检查已有表单，也不先检查按钮可用性或验证码。
- `inputPassword`（L623）是在用户点击确认时写本地账号密码，**写入早于学校验证成功**；`fillPassword`（L696）直接填充并提交。`Encrypt.encryptPassword` 使用 XOR 混淆，不是小蜗的 Keystore 方案，本轮不借用该存储实现。
- `Browser.onPageStarted`（L269）匹配学校首页、研究生首页或 CAS 成功地址后调用 `callbackWhenLogin`，这是导航信号；课表/考试同步的完成则由 `importCourse/importExam` 的导入回调确认。二者都不等同于小蜗的后端受保护接口及账号一致性验证。
- `StudySystemEmbeddedSync.sync/start/finish`：同一实例 `syncing` 去重。保存过凭据时可隐藏同步；手动同步先等待，3 秒后显示 WebView。无凭据时可直接显示。全隐藏路径 60 秒超时；可见路径没有同等全程期限。不同页面、启动隐藏 Browser 之间没找到全应用单一登录锁。
- 错误识别主要是任意 `ant-alert-message` 转“账号或密码错误”、DNS/网页错误处理和导入失败；不能严格区分密码错误、验证码、断网、学校 5xx。脚本会尝试勾选出现的信任设备 checkbox，但不会自动完成短信。
- `SettingsAdapter` 的 RemoveAccount 只删除本地凭据；ClearCache 才单独清 Cookie/WebStorage。未发现统一退出代次使所有 Browser/定时回调作废；已创建 Browser 的内存凭据不随删除设置自动清除。这个缺口是源码推断，未在真实账号上做删除/切号破坏性实验。
- 全源码检索没有找到针对上述登录链的 `ConnectivityManager`/`NetworkCallback` 网络恢复监听、全局 401 拦截器或后台服务调度。隐藏 WebView 是界面不可见，不能说它是可靠的系统后台恢复任务。

## 3. 小蜗现状流程（本轮修改前）

```mermaid
flowchart TD
    A[冷启动/回前台/网络恢复/定时观察/接口明确报学校失效/手动刷新] --> B[MobileLoginController.checkConnections 合并请求]
    B --> C{有设备身份且网络/前台允许?}
    C -- 无设备身份 --> L[登录页；不自动恢复陌生学校账号]
    C -- 离线 --> O[保留有效本机身份和缓存，等待联网]
    C -- 后台 --> Z[不启动隐藏学校恢复，等待前台]
    C -- 是 --> D[必要时轮换设备令牌，读取设备会话]
    D --> E[后端探测教务并尝试现有学校会话恢复]
    E -- 连接有效 --> S[已确认学校连接，保留当前页面]
    E -- 服务异常/状态未知 --> Q[暂不可同步或未确认；保留缓存，不提交密码]
    E -- 明确 reconnect_required --> F{已授权且有本机有效凭据，预算允许?}
    F -- 否 --> H[提示手动学校验证]
    F -- 是 --> G[独立学校进程的隐藏 WebView，20 秒期限]
    G --> I[打开 CAS service 入口，先由已有 Cookie 重定向]
    I -- 到教务落地页 --> V[只得到 landed 信号]
    I -- 到登录表单 --> J[主文档 onPageFinished 后安装脚本]
    J --> K[立即检查并监听表单；限定 HTTPS/主框架/URL/nonce/账号/授权]
    K -- 验证码/错误/不可用 --> H
    K -- 表单可用 --> M[本机填入账号和密码]
    M --> N{本次是隐藏自动恢复?}
    N -- 否 --> U[等待用户点击学校登录按钮]
    N -- 是 --> T[最多一次自动点击；重复事件不能重复提交]
    U --> V
    T --> V
    V --> W[白名单 Cookie 经 authorize/exchange 交后端核验真实身份]
    W -- 身份一致且学校可用 --> X[原子保存设备令牌；确认成功；按授权保存密码候选]
    X --> S
    W -- 失败/身份不一致 --> H
    G -. 未提交的暂时失败，30/60 秒退避，总计最多3次 .-> B
    T -. 已提交但结果未知或需要交互 .-> R[本进程该账号停止自动提交，等待人工]
```

主要源码索引（函数比行号更稳定，工作区已有改动）：

| 文件 | 本次读取的关键函数与职责 |
|---|---|
| [controller.ts](../../mobile/src/login/controller.ts) | `initialize`、`checkConnections/checkOnline`、`restoreSchoolOnce/recoverSchool`、`start/exchange`、`next/cancel/logout/expired`；集中管理身份、检查、自动恢复及代次 |
| [mobile.ts](../../frontend/src/lib/mobile.ts) | `attachMobileLifecycle`：前后台、网络和 60 秒全局观察；原生 activity 状态初读最多两次，每次 2 秒 |
| [api.ts](../../frontend/src/lib/api.ts) | `send.schoolExpired`：只识别 401/409 中明确的学校失效错误码，校验 owner/authEpoch 后发送 `xiaowo:school-disconnected`；设备身份 401 走设备令牌刷新/失效 |
| [SessionProvider.tsx](../../frontend/src/session/SessionProvider.tsx) | 统一订阅事件；个人数据刷新失败也调用同一控制器；`acceptPersonalSession` 按身份管理缓存 |
| [SchoolBrowserSession.java](../../mobile/android/app/src/main/java/cn/xiaowo/app/SchoolBrowserSession.java) | `start/createBrowser/configureAutofill/showStatus/close`：学校页面、消息桥、自动提交状态与成功后保存 |
| [school_autofill.js](../../mobile/android/app/src/main/res/raw/school_autofill.js) | `trusted/fields/inspect/receive/capture`：可信主页面、可见可用表单、填充、点击与密码候选捕获 |
| [SchoolAutofillState.java](../../mobile/android/app/src/main/java/cn/xiaowo/app/SchoolAutofillState.java) | `navigate/accepts/offer/verified/close`：nonce、一次填充、授权和账号一致性 |
| [SchoolSessionService.java](../../mobile/android/app/src/main/java/cn/xiaowo/app/SchoolSessionService.java) | `receive/recover/finishRecovery`：同 UID IPC、一次回复、人工与隐藏窗口互斥 |
| [SchoolProcessClient.java](../../mobile/android/app/src/main/java/cn/xiaowo/app/SchoolProcessClient.java) | `open/recover/close/cleanup/forgetSavedAccount`：generation、关闭进程、持久会话与显式退出清理 |
| [SchoolCredentialVault.java](../../mobile/android/app/src/main/java/cn/xiaowo/app/SchoolCredentialVault.java) | `get/save/forget`：只在学校进程解密，Keystore AES-GCM、noBackup、原子写入 |
| [mobile_auth.py](../../xiaowo_web/api/routers/mobile_auth.py) | `check_connections`：探测学校、复用会话；服务不可用返回 503；账号/会话核验由学校客户端及授权流程完成 |
| [jw_reconnect.py](../../services/jw_reconnect.py) | `reconnect`：受限重定向和学校身份校验；不只看成功 URL |

小蜗先恢复的是自己的设备身份，接着检查学校连接。**有设备身份、填了密码、点击了登录、拿到 landed，均不能单独视为学校已连接。**

特别容易误解的门槛：当前 `recoverSchool` 在开学校页面之前调用 `savedAccount`，原生 `start` 再解密核对。因此即使手机还留有学校 Cookie，**未开启自动登录或没有有效保存密码，也不会启动隐藏 Cookie 恢复**。这是现状，不是本轮建议的新策略。

## 4. 差异表

| 维度 | 我的科大 5.1.2 | 小蜗当前工作源码 |
|---|---|---|
| 冷启动 | AutoSync 默认开启时直接启动隐藏学校 Browser | 恢复设备身份/缓存 → 统一连接检查 → 必要时隐藏恢复 |
| 回前台 | 课表实例首次 resume 自动同步；一般 resume 只读本地数据 | 原生 inactive→active 强制检查；重复 active 通知受冷却限制 |
| 网络恢复 | 未找到专项监听；依赖下一次访问/同步 | 网络恢复唤醒统一控制器，正在检查则记录待处理唤醒 |
| 进入页面 | 课表、考试、学校入口有各自同步路径 | 切页本身不直接登录；个人数据刷新异常汇入统一入口 |
| 运行中发现失效 | 学校网页重定向回登录页；没有通用 HTTP 401 恢复层 | 明确学校错误码触发 `schoolDisconnected`；60 秒观察也可发现，健康检查有 5 分钟冷却 |
| 无保存密码但有学校 Cookie | Browser 仍可请求学校并使用 Cookie；EmbeddedSync 因无凭据可能直接显示 | 服务器侧会话照常探测；本机隐藏 WebView 恢复被保存凭据/授权门槛阻止 |
| 脚本安装时机 | `onProgressChanged >=100`、当前 URL 前缀匹配 | 当前主文档 `onPageFinished`、精确可信页面和加载状态通过 |
| 填充等待 | 后续 DOM 子节点变化且有 submitBtn，再等 50ms | 脚本立即 inspect + DOM 属性/子节点观察；账号、唯一密码框、按钮必须可见可用且表单动作可信 |
| 表单已先出现 | 仅安装观察器时不会马上填，需下一次 DOM 变化（本次 DOM 实验） | 安装后立即 ready（本次 DOM 实验）；但仍要等原生安装时机 |
| 填充与提交 | 两条 fillPassword 路径都会点击提交 | 人工窗口默认只填，隐藏自动恢复才点击；挑战/错误停止自动点击 |
| 成功判断 | 登录导航回调；同步成功另看导入 | 落地后 authorize/exchange，受保护学校访问、真实身份与预期账号核验成功才接受 |
| 数据请求位置 | 手机学校 WebView 内取课表等数据 | 学校页面/密码在手机；Cookie 白名单和教务核验仍经过小蜗后端，不能假设手机成功等于后端成功 |
| 用户打扰 | 有凭据可隐藏；手动同步 3 秒后显示；无凭据可弹输入对话框 | 自动恢复不打开 Activity，不离开当前工作区；需交互时提示用户打开学校验证；人工登录流程仍会进入登录界面 |
| 系统后台 | 隐藏 Browser 没有集中前后台暂停规则；不代表可靠后台服务 | 隐藏恢复只在前台且在线运行；后台关闭隐藏窗口并保留待唤醒状态 |
| 去重范围 | 同一个 EmbeddedSync / Browser 内的 syncing、haveFillPassword | 控制器 checking/recovery/rotation + 原生 active/opening + 单文档 nonce + 一次 offer/filled + pending exchange |
| 失败重试 | 没有统一全局预算；页面重新创建可再次自动填交 | 未提交失败最多3次，30/60秒退避；已提交或结果未知停止本进程该账号自动尝试 |
| 退出/切号 | 删账号和清 Cookie 分开；没有发现全局 owner/epoch 失效所有旧任务 | 显式退出先推进代次、清 token、停学校进程、清专用 profile/凭据；切号要求先退出，旧账号响应不能建立新身份 |
| 密码持久化 | 用户确认输入即保存；XOR 混淆 | 用户授权 + 捕获候选 + 后端确认同账号成功，随后 Keystore 加密保存；密码不进入前端/API |

### 状态能否明确区分

| 状态 | 我的科大 | 小蜗 |
|---|---|---|
| 未检测 | 无统一连接枚举 | `connections.jw.status=unknown` 与 `checked_at`；不能视为有效或过期 |
| 检测中 | 各页面 syncing / pageFinished | `verifying`，与主界面 `phase=ready` 并存 |
| 会话失效 | 回到 CAS 页面后尝试填交 | `reconnect_required`；与设备 token 失效分开 |
| 断网 | DNS/网页错误等局部处理，缺少统一网络状态 | 系统网络事件 + OFFLINE/NETWORK_ERROR；有效缓存继续使用 |
| 服务异常 | 通常落入网页错误、导入失败或超时，分类较粗 | 学校探测503及隐藏浏览器 unavailable；本轮修复设备会话接口503误标离线 |
| 用户主动退出 | 删除设置项，Cookie 另清 | `logout` 清理并回 login；不是后台重登信号 |
| 验证码/错误密码 | 检测提示后请用户处理，但 ant-alert 可能误归密码错 | 原生/脚本停止自动提交，统一人工处理；目前文案将验证码、人工确认、密码修正合并，不能声称能精确判出三者 |

## 5. 本次运行证据和边界

1. **真实安装包观察**：`am start -W` 报我的科大 COLD 启动成功。打开教务入口，2 秒截图为加载页，8 秒截图为已进入教务首页；没有手动输入。未清除它的学校 Cookie/账号，未抓取登录请求，也未读取私有凭据。因此不能区分本次是旧会话复用还是隐藏自动提交，不能给出真实密码填充毫秒数。
2. **小蜗正式安装观察**：COLD 启动成功，12 秒时处于已有账号的聊天首页、最近聊天仍可见；没有弹学校 Activity。本次仅收集 `SchoolRecovery/SchoolAutofill` 状态日志，观察窗口内没有这些恢复阶段日志。说明未观察到原生恢复，不能据此证明当时学校会话失效或已自动重登成功。另执行 Home→返回前台，未覆盖安装。
3. **真实脚本 DOM 对照**：[probe-timing.mjs](probe-timing.mjs) 直接提取未修改的 MyUSTC `fillPasswordAwait` 模板，执行小蜗原文件，全部使用合成值、无网络。结果见 [timing.json](timing.json)。MyUSTC 表单先存在时，100ms 后仍未填，额外插入节点后才填/点一次；表单后插入则正常填/点一次。小蜗安装后立即或随表单出现填/点一次；禁用按钮不填、不点。实验模拟了脚本安装，不是 Android 回调速度或真实学校速度基准。
4. **设备隔离测试**：运行 `:credential-vault-test:connectedDebugAndroidTest`，测试包 `cn.xiaowo.vaulttest`，独立 UID、无 INTERNET 权限、只用合成网页和凭据；没有运行会清正式数据的 `:app:connectedDebugAndroidTest`。结果 33 项中 32 通过、1 失败，日志见 [android-baseline.log](android-baseline.log)。
5. **失败的精确事实**：`SchoolRecoveryWebViewDeviceTest.firstManualPasswordLoginBeforePageFinishedStillSavesAfterOptIn`：表单可见、提交一次、落地成功；但 `autofillInstalledBeforeSubmit=false`、`saveResult=no_candidate`、`vaultSaved=false`。生产脚本尚未安装，所以错过了用户已授权的手动提交。该用例在进入本轮前就存在，本次重新运行发现失败。本轮未调整其断言，也未改变脚本安装时机来掩盖失败。

没有在真实学校账号上故意制造错误密码/验证码/失效、退出或切号，也没有人为切断手机网络。这些场景的证据来自合成自动测试。真实学校页面的最新 DOM 与所有风险验证分支没有完整重新抓取验证；自动填充成功和自动登录成功均不可据上述测试替代宣称。

## 6. 已采用的最小修复及修改后流程

复用既有 `MobileLoginController`，不新增页面重试器，不扩大密码授权范围。

| 问题 | 复现和根因 | 本轮改动 |
|---|---|---|
| 服务503误报离线 | `checkOnline` 用 `!checkingSchool` 推断离线，设备会话/刷新阶段503也满足 | 仅 OFFLINE/NETWORK_ERROR 标离线；其他非401故障作为暂不可同步，并保留身份/缓存；设备服务和学校检查使用对应提示 |
| 旧启动读取覆盖新登录 | `initialize` 等待 `tokens.restore` 后未校验 epoch；先开始人工登录，再释放存储读取，会从 opening 被覆盖为 ready | restore 返回后先校验当前代次，旧初始化不更新界面、不再安排检查 |

修改后流程：**入口事件 → 同一控制器 → 代次/owner/并发门闩 → 恢复设备身份 → 校验代次 → 检查学校连接 → 依据明确结果恢复或提示**。503 走服务不可用、保留缓存；网络错误走离线；用户退出/新登录使旧启动任务失效。学校 WebView 的“填充→提交→后端确认”流程与上图保持相同，等待产品取舍后再改。

具体实现 [controller.ts](../../mobile/src/login/controller.ts) 的 `initialize/checkOnline`；新增回归测试 [mobileAutofill.test.ts](../../frontend/src/lib/mobileAutofill.test.ts)；[mobileSessionV2.test.ts](../../frontend/src/lib/mobileSessionV2.test.ts) 中离线模拟改成实际 API 的 `NETWORK_ERROR/status=0`，不再用缺少错误码的任意 Error 代替网络故障。密码库、原生授权、Cookie 处理、后端均未修改。

恢复期间保留页面/聊天由既有 `ready+verifying` 和稳定 owner 的 App 布局实现，本轮未重新宣称为新增功能。人工打开登录仍可能卸载主工作区；若希望人工验证也覆盖在原页面之上，需要另做界面方案。

## 7. 验证汇总

最终结果见 [validation.json](validation.json)：前端 **54 文件 / 632 项通过**，`tsc -b` 通过，后端 **2024 项通过**，Android JVM 强制重跑 **58 项通过**；隔离真机 **32 项通过 / 1 项失败**。总体不是全绿。新增两项回归在修复前各失败一次（旧启动返回 ready；503 返回 offline=true），修复后计入上述前端全量通过结果，修复前日志见 [controller-red.log](controller-red.log)。

完整日志：[前端](frontend-full.log)、[后端](backend-full.log)、[Android JVM](android-jvm.log)、[类型检查](typescript.log)、[隔离设备](android-baseline.log)。真实安装的脱敏观察记录见 [device-observations.json](device-observations.json)。已检查本轮涉及文件的 `git diff --check`，无空白错误；MyUSTC 工作树仍干净。没有构建或安装包含本轮两项修复的正式 APK。

| 场景 | 验证入口 | 能证明什么 |
|---|---|---|
| 冷启动、后台初始状态、回前台 | mobileAutofill / mobileLifecycle / mobileSessionV2 | 控制器和原生事件适配的决策；真实安装另有正常冷启动/返回观察 |
| 运行中失效、断网重连、并发入口 | api.mobile / mobileAutofill / mobileLifecycle | 事件归一、待唤醒、并发合并、离线不提交；不代表真实网络故障下端到端成功 |
| 已有会话、无凭据 | mobileAutofill + 隔离 WebView | 会话先尝试、无授权不启动隐藏登录的当前门槛 |
| 验证码、错误密码、重复提交 | schoolAutofillScript + 隔离 WebView/IPC | 合成挑战/错误停止，真实 WebView 脚本只提交一次 |
| 超时、不可用、有界退避 | mobileAutofill / mobileSessionV2 | 30/60秒、最多3次、已提交结果未知停止；使用受控时钟/模拟返回 |
| 取消、退出、切号、迟到回调 | mobileAutofill / mobileSessionV2 + 隔离 IPC/WebView | owner/epoch/令牌撤销、关闭后拒绝回调；真实账号退出/切号未执行 |
| 页面、聊天、缓存保留 | App.recovery / SessionProvider / PersonalDataProvider | 同一身份恢复期间组件及缓存行为；不是所有真机内存回收场景 |
| 密码本地保存 | 隔离 Keystore/WebView | 成功后保存、未授权不捕获、跨域/iframe 拒绝；提前手动提交漏捕获仍有1项失败 |

## 8. 原始调研时待选事项（当前取舍见顶部更新）

1. **填充时机**：保留页面完成后填充，还是在可信学校主文档的表单可用时就填充？建议将“捕获已授权的手动提交”提前绑定，与“自动填充/自动提交”分别设门槛；不能直接照搬 MyUSTC 的进度100+50ms。提前绑定还需真机验证页面生命周期及旧文档回调。
2. **人工打开学校页是否自动提交**：当前只填，建议先保留；若用户希望像 MyUSTC 一样自动点登录，应明确开启条件，并保留验证码/错误密码停机和每次尝试预算。
3. **没有保存密码时，是否仍允许隐藏复用学校 Cookie**：当前不允许本机隐藏恢复，服务器已有会话探测仍允许。若想将“复用已有会话”与“授权使用保存密码”拆开，需要明确产品授权语义；不能由代码推断用户愿意。
4. **需要本人验证时如何显示**：当前只给入口，不自动弹学校页。可选用户点击后打开；或选择自动展示学校页/覆盖层。后者会影响当前聊天与导航，应单独决定。
5. **跨进程失败预算**：当前账号尝试/退避账本在 JS 内存；进程重启会重新评估。若要求错误密码或未知提交结果在重启后仍不再自动试，需要持久化停止标记和明确解除条件。本轮没有承诺已覆盖这一更强边界。

建议下一轮先决定 1、2、3，再实现原生脚本时机与授权策略；继续保持后端受保护接口确认成功、学校密码只在本机受信页面使用。研究用 MyUSTC 源码未修改，未部署服务器，未发布/覆盖正式 APK，未提交或推送 Git。
