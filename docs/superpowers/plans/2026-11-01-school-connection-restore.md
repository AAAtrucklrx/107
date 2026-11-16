# 学校连接可靠恢复实施方案

> **2026-11-02 更新：实施安排已由 [APK 优先的精简方案](2026-11-02-apk-first-school-restore.md) 取代。** 本文保留调查背景；不得把本文较大的协调层、重试与状态扩展同新版叠加实施。

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement task-by-task. 本文是待实施方案；不得把审计用例通过说成修复完成。

**Goal:** 普通关闭/划掉再打开保留小蛙身份，并可靠恢复仍有效的教务连接；暂时无法核验时显示缓存与重试入口，只有明确需要人工认证才要求登录。

**Architecture:** 保留 Capacitor/React + Keystore + FastAPI 加密设备会话。将学校认证结果、最新 Cookie 保存、检查可用性分开处理；保留强制退出和账号隔离，兼容旧 APK。

**Tech Stack:** 现有 TypeScript/React、Capacitor Android、Python/FastAPI、requests、SQLite/AES-GCM、Vitest、pytest。

**Spec:** [调查与建议](../../school-restore-audit-2026-11-01/README.md)。已确认现场 `/mobile/session=200`、学校探测 302、`/connections/check=503`；具体恢复失败分支尚未被现有日志辨明。

## GitHub 调研后的补充决策

本节为 2026-11-01 用户要求参考“我的科大”和西电项目后补充；仍处于方案阶段。

- XDYou 的 [NetworkCookieJars](https://github.com/BenderBlog/traintime_pda/blob/e780e4d01ea740c979ff5c31b9db439dbc586864/lib/repository/network_client.dart#L19) 说明多个持久 CookieJar 会互相覆盖。借鉴“统一所有权”，但它是单用户客户端；小蛙服务器必须仍按账号/设备/generation 隔离，绝不能建立所有用户共享的 CookieJar。
- XDYou 的 [IDSSession](https://github.com/BenderBlog/traintime_pda/blob/e780e4d01ea740c979ff5c31b9db439dbc586864/lib/repository/ids_session/ids_session.dart#L48) 将认证串行化，避免共享一次性 service ticket。任务4只能合并同目标完整恢复后的状态；JW、Young 的票据签发与消费不得共享一次返回值。
- 借鉴 XDYou [FetchResult](https://github.com/BenderBlog/traintime_pda/blob/e780e4d01ea740c979ff5c31b9db439dbc586864/lib/model/fetch_result.dart) 的缓存来源、时间、原因。小蛙已具备 `personalCache.ts` 的 fetchedAt/stale/error，不重复建设缓存库；把这些信息统一呈现，保持失败不覆盖旧数据。
- “我的科大”的 WebView 登录与有界后台同步作为交互参考。其本地密码自动填充不属于小蛙方案；学校要求人工验证时显示学校页面，App 身份与已缓存数据仍保留。
- [补充参考](../../school-restore-audit-2026-11-01/additional-references.md) 说明安全持久化与学校真实过期互相独立；不通过 `ignoreExpires`、写远期 expires 或定时无限保活制造长期在线。
- 官方已公开 OAuth2/OIDC 文档，长期路线改为“取得接入资格并确认原生 PKCE/续期和业务数据授权后迁移”，而非假设学校尚未提供这些协议。它不阻塞本次修复，也不能被当作当前已获批能力。

## 全局约束

- 不改问答、选课等业务工具逻辑；不操作旧服务器 114.214.241.119。
- 不写明文 Cookie、token、密码、ticket 或个人数据到日志；诊断只输出安全枚举、状态码、耗时和计数。
- 不让 temporary/unavailable 伪装为刚刚验证成功，不把服务不可用自动等同认证到期。
- 保留 Keystore 持久化与加密个人缓存，保留显式退出撤销与请求 epoch/generation 守卫。
- 不绕过学校验证，不无限放宽重定向，短信与风控挑战仍由用户完成。
- 12 小时 access、30 天 idle、90 天 absolute 暂不调整；本轮修复无需变更该产品策略。
- 本轮仅调研与方案；后续获准实施后再修改、测试，并按授权范围备份、部署、构建/安装及真机验收；不自动提交用户已有未提交改动。

## 审查重点

- API 可达但学校 503：只降级学校连接，不把整个 App 断网（任务 1、3）。
- Cookie 换发发生在失败请求中：允许按明确规则保存凭据，但不能刷新成功核验时间（任务 2）。
- 并发 Young 状态更新或旧请求迟到：不能丢独立旋转，不能覆盖较新票据或复活退出账号（任务 2）。
- 旧 APK 与 v1 升级：保持原有返回字段/状态码兼容，保存升级校验后的票据（任务 1、2）。
- WebView 清理失败晚于初始化：账号可用，但重连入口必须显示具体恢复错误（任务 3）。

## 任务 1：明确学校检查结果与诊断边界

**文件：** `services/cas_client.py`、`services/jw_reconnect.py`、`xiaowo_web/api/routers/mobile_auth.py`、`xiaowo_web/errors.py`、`tests/web/test_school_reconnect.py`。

**接口：** 增加只包含安全字段的 `SchoolConnectionResult`：`outcome` 为 `connected | reconnect_required | unavailable`，`reason` 为固定枚举，另含可选 `http_status`、`stage`、`redirect_count`。保留现有 `probe_jw_session()/reconnect_jw_session()` 布尔包装以免破坏旧调用者；新 `/connections/check` 使用明确结果。`ApiError` 和错误响应增加可选、固定枚举的 `reason/stage`，没有值时保持原格式，不接受任意异常对象/响应正文；暂不可用继续兼容 503 `SCHOOL_UNAVAILABLE`。

- [ ] 加失败测试：已知登录跳转可走正常 SSO；未知/不支持跳转、网络/TLS异常、学校 5xx、无 Location、总超时、跳转超限均是 unavailable；明确登录/短信挑战页面才为 reconnect_required。断言检查失败不刷新 last_success_at。
- [ ] 运行 `.venv-local/bin/python -m pytest tests/web/test_school_reconnect.py -q`，确认新增期望在旧实现失败。
- [ ] 实现分类，区分 `probe` 与 `sso_restore` 阶段。记录固定 reason、HTTP 状态和耗时；不记录响应正文或带查询参数的 URL。200 响应需按真实 `/home/menu` 返回契约确认，不能仅凭状态码证明有效。
- [ ] 运行上述测试及 `tests/web/test_mobile_auth.py tests/web/test_mobile_sessions_v2.py tests/web/test_mobile_context.py`；旧 APK 契约保持通过。

现场 302→503 的具体分支必须通过后续获准的正常 App 复测拿到 reason 后决定如何适配；没有证据时不得靠扩大白名单或无条件返回 connected 解决。

## 任务 2：可靠保存学校票据与连接状态

**文件：** `xiaowo_web/auth/mobile.py`、`xiaowo_web/auth/mobile_sessions.py`、`xiaowo_web/auth/mobile_connections.py`、`xiaowo_web/api/routers/mobile_auth.py`、`services/session_vault.py`、`tests/web/test_mobile_sessions_v2.py`；必要时创建 `tests/web/test_mobile_connection_updates.py`。

**接口：** 升级事务接收 `verified_cookies`；统一 Cookie 规范化入口供导入/升级/check/reporter 使用。新增内部更新方法 `merge_connection_update(token, connection_generation, baseline_cookies, cookie_delta, outcome)`，返回 `applied | conflict | revoked`。`outcome=None` 表示仅 Cookie 更新，不改变连接状态或成功时间。沿用设备加密结构，新增字段保持旧记录可读。

- [ ] 将审计的 5 类服务端错误用例改为正确期望：升级保存旋转后 SESSION；点域与无点域按响应来源/基线处理；Young 状态更新不阻塞独立 JW Cookie delta；真正冲突拒绝覆盖；失败检查 + Cookie 变化不刷新成功时间。
- [ ] 加 logout/generation/账号隔离回归：退出后迟到写入拒绝；不匹配设备或基线不得合并；删除 Cookie 也必须遵守相同冲突规则。
- [ ] 运行新增用例确认旧代码失败，然后实现原子写入。不得通过去掉 revision 检查或“取 CookieJar 最后一个”解决；同名不同作用域必须有明确 provenance，无证据的冲突返回 conflict 并触发受控重新核验。
- [ ] 保存学校响应中已知的 Cookie 作用域/到期/secure 等元数据，兼容现有 name/value/domain/path 记录。初次移动导入未提供的属性保持未知，不编造到期时间或把 host-only 与 domain Cookie 随意视为同一票据；覆盖旧记录迁移失败可恢复的测试。
- [ ] 将凭据更新时间与连接确认时间分离。仅明确 connected 结果更新服务器加密 payload 内的 `last_success_at`；该新字段不加入当前移动 credential record。保留现有 `checked_at` 兼容，并定义其为明确检查结果时间，Cookie-only 写入不更新它。
- [ ] 运行 `.venv-local/bin/python -m pytest tests/web/test_mobile_auth.py tests/web/test_mobile_sessions_v2.py tests/web/test_mobile_context.py tests/web/test_school_reconnect.py tests/web/test_mobile_connection_updates.py -q`，结果全通过。

## 任务 3：恢复状态与前端提示

**文件：** `mobile/src/login/controller.ts`、`mobile/src/login/token.ts`、`frontend/src/types.ts`、`frontend/src/lib/api.ts`、`frontend/src/session/SessionProvider.tsx`、`frontend/src/workspaces/ProfileWorkspace.tsx`、`frontend/src/App.tsx`、相关 mobile/session 测试。新增 `frontend/src/lib/schoolConnection.ts` 集中计算展示状态。

**接口：** controller snapshot 新增 `schoolConnectionState: checking | connected | unavailable | reconnect_required | unknown` 与安全失败 reason；区分 `apiUnavailable`/实际网络离线和单独学校不可用。`ApiErrorShape`、`ApiClientError` 和 `parseResponse` 仅透传任务1的枚举 reason/stage，暂态字段只留在内存。`getSchoolConnectionView(session, snapshot)` 返回统一文案/动作。保留服务端旧 `jw_session`，禁止把 unknown 改成 true。

不扩展本轮 native credential record schema：`token.ts` descriptor 仍只保存现有身份/连接字段；`CredentialPolicy.java` 严格白名单保持。若后续决定持久化新的时间/原因字段，必须同步 descriptor、Android 白名单及原生测试，不能把新增任意字段直接写入 Keystore record。

- [ ] 加测试：冷启动先恢复身份与缓存，显示“正在恢复学校连接”；session200+check503 保留身份，显示“学校暂时不可用，显示本机数据”及“重试连接”；App 普通公开请求保持在线；真正 reconnect_required 才突出“重新认证”。
- [ ] 加恢复测试：成功 retry 无需再次手动登录；恢复过程中不闪强制登录提示；本机存储失败、API失败和学校失败分别给出正确提示；显式退出仍清理身份与个人缓存。
- [ ] 加 native cleanup 延迟失败测试，断言最终 snapshot 暴露 schoolLoginError，重连入口不能静默无反应。epoch 过期结果不得污染新会话。
- [ ] 实现状态投影、阶段化错误与 cleanup 结果发布。学校不可用时保留缓存、显示数据更新时间；“重试连接”只触发检查，不能隐式打开密码/SMS页面。修改 `SessionProvider` 个人数据刷新门控：本轮学校状态确认为 connected 才启动个人刷新；不能因历史 `jw_session=true` 绕过，也不能以整个 App offline 代替学校状态。公开请求继续按实际网络/API可用性处理。
- [ ] 在 frontend 运行 `npm test -- src/lib/mobileSessionV2.test.ts src/lib/mobileLogin.test.ts src/session/SessionProvider.mobile.test.tsx src/App.mobile.test.tsx src/App.mobile.race.test.tsx`；新增 Profile/投影用例纳入同次验证。

## 任务 4：检查合并、有限重试与续期

**文件：** `mobile/src/login/controller.ts`、`frontend/src/lib/mobile.ts`、服务端移动连接检查模块、`frontend/src/lib/mobileLifecycle.test.ts`、`tests/web/test_mobile_sessions_v2.py`。

**接口：** `checkConnections({ force?: boolean })` 保留零参数兼容。建议自动前台/联网事件在成功检查后的 60 秒内复用状态；手动重试可绕过该节流。同设备同学校恢复请求合并，作用域绑定 generation，不能把其他设备/账号结果复用。

合并的是相同服务的完整恢复结果，不是含 service ticket 的 Location URL。目标服务不同的认证过程串行使用该设备的 SSO 凭据，各自消费自己的票据；已有业务数据读取仍可并行。学校页面出现人工挑战时只显示一个交互窗口，不让后台多个刷新同时弹窗。

- [ ] 加假时钟测试：同一轮多次 foreground/network 事件只触发一次检查；网络恢复触发合理重试；小蛙设备认证 401 先续期，refresh 明确失效/撤销才退出设备身份；学校 401、refresh 超时/503 不清设备身份；access 过期不等于学校过期。
- [ ] 加跨服务测试：同时刷新 JW 和 Young 时，二者不得重复消费同一 ticket；两个账号/设备的认证与 Cookie 不能串用。单个完整恢复结束后可以重新读取持久连接结果，不能复用中间认证 URL。
- [ ] 仅对明确暂时失败最多自动重试 1 次（约 2 秒退避）；认证要求、格式400和本机写入错误不自动循环；离线/退出/epoch改变立即终止。确保未超过既有请求总体超时预算。
- [ ] 重试仅针对可安全重放的检查/只读数据请求。不得盲目重放消费 ticket 的请求或学校写操作；恢复票据已消费而结果未知时，先重新核验最终业务会话，必要时开启一次新的有界正常 SSO 流程。
- [ ] 实现合并与重试，服务器部署为多进程时不得仅依赖单进程全局锁宣称跨 worker 合并已实现。已发生 Cookie 旋转时先遵守任务2的保存/冲突规则，再决定重查。
- [ ] 运行 mobileLifecycle/mobileSessionV2 及服务端并发测试，确认请求次数、取消和无账号复活。

## 任务 5：发布与真机验收（后续实施阶段）

- [ ] 完成针对性测试后运行仓库要求的后端/前端完整检查，并审查本次差异；只包含本方案所需修改。
- [ ] 按现有发布流程对新服务器做加密备份、部署兼容后端，构建服务器版 APK；不读取或公开用户 Cookie。
- [ ] 真机覆盖：登录→划掉重开→身份/缓存立即可见→可用学校会话自动恢复；普通返回/后台切换同样通过。
- [ ] 实测本次 302→503 的具体 reason，修复实际协议适配或明确临时外部故障后重复验证；不可仅因为缓存仍显示 connected 就验收通过。
- [ ] 合成/真机组合覆盖短暂断网、学校不可用、12小时access自动续期、旧版本升级、JW与Young同时刷新、真实SSO失效需人工短信，以及显式退出后迟到请求不能复活账号。
- [ ] 记录 APK 版本/哈希、请求次数/状态和不含敏感值的测试结果。服务端正常但学校故障时，公开问答可继续，学校个人数据明确为缓存。

## 完成标准

普通关闭不删除身份，不凭一次暂时失败强制重登；正常可复用的学校会话恢复成功；真正失效被清楚说明；Cookie 旋转不丢失，失败不伪造成功时间；用户主动退出仍彻底生效。学校撤销或强制挑战不能承诺永久免登录。
