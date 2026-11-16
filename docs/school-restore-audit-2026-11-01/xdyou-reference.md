# XDYou 学校会话恢复源码参考

调研日期：2026-11-01。范围：只读源码核对与方案建议；未执行外部仓库代码，未登录西电系统，未修改小蜗业务代码或部署。

## 结论

XDYou 值得参考的是 **Cookie 存储连续性、共享存储避免相互覆盖、串行认证、缓存先展示以及认证挑战显式交给用户**。它的长期使用体验还依赖“在本机保存学校密码并自动重新登录”，这一条件与小蜗不同，不能用它证明小蜗能永久免登录。

小蜗应保留现有边界：App 只长期保存 Keystore 保护的 opaque 设备令牌，学校 Cookie 由服务器加密保存，学校密码和短信验证码不保存，强制验证由用户完成。XDYou 的做法支持修复已有恢复链路，不支持为了模仿它而将学校密码或长期学校 Cookie 迁回 App。

这份研究没有证明现场 302→503 的具体原因。现场链路及已确认的升级、Cookie 作用域、revision 问题，仍以[小蜗审计](README.md)及其合成复现为准。

## 版本与证据边界

- 2026-11-01 通过 GitHub connector 的 `get_repo` 确认仓库默认分支为 `main`，通过[分支接口](https://api.github.com/repos/BenderBlog/traintime_pda/branches/main)确认当时 HEAD 为 `e780e4d01ea740c979ff5c31b9db439dbc586864`，提交时间为 2026-10-14 15:48:26 +08:00。
- 本地调研 clone 的 HEAD 与其一致、工作树干净。以下链接均固定到该提交，不使用可漂移的 `main` 源码链接。
- 本文的“源码事实”来自实际 Dart 实现；“对小蜗建议”属于架构推导，未宣称 XDYou 已实现小蜗的服务器事务、设备令牌轮换或多 worker 并发保护。
- README 说明 XDYou 面向西电，其他学校需要修改 repository 适配层；这不是通用 USTC CAS 协议说明。[README:7、44–49](https://github.com/BenderBlog/traintime_pda/blob/e780e4d01ea740c979ff5c31b9db439dbc586864/README.md#L7-L49)
- 文档存在版本滞后：`docs/README.md` 标记稳定版 `1.5.6+36`，源码 `pubspec.yaml` 为 `1.6.7+51`。本次以固定提交源码判定行为，不把旧 FAQ 的“清缓存再试”当作恢复机制证据。[文档版本](https://github.com/BenderBlog/traintime_pda/blob/e780e4d01ea740c979ff5c31b9db439dbc586864/docs/README.md#L1-L4)、[源码版本](https://github.com/BenderBlog/traintime_pda/blob/e780e4d01ea740c979ff5c31b9db439dbc586864/pubspec.yaml#L1-L7)

## 实际登录与恢复链路

1. **手动登录会清理 IDS Cookie，再用输入的账号密码登录。** 成功后把账号和密码写入 preference。`setString` 直接委托 `SharedPreferencesWithCache.setString`，这一调用链没有小蜗式 Keystore 凭据封装；不能将网络提交前的 AES 处理误称为密码本地安全存储。[登录清理与调用](https://github.com/BenderBlog/traintime_pda/blob/e780e4d01ea740c979ff5c31b9db439dbc586864/lib/page/login/login_window.dart#L122-L203)、[账号密码写入](https://github.com/BenderBlog/traintime_pda/blob/e780e4d01ea740c979ff5c31b9db439dbc586864/lib/page/login/login_window.dart#L204-L214)、[preference 写入实现](https://github.com/BenderBlog/traintime_pda/blob/e780e4d01ea740c979ff5c31b9db439dbc586864/lib/repository/preference.dart#L217-L225)
2. **冷启动根据已保存账号和密码是否非空判定是否为首次登录。** 它不是仅凭持久 Cookie 决定进入已注册路径。首页初次进入触发异步登录/刷新，而课表 controller 构造时已先加载本地缓存。[启动判定](https://github.com/BenderBlog/traintime_pda/blob/e780e4d01ea740c979ff5c31b9db439dbc586864/lib/main.dart#L42-L68)、[首页首次刷新](https://github.com/BenderBlog/traintime_pda/blob/e780e4d01ea740c979ff5c31b9db439dbc586864/lib/page/homepage/home.dart#L175-L204)、[缓存先加载](https://github.com/BenderBlog/traintime_pda/blob/e780e4d01ea740c979ff5c31b9db439dbc586864/lib/controller/classtable_controller.dart#L26-L35)
3. **`checkAndLogin` 先复用学校会话。** 请求 IDS `/authserver/login?service=target`；301/302 进入后续认证跳转；还可提交 `continue` 表单；两者没有形成可用跳转时，读取保存的密码调用 `_loginOnce`。因此“用户没手输密码”可能是 Cookie 复用，也可能是重新提交保存的密码，不能混为一个能力。[完整分支](https://github.com/BenderBlog/traintime_pda/blob/e780e4d01ea740c979ff5c31b9db439dbc586864/lib/repository/ids_session/ids_session.dart#L123-L168)
4. **业务系统还需完成自己的跳转。** 例如课表获取拿到 `checkAndLogin` 返回的位置后调用 `followIDSRedirects`，再访问业务数据。首页 `_comboLogin` 则在 `checkAndLogin` 返回后就写 `success`。这不能作为“CAS 返回跳转即所有学校业务已核验可用”的范例。[课表业务续接](https://github.com/BenderBlog/traintime_pda/blob/e780e4d01ea740c979ff5c31b9db439dbc586864/lib/repository/ids_session/classtable_session.dart#L163-L185)、[首页 success 设置](https://github.com/BenderBlog/traintime_pda/blob/e780e4d01ea740c979ff5c31b9db439dbc586864/lib/controller/homepage_controller.dart#L57-L92)
5. **运行中的业务刷新也能遇到二次验证。** 全局已登录 UI 提供 `activeIDSReAuthHandler`；若没有可用 UI，则抛出 `IDSReAuthRequiredException`；校验失败、挑战过期、用户取消分别有异常。代码提交成功后仍请求登录端点，要求取得新的业务跳转位置。[UI 处理器与挑战](https://github.com/BenderBlog/traintime_pda/blob/e780e4d01ea740c979ff5c31b9db439dbc586864/lib/repository/ids_session/ids_reauth_client.dart#L10-L49)、[提交与结果核验](https://github.com/BenderBlog/traintime_pda/blob/e780e4d01ea740c979ff5c31b9db439dbc586864/lib/repository/ids_session/ids_reauth_client.dart#L88-L137)、[无 UI 的处理](https://github.com/BenderBlog/traintime_pda/blob/e780e4d01ea740c979ff5c31b9db439dbc586864/lib/repository/ids_session/ids_session.dart#L432-L477)

## 可以借鉴的机制及必要改造

| 源码事实 | 对小蜗的价值 | 不能直接外推的边界 |
|---|---|---|
| 每个持久目录只有一个 `PersistCookieJar`，注释明确指出多实例内存缓存会相互覆盖；IDS 保留旧目录，并设置 `persistSession: true`。[network_client:18–41](https://github.com/BenderBlog/traintime_pda/blob/e780e4d01ea740c979ff5c31b9db439dbc586864/lib/repository/network_client.dart#L18-L41) | 会话升级/客户端重构必须保证旧存储连续，读写需要统一入口；支持小蜗优先修复 v1 升级漏存、归一化漏存及并发覆盖。 | XDYou 是单 App 进程文件存储；不能用静态单例替代小蜗服务器的原子合并、服务维度冲突判断和 generation 校验。 |
| IDS 与 eHall 共用 CookieJar，但 Dio 客户端独立；SSO 无固定业务 Host/Referer，eHall 头仅在 eHall host 注入。[network_client:73–113](https://github.com/BenderBlog/traintime_pda/blob/e780e4d01ea740c979ff5c31b9db439dbc586864/lib/repository/network_client.dart#L73-L113) | 统一学校凭据所有权，同时避免业务专用请求配置污染跨域 SSO。恢复时保留 Cookie 的真实来源、domain/path 等语义。 | 西电域名、Referer、header、跳转路径都不能复制到 USTC；该代码也没有实现小蜗的 Cookie delta 合并。 |
| 所有 `checkAndLogin/login` 使用 `_idsLock` 串行化；另有 `_reAuthLock` 防止多个验证码窗口。源码明确写明 CAS ticket 绑定目标且通常只用一次，不能用 SingleFlight 共享票据结果。[ids_session:48–56](https://github.com/BenderBlog/traintime_pda/blob/e780e4d01ea740c979ff5c31b9db439dbc586864/lib/repository/ids_session/ids_session.dart#L48-L56)、[锁覆盖调用](https://github.com/BenderBlog/traintime_pda/blob/e780e4d01ea740c979ff5c31b9db439dbc586864/lib/repository/ids_session/ids_session.dart#L123-L188) | 同设备/同学校/同 generation 的完整恢复可以合并，但共享结果应为已落库且可复核的连接结果；需要单独兑换的 ticket 不能被多个消费者复用。人工学校认证也只应出现一个入口。 | 不共享不同账号、不同设备或不同业务 target 的一次性票据；多 worker 仍需数据库/部署适配的协调方式。 |
| `SingleFlight` 只共享当前运行中的 Future，完成后清空；课表同时做最新学期/角色检查，旧结果不覆盖新请求。[single_flight:6–26](https://github.com/BenderBlog/traintime_pda/blob/e780e4d01ea740c979ff5c31b9db439dbc586864/lib/repository/single_flight.dart#L6-L26)、[课表代际检查](https://github.com/BenderBlog/traintime_pda/blob/e780e4d01ea740c979ff5c31b9db439dbc586864/lib/repository/ids_session/classtable_session.dart#L113-L161) | 并发合并、已完成结果短时节流、旧请求失效是三件事；小蜗应分别验证。保留现有 epoch/generation，退出后迟到结果不能恢复账号。 | 不能将所有请求永久返回同一缓存结果；XDYou 的 semester/role 检查并非小蜗跨账号安全证明。 |
| `FetchResult` 携带 `isCache/fetchTime/cacheHint`；课表失败才返回文件缓存，沿用文件修改时间；controller 刷新时保留上次有效数据。[FetchResult](https://github.com/BenderBlog/traintime_pda/blob/e780e4d01ea740c979ff5c31b9db439dbc586864/lib/model/fetch_result.dart#L10-L35)、[缓存回退](https://github.com/BenderBlog/traintime_pda/blob/e780e4d01ea740c979ff5c31b9db439dbc586864/lib/repository/ids_session/classtable_session.dart#L100-L155)、[保留旧数据刷新](https://github.com/BenderBlog/traintime_pda/blob/e780e4d01ea740c979ff5c31b9db439dbc586864/lib/controller/classtable_controller.dart#L69-L92) | App 身份和本机缓存先可见；学校检查异步进行。失败不把缓存时间改成当前时间；显示数据来源、上次更新时间和重试原因。 | 数据获取成功时间、学校最近核验成功时间、Cookie 更新时间应分开；本地能显示课表不等于学校仍已登录。 |
| `CacheAlerter` 明确展示降级原因、缓存位置和获取时间。[cache_alerter:8–31、49–61](https://github.com/BenderBlog/traintime_pda/blob/e780e4d01ea740c979ff5c31b9db439dbc586864/lib/page/public_widget/cache_alerter.dart#L8-L61) | “学校暂时不可用，显示本机数据”和“需要重新认证”应有不同提示/按钮，不能只剩一个 `jw_session=false`。 | 不需要复制 Flutter UI；小蜗用现有 React 状态投影即可。 |
| challenge 返回状态单独解析，未知返回抛出协议异常；短信发送结果读取学校 `retryAfter`；“信任设备”由学校解释。[协议枚举](https://github.com/BenderBlog/traintime_pda/blob/e780e4d01ea740c979ff5c31b9db439dbc586864/lib/repository/ids_session/ids_auth_protocol.dart#L13-L85)、[提交 trustDevice](https://github.com/BenderBlog/traintime_pda/blob/e780e4d01ea740c979ff5c31b9db439dbc586864/lib/repository/ids_session/ids_reauth_client.dart#L88-L137) | 认证挑战必须成为明确状态；无 UI/后台不能假装恢复成功。小蜗通过用户操作学校页完成挑战，再重新导入/核验学校会话。 | 不复制西电短信接口、`reAuthType`、`skipTmpReAuth`、浏览器指纹；USTC 是否支持类似设备信任只能由其实际协议证据确认。 |
| 日志过滤 IDS host、票据等敏感查询，并隐藏 Cookie/Set-Cookie/Authorization；跳转日志只保留安全的 URL 组成和查询键名。[logger:13–58](https://github.com/BenderBlog/traintime_pda/blob/e780e4d01ea740c979ff5c31b9db439dbc586864/lib/repository/logger.dart#L13-L58)、[跳转日志](https://github.com/BenderBlog/traintime_pda/blob/e780e4d01ea740c979ff5c31b9db439dbc586864/lib/repository/ids_session/ids_session.dart#L525-L551) | 支持小蜗记录阶段、固定 reason、状态码、耗时、跳转计数，补齐 302→503 的可诊断性。 | 小蜗继续用固定枚举，不能因为示例有日志拦截器就直接记录完整响应、异常正文或真实跳转 URL。 |

## 不应照搬的行为

**保存密码并自动重新提交。** XDYou 的 `idsPassword` 持久化与 `checkAndLogin` fallback 已由代码确认。小蜗既定方案不保存学校密码，因此恢复能力是“复用/正常续接学校已发凭据；必要时请求人工重新认证”，并非密码自动登录。这种架构差异比 Flutter 与 Capacitor 的差异更直接。

**将所有认证失败命名为离线。** XDYou 的 `offline` 由全局 loginState 计算；首页其他异常统归 `fail`，最后弹出离线提示。课表又将所有 `DioException` 归 `networkFailed`，并不区分 HTTP 503、超时等情况。不能把它描述为已经解决小蜗本次误分类问题的完整样板。[offline 定义及业务 guard](https://github.com/BenderBlog/traintime_pda/blob/e780e4d01ea740c979ff5c31b9db439dbc586864/lib/repository/ids_session/ids_session.dart#L31-L72)、[首页 catch](https://github.com/BenderBlog/traintime_pda/blob/e780e4d01ea740c979ff5c31b9db439dbc586864/lib/controller/homepage_controller.dart#L73-L92)、[离线提示分支](https://github.com/BenderBlog/traintime_pda/blob/e780e4d01ea740c979ff5c31b9db439dbc586864/lib/page/homepage/home.dart#L151-L163)、[课表错误归类](https://github.com/BenderBlog/traintime_pda/blob/e780e4d01ea740c979ff5c31b9db439dbc586864/lib/repository/ids_session/classtable_session.dart#L25-L56)

**取消验证或暂时失败即清全局凭据。** XDYou 在二次验证取消、过期时删除全部 IDS Cookie；手动登录前也先删；主动退出则进一步删业务缓存、preferences、widget 文件。这些路径不能直接套到小蜗。小蜗应继续区分：取消学校窗口、学校暂不可用、确认学校需重新认证、设备令牌确认无效、用户主动退出。只有后两类中的对应明确规则才涉及清除设备身份；普通网络异常或用户取消不应毁掉本来可保留的 App 身份。[取消/过期清理](https://github.com/BenderBlog/traintime_pda/blob/e780e4d01ea740c979ff5c31b9db439dbc586864/lib/repository/ids_session/ids_session.dart#L468-L475)、[主动退出](https://github.com/BenderBlog/traintime_pda/blob/e780e4d01ea740c979ff5c31b9db439dbc586864/lib/page/setting/groups/core_section.dart#L134-L181)

**把固定跳转次数或 HTTP 状态当作跨学校契约。** XDYou 接受 301/302 为认证跳转，手动跟随最多 30 跳，并在后续跳转强制 https。小蜗不能直接把上限从 8 改成 30、把任意 302 判为过期或把最终任意 200 判为已登录。应核对 USTC 的实际跳转与目标数据契约，按总时限、允许目标、明确登录/挑战页面和协议异常分类。[跳转实现](https://github.com/BenderBlog/traintime_pda/blob/e780e4d01ea740c979ff5c31b9db439dbc586864/lib/repository/ids_session/ids_session.dart#L377-L379)、[受限跟随](https://github.com/BenderBlog/traintime_pda/blob/e780e4d01ea740c979ff5c31b9db439dbc586864/lib/repository/ids_session/ids_session.dart#L480-L523)

**声称有固定免登录期限或无限保活。** 源码启用 `persistSession`，登录请求提交 `rememberMe=true`，并为西电保存独立设备指纹；所查认证代码没有给出“学校保证 X 天有效”的合同，也没有证明客户端可延长服务端有效期。它仍处理密码错误、需要二次验证和挑战过期。不要把“Cookie 可落盘”解释为“学校会话永不失效”。[rememberMe](https://github.com/BenderBlog/traintime_pda/blob/e780e4d01ea740c979ff5c31b9db439dbc586864/lib/repository/ids_session/ids_session.dart#L283-L291)、[指纹持久化](https://github.com/BenderBlog/traintime_pda/blob/e780e4d01ea740c979ff5c31b9db439dbc586864/lib/repository/ids_session/ids_fingerprint.dart#L19-L32)

## 对现有实施方案的具体补充

以下是对[待实施方案](../superpowers/plans/2026-11-01-school-connection-restore.md)的建议，不代表已完成实现。

1. **任务 1/3 保持三层判断。** 设备身份有效、App API 可用、学校业务会话可用是独立结论。现场 session200+check503 应保留设备身份，将学校标为 unavailable；显示缓存与“重试连接”。只有确认学校要求用户交互时转 reconnect_required。未知跳转和协议错误不能退化成“你离线了”。
2. **任务 2 将存储连续性作为第一类验收。** 旧版本升级后读到的是验证过程中旋转后的学校 Cookie；无点域/点域归一化保留来源语义；JW 与 Young 非冲突更新不相互丢失；真正冲突可观测且受控重查。Cookie-only 写入不能刷新学校核验成功时间。XDYou 的旧目录/唯一实例只是动机参考，小蜗的正确性依靠自身事务与合成测试证明。
3. **任务 4 明确合并粒度。** 合并的是同 device、school、generation 的完整恢复操作及其最终连接结果。不得直接缓存并复用登录返回的 CAS service-ticket URL；若内部有不同 target 的兑换步骤，按票据消费者分别串行或各自获取。已完成结果的 60 秒节流与 SingleFlight 分别实现、分别验收。多 worker 不以进程内锁冒充分布式协调。
4. **恢复期间保留最后有效数据，但不混淆时间。** 缓存数据仍展示真实 `fetched_at`；学校核验时间只由明确成功更新；存储更新时间只描述凭据写入。三种时间不得互相填充。
5. **新增针对性验收点。** 两个业务 target 并发时不能重复消费同一 ticket；用户取消学校窗口后身份与本机缓存仍在；学校暂不可用期间公开 API 正常；恢复重试成功无需再次人工登录；学校明确要求短信则只出现一个用户认证入口。日志不得包含 Cookie、token、验证码、学校密码或完整含票据跳转地址。

调研的实用结论是：可以借鉴 XDYou 让“本机已保存的身份与数据”不依赖每次学校探测立即成功的体验，以及会话读写、并发协调的工程细节；小蜗仍需修好自身的票据可靠保存与恢复结果分类，不能用保存密码、清空 Cookie 或延长本地过期时间替代这些修复。
