# Android 客户端学校连接恢复审计

日期：2026-11-01。范围：当前工作区源码，只读审计及合成验证；未修改业务代码、未构建或部署、未访问或退出真实账号。工作区已有大量未提交改动，本报告不把 HEAD 当成手机安装版本。

## 结论

1. 当前 v2 客户端将“小蛙设备账号”和“学校会话”分开保存。普通关闭、冷启动、后台恢复没有调用账号 logout 的路径；学校临时 WebView 清理也不清除 Keystore 中的设备凭据。**不能仅凭“教务未连接”判断 App 丢失了账号。**
2. 已确认状态展示缺陷：`unknown`、验证中的旧快照、确实需要重连均会被 Profile / App 以 `jw_session === false` 展示为未连接或要求重连。Profile 同时隐藏刷新入口。合成验证已复现。
3. 已确认恢复操作缺陷：v2 冷启动中，若学校 WebView 清理晚于账号检查完成才失败，内部禁止再次打开学校页，但未把错误发布给 UI，导致重连操作无提示、无反应。合成验证已复现。
4. 暂时网络失败不会删除 v2 设备凭据；但它会保留之前保存的学校连接快照。若此前快照为 false，重启后仍可能显示未连接。这里的 false 从服务器会话或之前持久化状态而来；**尚无客户端或真实设备证据证明本次现场究竟属于 unknown、reconnect_required、旧版本或真正失效。**

## 用户新复现提示的准确含义

审计期间用户补充：划掉 App 后重新打开，出现“暂时无法同步，显示本机保存数据”；主审计核对手机为 **1.3.2 / code11**。当前源码唯一对应文案在 `controller.ts:116`：“暂时无法同步，显示本机保存的数据。” 下面结论以安装包确实使用该分支为前提，需与安装包资源比对结合。

**可得出的结论：**

- 已恢复 v2 `tokens.record`，进入了 `checkOnline`；异常处理时仍为当前 epoch，且离线身份有效期未过。该分支仍发布 ready 和保存的账号，不是主动退出登录。
- 某个同步步骤抛出了未被识别为最终 401 的异常。当前代码中的确认 401 走 114 行 `expired()`，不会走 116 行这个文案。
- 因而单凭这个提示，不应要求用户再次输密码来证明 App 账号存在；首先应查具体失败阶段和错误类别。

**不能得出的结论：**

- 不能确定一定是学校 `/connections/check` 返回 503，更不能确定学校 Cookie 已过期。相同 catch 覆盖预刷新、GET `/mobile/session`、POST `/connections/check`、本机写回及描述校验。
- 不能确定是断网。0/超时/5xx、refresh 写入失败、session 写入失败、身份描述不符合约束等非 401 异常均会显示同一句话；当前客户端把这些原因合并，文案丢失了阶段及错误码。
- 不能确定“教务未连接”来自本次实时检查。显示值可能是启动前的旧快照，也可能是 GET session 已写回的中间快照；真正学校检查可能尚未成功完成。
- 不能据此认定 Keystore 凭据被关闭操作清除了，或本机学校 WebView cleanup 导致服务器 Cookie 撤销。cleanup 有独立 catch 和 `schoolLoginError`，不会直接进入这句同步提示。

下一轮最小诊断建议：记录不含凭据/身份的阶段枚举（restore / refresh / session_read / session_persist / connection_check / connection_persist）、HTTP 状态及稳定错误码、`had_record`、`offline_valid`、`jw.status`、`checked_at`；绝不记录请求体、Authorization、Cookie 或完整账号 session。服务端聚合 `/refresh`、`/session`、`/connections/check` 状态与此时段即可先区分主要路径，无需对真实账号 logout 或重新登录。

## 状态和生命周期证据

| 场景 | 当前代码路径 | 凭据/学校状态行为 |
| --- | --- | --- |
| v2 冷启动 | `mobile/src/login/controller.ts:161-175` | 并行清理学校临时浏览器；`tokens.restore(apiBase)`；离线有效期内先发布保存的 `record.session`，附 `offline=true, verifying=true`；再检查连接。 |
| 在线检查 | `controller.ts:94-117` | 必要时 refresh → GET `/auth/mobile/session` → 保存并发布 session → POST `/auth/mobile/connections/check` → 保存最终 session。GET 返回的是服务端状态快照，未保证此刻学校可达。 |
| 回到前台/恢复网络 | `frontend/src/lib/mobile.ts:38-44` | `checkConnections()`；未调用 `logout()`、`expired()`、`tokens.clear()` 或学校 cleanup。并发检查由 `controller.ts:88-92` 合并。 |
| Android 返回键 | `frontend/src/lib/mobile.ts:57-71` | 登录窗口中取消；其他页面导航回首页；首页最小化 App。不是退出账号。 |
| 请求失败 0/408/503 等 | `controller.ts:112-117`; `frontend/src/lib/api.ts:59-79` | 保留凭据，离线有效期内显示保存的账号及快照；超过离线期限进入登录页但此分支仍未清除凭据。 |
| 已确认设备认证 401 | `controller.ts:71-73,103-114,333-343`; `frontend/src/lib/api.ts:99-117` | 先按情况续期；最终设备认证失败才清除本机凭据、进入登录页。 |
| 用户主动退出 | `frontend/src/session/SessionProvider.tsx:222-237`; `controller.ts:310-330` | 清除本机设备凭据与个人缓存、清理临时学校浏览器，尝试服务端撤销。与普通关闭明确分开。 |
| v1 → v2 | `controller.ts:76-86,180-182` | 尝试 `/auth/mobile/upgrade`；成功保存 v2 bundle 后直接 ready；404 才回退老 `/auth/session`。该次不额外运行连接检查。 |
| v1 无法升级 | `controller.ts:184-196` | 老 `/auth/session` 若身份未认证或 `jw_session=false` 则删除旧令牌；upgrade 503/409 不进入此回退，保留凭据但展示登录错误。 |

### 持久化边界

- `mobile/src/login/token.ts:38-60`：恢复 Keystore record 时校验 API base、owner hash、账号描述和令牌格式。学校连接的布尔及三态由 `descriptor()` 原样裁剪保存（17-25），并无启动时主动改为 false 的操作。
- `token.ts:62-83`：新 bundle 和后续 session 原子写入；`updateSession` 保存服务端返回的学校状态，不验证学校自身。
- `token.ts:86-98`：先持久化 refresh/upgrade request_id，再发送轮换请求，支持响应丢失重试。已有合成测试覆盖退出过程中的延迟轮换结果不能复活账号。
- `mobile/android/app/src/main/java/cn/xiaowo/app/TokenVault.java:19-22,39-53`：设备凭据保存在独立 `xiaowo_secure_token` SharedPreferences，通过 Android Keystore AES-GCM 加密。仅 `remove()` 清除凭据；读取解密/格式失败会删除损坏记录并返回空，这属于存储损坏路径，不是关闭 App 的常规行为。
- `SecureTokenPlugin.java:42`：插件销毁只关闭 worker，不调用 vault.remove。

### 学校 WebView 清理边界

- `SchoolLoginPlugin.java:19,26-27,32-33`：插件载入、成功关闭、cleanup、销毁均清理学校临时环境。
- `SchoolProcessClient.java:118-164`：停止学校独立进程、等待死亡，再调用 `SchoolProfileFiles.delete`。
- `SchoolProfileFiles.java:11-24`：仅删除 `app_webview_school_login`、`app_hws_webview_school_login`、`cache/webview_school_login`；不删除 `xiaowo_secure_token` 或个人缓存库。
- `SchoolLoginActivity.java:137-138,241-251,276-280`：销毁学校页及独立进程；没有向学校发 logout、没有调用设备凭据删除。

因此“每次学校浏览器被清理，所以学校服务端 Cookie 自动失效/设备账号自动退出”不由当前代码支持。服务器已导入 Cookie 与本地临时浏览器是两份状态；服务器后续能否续接由其 Cookie/会话逻辑决定。

## 已确认缺陷 A：学校状态语义被布尔值压平

证据：

- `frontend/src/workspaces/ProfileWorkspace.tsx:15,24-35` 只读取 `session.jw_session`，不读取 `mobileState.verifying`，也不读取 `connections.jw.status`。false 一律“教务未连接”。
- 同文件 50 行仅 `connected=true` 时提供“刷新个人数据”，51 行对 false 提供“连接学校账号”。用户看到的是重新登录入口，缺少直接重试学校检查入口。
- `frontend/src/App.tsx:131` 对所有 v2 `!jw_session` 显示“学校连接需要更新”及“重新连接”，未区分 unknown、恢复中的旧状态、暂时校验失败。
- `SessionProvider.tsx:143-164` 将 controller 每次 ready 快照立即交给 UI；`acceptPersonalSession` 在 100 行已经使用 offline/verifying 阻止未经验证时抓取个人数据，说明这些恢复阶段在当前设计中确实存在，但 Profile/App 未使用。

可复现时序（仅合成数据）：

1. 加密存储中的账号正常，学校连接 initially connected。
2. GET `/auth/mobile/session` 返回合法账号、`connections.jw.status=unknown`、`jw_session=false`。
3. POST `/auth/mobile/connections/check` 返回暂时性 503。
4. controller 保留设备凭据，状态为 ready/offline；但第 2 步 false 快照已被持久化（controller 105 行）。
5. 真正的 Profile 组件渲染“教务未连接”，即使输入 `mobileState.verifying=true` 也一样，且隐藏刷新入口。
6. 再次冷启动遇到 503，恢复同一个 false 快照。
7. 后续一次成功 check 即恢复“已连接教务”，无需新学校登录。

限制：服务端当前新建设备默认 connected；unknown 能否出现在本次真实会话需用服务端脱敏状态证据确认。该复现证明 UI 与持久化行为，不证明用户现场一定遇到了 unknown。相同展示逻辑也会应用于上次保存的 reconnect_required，导致验证还没完成时先出现重连提示。

最小修复建议：

- 用统一的展示函数消费 `connections.jw.status`、controller `verifying/offline` 和保存/检查时间。验证中显示“正在检查学校连接”；暂时失败显示“暂时无法验证，可重试”；仅确认 `reconnect_required` 时提供强重连提示。
- 为未知/暂时失败提供直接调用 `reload/checkConnections` 的“重新检查连接”，不要只留下打开学校认证页面的按钮。
- 不应通过把 unknown/false 改成 true 来掩盖问题，也不能把旧 connected 状态冒充刚验证成功。保留账号和缓存与确认学校实时可用是两回事。

## 已确认缺陷 B：晚到的学校清理失败未发布到 UI

证据：

- `controller.ts:168` 启动 `const cleaning = cleanupSchoolData(epoch)`，然后并行恢复并检查 v2 账号。
- `cleanupSchoolData` 的 catch（150-156）只赋值私有 `schoolLoginError`，不通知订阅者。
- v2 分支在 173 行完成连接检查（可能已发布最终 ready），174 行等待 cleaning，175 行直接 return。
- UI snapshot 仅在 `update()`（125-127）把私有字段复制出来。
- 后续 `start()` 在 201 行检查私有 `schoolLoginError`，有值立即返回。因此内部被禁止打开，但现有 snapshot 没有错误说明。

合成验证：令 cleanup 延迟到在线 session/check 已成功发布 ready 后才以 `WEBVIEW_UPDATE_REQUIRED` 失败；`initialize()` 完成后 snapshot.schoolLoginError 仍 undefined；调用 `start()` 不调用 native.open，仍没有错误提示。

最小修复建议：在当前 epoch 的 cleanup 结果落定后发布一次包含最新错误字段的 snapshot，且不撤销已恢复的账号；失败与成功清除旧错误都要通知 UI。保留 epoch 守卫，防止上一轮 cleanup 覆盖新登录。

## 迁移与现场关联待证

- v1 upgrade 成功后客户端直接使用响应中的 session（controller 180-182），所以服务端必须保证该响应及落库 Cookie 均来自正确的最新学校状态；客户端不会在这次启动立即再次发现失效。
- 后端审计发现 probe 与 Cookie 落库之间的可能缺口，应由服务器报告及合成验证定论；不能仅以客户端没有第二次 check 宣称这是独立客户端 bug。
- 手机实际安装版本、其内嵌 bundle、第一次失败发生在冷启动还是 resume、当时 `connections.jw.status` / check 的 HTTP 状态都需要与发布证据结合。本报告不读取真实令牌、Cookie、姓名、学号或个人数据。

## 验证

现有前端定向回归：**7 文件、77 测试通过**。

```text
npm test -- src/lib/mobileLogin.test.ts src/lib/mobileSessionV2.test.ts src/lib/mobileLifecycle.test.ts src/lib/api.mobile.test.ts src/session/SessionProvider.mobile.test.tsx src/App.mobile.test.tsx src/App.mobile.race.test.tsx
```

运行目录：`frontend`。覆盖 v2 恢复、暂时失败保留凭据、401 撤销、refresh 幂等、v1 upgrade 响应丢失、登录/退出竞态、网络与前台生命周期、个人缓存恢复。没有运行需真实设备的 instrumentation tests。

额外审计脚本：`/tmp/xiaowa-school-restore-client-audit-20261101/repro.mjs`，**5 项合成检查通过**。脚本编译当前未修改的 controller/token/Profile 源码，使用内存存储、合成身份和注入的请求函数；没有网络请求。检查项：unknown+503 持久化、二次启动旧快照、真实 Profile 文案及按钮、成功 check 无需新登录恢复、晚到 cleanup 失败隐藏错误。

```text
node /tmp/xiaowa-school-restore-client-audit-20261101/repro.mjs
```

业务文件未改；本轮仅新增本审计文档以及 `/tmp` 的合成脚本及编译产物。

后续归档：主审计将同一脚本保存为 `docs/school-restore-audit-2026-11-01/client-synthetic-repro.mjs`，改为从脚本位置定位仓库并创建临时编译目录。运行 `node docs/school-restore-audit-2026-11-01/client-synthetic-repro.mjs` 再次确认 **5 项通过**。仍无网络调用和业务代码修改。
