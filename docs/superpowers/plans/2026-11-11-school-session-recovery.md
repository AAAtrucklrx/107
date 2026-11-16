# 学校连接自动恢复修复计划

> 实施状态（2026-11-11）：代码、30 项真机隔离测试和同签名 1.3.13 覆盖安装已完成。见[交付记录](../../school-recovery-release-2026-11-11/README.md)。以下为已批准的原始实施计划。

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking. 本仓库不自动提交；本计划的交付节点只检查差异，不执行 git commit。

**Goal:** 教务连接失效后先在本机静默恢复一次，能复用学校登录状态时无需用户操作，确需人工验证时才提示，同时保留主界面和本机数据。

**Architecture:** 复用已有服务器检查、学校独立进程、浏览器资料、自动填表、授权交换和清理机制。把 Activity 中的学校浏览器逻辑抽成一个具体 `SchoolBrowserSession`，供现有 Service 的静默恢复和现有 Activity 的人工登录顺序使用；前端保留服务器检查与本机恢复两项各自去重的异步任务。

**Tech Stack:** 现有 React/TypeScript、Capacitor、Android Java/WebView/Messenger、Keystore、FastAPI；不增加依赖或数据库。

**Spec:** [现场排查与已确认要求](../../school-recovery-diagnosis-2026-11-11/README.md)、[已确认的凭据保存规则](../../school-autofill-2026-11-10/README.md)；用户 2026-11-11 要求“完整修复计划，注意不要过度设计，可以复用程序最好复用”。

## Global Constraints

- 学校账号密码只在原生学校进程和受信学校顶层页面间流动；不返回 React，不交给小蛙服务器，不写日志。
- 首次主动勾选，真实后端身份验证成功后才保存；关闭自动填充可删除密码；明确退出/切号清除密码、学校资料及旧账号缓存，普通关闭保留。
- 只在明确 `reconnect_required`、当前账号仍有效且 App 在前台时自动恢复。网络异常、503、未知状态不直接触发密码登录。
- 当前 App 运行期间，同账号持续失效阶段的自动密码提交最多一次；原生启动前失败不算已提交；未知提交结果按已经尝试处理。沿用内存记账，不新增跨进程重启的持久失败记录；重新启动 App 可开始新一轮有界尝试。
- 同账号校验、PKCE、Cookie 白名单、令牌原子写入及晚到令牌吊销全部复用；仅学校页面跳转不能认定恢复成功。
- 保留已授权的 UI 和壁纸修改，尊重工作区现有未提交改动。正式手机不卸载、不清数据、不跑生产包的破坏性 instrumentation。
- 本轮实施不要求后端变更。完成一次完整验证后再产出一个覆盖升级 APK，避免多次半成品安装。

## Review Focus

1. 未保存密码但本机学校会话仍有效：应自动恢复，不能因设置“未开启”跳过。（任务 1、2）
2. 瞬时跳转、进程死亡、关闭失败及晚到回调：不能丢成功结果、重复提交或一直阻止下次检查。（任务 1、2）
3. 恢复中退出、删凭据、后台切换或人工接管：旧任务不能恢复旧账号、保存旧密码或并行启动第二个浏览器。（任务 1、2）
4. 普通聊天与个人数据刷新：恢复不延长所有问句等待，不把旧缓存标成实时，也不提前要求人工验证。（任务 2）
5. 真实 Android WebView 的离屏能力与学校挑战：需设备测试；不能用桌面测试或透明登录窗口冒充静默成功。（任务 1、3）

## 一、继续调查后的结论

已确认根因仍是 `savedAccount.enabled` 错误地控制了整个本机恢复入口。真机手动打开同一学校入口，无输入即可恢复，证明保存密码和已有学校登录状态必须分开处理。

进一步确认的修复关联点：

- 当前 `start({automatic:true})` 会清掉检查上下文并切到整页登录，不能只删一条判断就满足静默恢复。
- 当前 `exchange()` 失败依赖可见学校页重试，`windowOpen` 可能继续为 true。静默分支必须主动收尾，否则后续检查会一直被挡住。
- 当前所有聊天发送都会等待 `checking`。把本机最长 20 秒的恢复并入它，会重新造成普通问候等待，应保持两项任务分开。
- 现有测试将“未保存密码就不打开学校恢复”当作正确行为；前台 fallback 测试也没有检查控制器的真实前台状态。这两处测试必须纠正。
- 后端已有 `/connections/check → /authorize → /exchange`，足够完成本轮修复，无需增加接口。snapshot 写入失败、HTTP 200 登录页误判暂无本次现场证据，另列后续问题，不混进本轮。

本轮调查基线：前端所选 6 文件 87 项通过；后端学校恢复/移动会话/移动认证 84 项通过。通过只表示旧测试基线，**不表示缺陷已修复**。再次 SSH 读取仍被远端关闭，未取得约 14:13 恢复的新服务器日志，原真机证据边界不变。

## 二、最小行为与接口

正常顺序：已有服务器学校会话检查/恢复 → 本机已有学校状态 → 如确需密码且本机已授权保存，提交一次 → 后端验证同账号 → 恢复同步。不能完成自动恢复时，按原因显示“学校验证”或“重试连接”。

### 唯一新增的跨桥接入口

```ts
type SchoolRecoveryResult = {
  outcome: "landed" | "interaction_required" | "unavailable" | "not_started";
  passwordSubmitted: boolean;
};
recover(options: { expectedStudentId: string }): Promise<SchoolRecoveryResult>;
```

- `landed`：本机到达教务页面，保留该原生 session 供原有 Cookie 导出、`exchange()`、成功确认及 `close()` 使用；这还不是最终登录成功。
- `interaction_required`：需要密码但没有授权凭据、验证码、登录错误或确实需要页面交互；关闭静默 session 后返回，展示人工入口。
- `unavailable`：网络/页面加载异常、恢复超时或 WebView 不支持；关闭后返回，提示暂时无法同步，不能伪称密码失效。
- `not_started`：已确认未进入学校恢复，例如前台条件不满足；不消耗自动次数，之后由真实前台/联网/手动重试事件再触发。
- `passwordSubmitted` 表示已经发起学校密码表单提交动作，不是服务器确认。只有能确定从未提交才可为 false；跨进程失联等无法确认的异常不能据此自动重试。
- 自动结果仅通过此 Promise 返回，不再同时发 `landed` 事件，避免原生快速跳转早于 `open()` 确认。人工 `open/landed/retry/cancelled` 保留；不增加通用事件总线或 JS 请求 ID 系统。

### 结果、次数和界面

| 情况 | 行为及次数 | 用户界面 |
| --- | --- | --- |
| 本机恢复进行中 | 同账号只运行一轮 | `phase=ready, verifying=true`，保留主界面，显示“正在恢复学校连接” |
| 后端同账号验证成功 | 清除该账号失败阶段；复用缓存激活通知 | 提示消失，刷新可同步数据，不显示整页欢迎动画 |
| 需要人工/异账号 | 记录 `automaticAttempted` 的人工终态；后续前台事件不再自动提交 | 提供学校验证入口，已有数据仍能看 |
| 已提交后网络/超时失败 | 记录 `automaticAttempted` 的临时不可用终态，禁止再自动提交；重试只重新检查服务器 | “暂时无法同步/重试连接”，不把网络故障说成需要重输密码 |
| 确定未启动或未提交的临时故障 | 不永久消耗次数；复用现有 30 秒失败冷却，等待后续事件或明确重试 | “暂时无法同步/重试连接”，不要求重输密码 |
| 提交结果不明 | 保守记录已尝试，清理后结束 | 保留身份与数据，允许用户手动处理 |

冷却期不能被 `restoreSchoolOnce()` 的快捷分支绕过；启动失败要写入临时不可用状态。继续使用原 `lastCheck` 和 `automaticAttempted`；后者由 Set 调整为 `Map<string, "interaction_required" | "unavailable">`，将是否已尝试和终态原因放在同一处，避免下一次服务器检查把网络失败又改成人工验证。结果类别决定提示，是否提交决定能否再自动尝试，两者分开。确认证明学校连接健康后删除该条目。不加指数重试、轮询、常驻保活或新的持久重试记录。

“我的”中把功能说明明确为**本机密码自动填充**；未保存时说明“未保存密码，仍会尝试恢复已有学校连接”。现有原生登录页的主动勾选方式保持。

## 三、复用与必要取舍

原样复用：`SchoolCredentialVault`、`SchoolAutofillState/Script` 的授权与页面限制、`SchoolProfileFiles`、现有 `:school` 进程及 Binder、`MobileTokenStore`、服务端 API、个人缓存和大部分界面状态。

只新增一个产品类 `SchoolBrowserSession.java`，搬移原 Activity 内的浏览器执行代码。Activity 保留标题/取消/勾选/状态/重试界面；Service 短时使用同一执行代码做无界面尝试。同一时刻仅一个浏览器实例，人工接管前先关闭旧实例，复用磁盘 profile。

不将活 WebView 在 Service/Activity 之间搬移：这样减少 Context、挂载、键盘和销毁竞态。取舍是未完成的验证码页面可能需要重新进入；人工重开必须关闭自动代点提交，不能把它当作第二次自动登录。候选密码不跨实例传递。

这是一项受限的离屏恢复尝试，不能预先宣称兼容所有 WebView。Android 文档推荐 WebView 使用 Activity Context，非 Activity Context 的弹窗、系统自动填充等能力有限，因此必须先做真实 provider 的离屏验证；遇需 UI 的行为转人工。[WebView 文档](https://developer.android.com/reference/android/webkit/WebView#WebView(android.content.Context))

复用已有绑定服务，恢复结束即清理，不新增常驻服务。绑定服务适合随客户端存活的进程间操作。[Android 绑定服务文档](https://developer.android.com/develop/background-work/services/bound-services)

## 四、实施任务

### Task 1: 复用学校浏览器，增加有界静默恢复

**Files:**
- Create: `mobile/android/app/src/main/java/cn/xiaowo/app/SchoolBrowserSession.java`
- Modify: 同目录 `SchoolLoginActivity.java`、`SchoolSessionService.java`、`SchoolProcessClient.java`、`SchoolLoginPlugin.java`、`SchoolProtocol.java`
- Test/modify: `mobile/android/credential-vault-test/build.gradle`、`src/main/AndroidManifest.xml`
- Test/create（该隔离模块内）: `src/main/java/cn/xiaowo/app/SyntheticRecoveryService.java`、`src/androidTest/java/cn/xiaowo/app/SchoolRecoveryDeviceTest.java`
- Reuse tests: `SchoolAutofillWebViewDeviceTest.java`、app 中已有 `SchoolAutofillStateTest`、`SchoolPageLoadStateTest`、清理测试。

**Interfaces:**
- 生产桥接按上面的 `recover({expectedStudentId})` 及四种 outcome 实现。
- Session 是具体内部类，集中持有 WebView、`LoginSession`、`SchoolPageLoadState`、`SchoolAutofillState` 与临时候选；提供 `start()`、`isActive()`、`view()`、`remembering()`、`setRemember(boolean)`、`showStatus(String,String,String)`、`retry()`、`passwordSubmitted()`、`close()`。
- 构造参数为 `Context, boolean automatic, String expectedStudentId, Listener`；Listener 只提供原生 `status(String,String)`、`landed()`、`interactionRequired()`、`unavailable()`。Activity 渲染，Service 结算恢复结果，密码不进入 Listener。

- [ ] **1. 先在隔离测试包补真实离屏测试。** 从现有合成页面装置复用学校式 JS 登录按钮及 WebMessage 脚本；测试 bound Service 中无 Activity WebView 的跳转、DOM 非零布局、一次提交、挑战停止和销毁，确保主 Activity 始终可交互。测试使用独立 UID 与合成 Cookie/账号，不访问真实学校。不能用原有“Activity 中 INVISIBLE WebView”用例代替。
- [ ] **2. 跑出预期失败。** 新测试应失败于当前缺少共享 session/recover 能力；先解决离屏布局/执行可行性再扩大代码搬移。若 provider 无法可靠执行，返回不可用并保留人工入口，不能偷偷改成透明 Activity 来宣布静默成功。
- [ ] **3. 抽取并复用 Session。** 搬移已有 WebView 配置、受信来源/主 frame/nonce、跳转、错误、密码填充和后端成功确认逻辑。Activity 仍使用 Activity Context；静默模式以学校进程 Context 在主线程建立并显式布局有限尺寸 WebView。只在出现受信密码表单时使用已授权同账号凭据；未保存/读取失败不阻断前面的 Cookie 恢复。
- [ ] **4. 接入 RECOVER。** Service 原先 Cookie/STATUS 对 `window != null` 的判断改为当前活动 Session；保留人工 OPEN。RECOVER 不启动 Activity，成功保留 session，非成功销毁/flush 并通过现有进程清理后返回。`close/cleanup` 必须也能终结待决 recover，保留 generation、同 UID 校验、Binder 死亡及清理标记；自动进程故障不再额外发人工 `cancelled` 来重复结算。
- [ ] **5. 固定预算与收尾。** 浏览器尝试沿用 20,000ms；仅 RECOVER 的 IPC 超时设为 30,000ms，覆盖有界收尾，其他 IPC 保持 10,000ms。超时、后台停止、异常都停止加载并销毁浏览器；不能只 resolve Promise 而留后台任务。已提交或无法确认结果时，禁止下次自动重复提交。
- [ ] **6. 运行原生验收。** `JAVA_HOME=/usr/lib/jvm/java-21-openjdk-amd64 ANDROID_HOME=/home/aaatrucklrx/.cache/xiaowo-android/sdk ./gradlew :app:testDebugUnitTest :credential-vault-test:connectedDebugAndroidTest`（cwd `mobile/android`）。预期全通过；新增用例必须断言无 Activity 跳转、一次返回、关闭后无 WebView/回调、手动重开不自动再次提交。隔离模块继续编译生产源码，不复制第二份算法。

### Task 2: 修正恢复编排、生命周期和提示

**Files:**
- Modify: `mobile/src/login/controller.ts`
- Modify: `frontend/src/lib/mobile.ts`、`frontend/src/session/SessionProvider.tsx`、`frontend/src/workspaces/ProfileWorkspace.tsx`
- Modify if needed: `frontend/src/App.tsx`（优先复用已有 verifying/unavailable 提示条件，不增加新的整页组件）
- Test: `frontend/src/lib/mobileAutofill.test.ts`、`mobileLifecycle.test.ts`、`mobileSessionV2.test.ts`、`mobileLogin.test.ts`、`frontend/src/App.mobile.test.tsx`、`App.mobile.race.test.tsx`

**Interfaces:**
- 在 `SchoolLoginBridge` 增加上文 recover；`savedAccount()` 只服务设置展示，不作为恢复门槛。
- `checking` 仍只代表服务器检查，增加一个私有 `recovery?: Promise<void>` 去重本机恢复；复用 `epoch/owner/lastCheck`，`automaticAttempted` 只按上文从 Set 改为记录两种终态的 Map。
- 继续复用 `LoginSnapshot.phase='ready'`、`verifying`、`schoolSyncUnavailable`；复用原 `exchange()`，按 automatic 区分呈现和清理，不复制授权交换实现。

- [ ] **1. 先改缺陷测试预期。** 未保存密码但本机会话有效应调用 recover 并经原 exchange 成功；未保存且无会话应返回人工验证，不能提交密码。所有状态变更应保持 ready，不能先发出未验证结论。把 lifecycle 测试改成真实控制器或 `setAppActive` spy，不能只断言全局 `readAppActive()`。
- [ ] **2. 加复现实际边界的测试。** 覆盖立即返回 landed、启动前失败可再调度、临时网络故障遵守 30 秒冷却、已提交失败/取消不重复；已提交后网络失败及再次检查仍显示临时不可用，而非学校验证。检查超时/异账号/原生异常后不遗留 `windowOpen/pending/verifying`。已有 late-token、logout、cleanup、committed 保护用例保留。
- [ ] **3. 跑红灯。** `npm test -- src/lib/mobileAutofill.test.ts src/lib/mobileLifecycle.test.ts src/lib/mobileSessionV2.test.ts src/App.mobile.test.tsx src/App.mobile.race.test.tsx`（cwd `frontend`）。应明确失败于旧恢复门槛、整页 phase、错误次数或 fallback，不能因为测试导入错误而算复现。
- [ ] **4. 接入单次恢复。** 服务器确认失效后连续保持 verifying 并调度 recovery，不再调用 `start({automatic:true})`。调用前建立去重标记，收到 native 终态后按结果表记次数；landed 后设置可读 Cookie 的活动状态并调用原 exchange。成功不切 authorizing/welcome 整页、不等欢迎动画；失败通过 preserving close 收尾，不能沿用“等待可见学校页重试”的旧分支。旧 Promise 的 finally 只清理自己，不覆盖新一轮任务。
- [ ] **5. 维持并发与取消边界。** 自动恢复中重复检查/刷新不另开浏览器；用户主动人工登录时先使旧 epoch 失效并 await close，再走原人工 open。退出/切号/删除凭据沿用原清理链。退后台停止尚未完成的静默流程；已发起提交不得因返回前台再自动提交，未知结果同样保守处理。已成功写入的同账号令牌不因后续 close 失败被删除。
- [ ] **6. 修前台读取兜底。** 初次 `App.getState()` 失败仅补一次有界重读；focus/visibilitychange 触发重新询问 native，不直接把网页 visible 当作 App 前台。复用 `activityRevision`，较晚初始结果不能覆盖新系统事件；detach 清监听/待重读。若仍无法判断，保留人工入口，native 也再次检查前台条件。
- [ ] **7. 保持聊天及缓存契约。** `waitForConnectionCheck/beforeChatSend` 不 await 新 recovery，不加前端意图识别、不自动重发问句；`retryUnavailable` 看到 verifying 即返回，不写“需要重新登录”。成功通过已有 ready 通知激活缓存；设置页只调整说明。新增测试：服务器检查完成、native Promise 仍 pending 时，普通聊天可继续；缓存不提前刷新、不错误换 owner、不标旧数据为实时。
- [ ] **8. 跑绿灯与差异检查。** 执行步骤 3 加上 `src/lib/mobileLogin.test.ts`，预期全部通过；检查仅修改声明文件，无第二套 SSO/密码存储/授权接口。人工登录原快速回调也须保持可用；若补处理，只在当前人工打开期间保留一个待处理 landed，ACK 后消费并在取消/失败时丢弃，不建事件队列。

### Task 3: 集成验收与一次交付

**Files:**
- Modify: `mobile/README.md`、`mobile/PRIVACY.md`、`docs/school-autofill-2026-11-10/README.md`
- Release metadata: `mobile/android/app/build.gradle`、`mobile/package.json`、`mobile/package-lock.json`（按现有构建脚本实际版本来源同步）
- Create: `docs/school-recovery-release-2026-11-11/README.md` 及脱敏测试/产物校验记录。

- [ ] **1. 完整本地验证。** `npm test`、`npm run build`（cwd `frontend`）；原生任务 1 的测试；`node --test mobile/scripts/build-config.test.mjs`。后端仅作兼容性验证：`.venv-local/bin/python -m pytest tests/web/test_school_reconnect.py tests/web/test_mobile_sessions_v2.py tests/web/test_mobile_auth.py -q`。全部通过才进入交付。
- [ ] **2. 检查最小真实场景。** 无密码有学校状态、无状态有授权密码、验证码/错误密码、断网、前后台切换、退出/切号、快速多次刷新、恢复时聊天；危险/破坏性场景只在独立合成测试包做。真实账户只验证用户允许的正常恢复，不人为吊销生产会话、不清真实资料来造故障；未真实覆盖的边界明确记为合成验证。
- [ ] **3. 补足可定位记录。** 复用 Android 日志，仅记录恢复阶段、固定结果码、耗时及是否发起提交；不记账号、URL 查询串、Cookie、密码或页面正文。无需新监控面板或日志数据库。用于区分“未开始/本机已落地/后端导入成功/需要人工/临时不可用”。
- [ ] **4. 一次构建覆盖升级包。** 若当前版本仍为 1.3.12/code21，使用 1.3.13/code22，否则沿用最新版本顺增。使用现有签名和 `build:release` 脚本，生产 API 保持现有域名；校验签名、版本、SHA-256、测试代码未入包后 `adb install -r`。不自动 Git 提交，不部署后端。
- [ ] **5. 安装后验收并记录。** 确认资料保留、主界面无登录页闪现、能正常人工登录、需要操作才提示、恢复结束进程正常释放。真实密码/验证码由本人输入。回退保留数据：必要时以更高 versionCode 构建上一逻辑的同签名包覆盖，不卸载正式应用。

## 五、完成标准与范围控制

本次完成的标准是“未保存密码但本机学校状态有效”这一已复现问题自动恢复，并且不再提前红字、不重提密码、不阻塞普通聊天、不破坏退出与身份边界。离屏 Android 能力通过独立设备测试后，才可声称静默路径完成。

预计产品结构变化为一个共用浏览器类、一个 recover 桥接方法和控制器内一个去重 Promise，其余主要是移动与复用现有逻辑。无需新的后端接口、数据库、定时任务、通用状态机、透明 Activity 或多 WebView 接管机制。

实施建议按任务 1 → 2 → 3 顺序完成，末尾统一做一次独立差异审查。这份计划本身不代表修复已实现，也不代表已生成新版 APK。
