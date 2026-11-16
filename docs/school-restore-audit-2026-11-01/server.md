# 学校连接恢复：服务端审计（2026-11-01）

范围：当前工作区服务端代码、已有合成测试、临时合成复现。只审计与提出方案；没有修改生产代码、部署、访问真实用户 Cookie 或向学校发送探测。工作区原有大量未提交修改全部保留。本文不单独断言本次用户故障根因；线上触发条件应与总审计的只读观测合并判断。

## 结论

“实名/学号仍在，教务未连接”符合 v2 的身份与学校连接分离模型，不能据此认定 Android 安全凭据丢失。服务端没有关闭 App 的事件处理器，也没有在一次 `connections/check` 失败时清空学校 Cookie。

发现五项可由合成输入稳定复现的问题。其中旧会话升级丢失旋转 Cookie 最贴近“本次进入正常、下一次恢复才掉线”的时序，但是否在用户设备上触发仍未证实。追加现场只读元状态与 S5 相容：失败检查期间 Cookie 旋转也能刷新 `connected` 的时间，不能将该时间当作本次探测成功证据。

## 恢复链路与有效期

1. `xiaowo_web/main.py:254`–`277`：每个 bearer 请求读取加密设备 payload，将 Cookie 恢复到独立的 CASClient；`services/jw_session.py:92`–`105` 仅装载 Cookie、绑定已验证身份，不访问学校。
2. `GET /auth/mobile/session` (`xiaowo_web/api/routers/mobile_auth.py:101`–`103`) 直接读设备持久状态。`xiaowo_web/auth/mobile_sessions.py:68`–`75` 把保存的 `connections.jw.status == connected` 映射为 `jw_session=true`，身份取已验证 profile。这里没有学校探测，也没有连接状态陈旧时间判定。
3. `POST /auth/mobile/connections/check` (`mobile_auth.py:141`–`168`) 执行 `/home/menu` 探测；确认非临时失败才尝试正常 SSO 重定向恢复；`_probe_unavailable=true` 则返回 503。最终明确失败保存 `reconnect_required`，成功保存 `connected` 与 Cookie。
4. `services/cas_client.py:198`–`220`：网络异常、非登录重定向、非 401/403 的非 200 响应归为暂不可用；401/403 与已知登录重定向进入恢复。当前没有区分普通权限拒绝与认证失效的证据字段。200 只看 Location，未检查响应内容；这更可能造成假阳性，不是本次“未连接”的直接解释。
5. `services/jw_reconnect.py:14`–`65`：要求已验证 student_id 和 TGC，最多 8 次 HTTPS 白名单跳转；成功后再探测和核对学校学号。登录/挑战页需用户操作；无学校身份结果归临时不可用。
6. `xiaowo_web/main.py:293`–`298` 请求结束上报旋转 Cookie；worker clone 在 `services/jw_session.py:108`–`153` 使用独立 Cookie 快照，保留 revision 并上报。

| 生命周期 | 当前实现 | 与本次现象的关系 |
|---|---|---|
| v2 access | 12 小时 | 过期应由 refresh 恢复，不能等同学校掉线 |
| v2 idle | 30 天，每次发放 token pair 延长 | 失效会影响整个设备身份，通常不是只丢教务状态 |
| v2 absolute | 90 天 | 同上 |
| v1移动 bearer | 设置默认 30 天 | 可经 `/upgrade` 转 v2 |
| 浏览器学校 SessionVault | 默认 12 小时 | bearer v2 从设备 DB 取 Cookie，不经过该 TTL |
| 学校 Cookie | 没有项目内固定学校 TTL | 实际是否失效由学校决定；仅保存 name/value/domain/path，没有 expires 元数据 |

依据：`mobile_sessions.py:13`–`15,78`–`90`；`xiaowo_web/settings.py:154`–`161`；`xiaowo_web/auth/mobile.py:225`–`243`；`services/session_vault.py:105`–`116`。持久 `checked_at` 只是最后检查时间，不是学校到期时间。

## 已证实问题与触发条件

### S1：v1 → v2 升级丢失本次探测换发的学校 Cookie

- 代码：`xiaowo_web/api/routers/mobile_auth.py:129`–`138` 先用请求客户端 probe，再调用 `upgrade_device`；后者在 `xiaowo_web/auth/mobile_sessions.py:179`–`182` 重新读取 legacy sealed payload，直接创建 v2，并未读取 probe 后的 Cookie。
- legacy 请求没有旋转 Cookie 的兜底回存：`xiaowo_web/auth/mobile_connections.py:15`–`17` 仅为 v2 安装 reporter。
- 合成复现：有效 v1 登录；在升级 probe 成功的同时将同域 SESSION 换成新值；升级返回 200、`connected`，但 v2 数据库仍只有旧 Cookie。没有域名冲突或并发也能复现。
- 用户可见时序：客户端升级成功直接发布 bundle.session 并返回（客户端审计已确认 `mobile/src/login/controller.ts:180`–`182`），下一次冷启动/恢复的 check 才会实际使用旧票据。
- **已确认：旋转 Cookie 被丢弃。未确认：用户是否经过 v1 upgrade、该次学校探测是否换发并废弃旧 SESSION。**

### S2：Cookie 点域与无点域并存时，合法旋转快照被整体拒绝

- 导入将域名去掉前导点：`services/session_vault.py:110`–`112`。requests CookieJar 可同时保留 `jw.ustc.edu.cn` 和 `.jw.ustc.edu.cn` 的同名 SESSION。
- 导出再次去点但不合并：`xiaowo_web/auth/mobile_connections.py:6`–`12`、`xiaowo_web/api/routers/mobile_auth.py:160`–`162`。
- 校验器 `xiaowo_web/auth/mobile.py:158`–`163` 将相同 `(domain,name)` 判为重复并拒绝。
- 合成复现：给从 DB 恢复的客户端换发 `.jw.ustc.edu.cn` 的 SESSION，probe 成功；`/connections/check` 返回 400 `INVALID_COOKIES`，持久 Cookie 保持旧值；cleanup reporter 也拒绝保存。
- **已确认：该 CookieJar 形状会丢旋转结果。未确认：线上学校响应是否使用这样的 Set-Cookie 域属性。**

### S3：整设备 revision 竞争会丢弃独立请求拿到的新 Cookie

- `xiaowo_web/auth/mobile_sessions.py:216`–`234` 以整个设备 revision 比较；任何服务的状态更新都会 revision+1。
- `xiaowo_web/auth/mobile_connections.py:31`–`34` 遇到 revision 不匹配立即放弃，没有按 Cookie 基线比较或安全合并。
- 合成复现：两个客户端均基于 revision=N；请求 A 只把 young 状态改为 connected（Cookie 没动）；请求 B 随后拿到同域新 SESSION 并上报。B 被拒绝，DB 保留旧 SESSION。
- 这是防旧快照覆盖/退出后复活的保护机制，但它同时丢弃了不冲突的新 Cookie；不能简单去掉 revision 条件。
- **已确认：该并发顺序丢票据。未确认：用户恢复时是否有该顺序，或旧票据是否因此被学校废弃。**

### S4：SSO 超过 8 跳被误记为需要重新连接

- `services/jw_reconnect.py:24` 最多 8 跳，循环自然结束落到 `:65` 的 false，`_probe_unavailable` 仍为 false。
- 合成复现：8 次均为允许 HTTPS URL 上的 302；`/connections/check` 返回 200，保存 `reconnect_required`，虽然没有观察到登录页、401/403 或身份不匹配。
- **已确认：重定向上限分支分类错误。未确认：学校本次是否出现循环或长重定向。**

### S5：暂不可用时仅保存旋转 Cookie，也会刷新旧 connected 的 checked_at

- 控制流：`xiaowo_web/api/routers/mobile_auth.py:156`–`157` 已决定返回 503；`xiaowo_web/main.py:293`–`298` 的 finally 仍执行 reporter。若 Cookie 有变化且没有独立状态上报，`xiaowo_web/auth/mobile_connections.py:27`–`30` 以旧 payload 的 JW status 作为写入状态；`:31`–`34` 调用 `update_connection`，而 `mobile_sessions.py:229` 无条件用当前时间替换 `checked_at`。
- 新增两种合成复现：A）probe暂不可用同时旋转合法同域SESSION；B）probe要求重连，reconnect暂不可用同时旋转SESSION。两者都返回 503 `SCHOOL_UNAVAILABLE`，随后数据库 revision+1，JW仍为connected，checked_at刷新到失败检查时刻，TGC与SESSION名称保持且新SESSION保存成功。
- 总审计提供的现场聚合事实：23:38:41 `/mobile/session` 200、probe日志HTTP302、`/connections/check` 503；随后只读元状态观察到 revision 从1变2，状态仍connected、checked_at变为该时刻、TGC/SESSION仍存在。**上述观察与本合成路径完全相容，但没有读取/比较现场Cookie值，不单凭revision增加断言一定由该路径写入。**
- 判断：临时网络/学校失败后保留最后已知connected是合理保护；保存学校已换发的Cookie也合理。**缺陷在于Cookie-only更新复用连接检查写接口，刷新了旧状态的checked_at，且数据模型未记录本次503结果，无法区分“上次成功状态”与“本次检查结果”。** 这属于状态记录与可观测性缺陷，不能把 `connected + 新checked_at` 解读为“刚检查成功”。
- 当前前端生产逻辑只保存/校验该字段：`mobile/src/login/token.ts:21`–`25`；检索未发现前端用 `checked_at` 做显示、恢复门控或过期计算。因此它不是本次503导致离线提示的直接原因，而会误导运维判断；本次503的具体上游原因仍待不含凭据的响应分类证据。

## 已排除/尚不能证明

- **不是“check失败主动清Cookie”**：失败分支 `mobile_auth.py:158`–`167` 传 `cookies=None`；`mobile_sessions.py:230`–`231` 只在非 None 时替换。合成测试确认失败前后 Cookie 完全一致。
- **不是 v2 fast restore 一定访问学校**：现有测试明确禁止其调用 `probe_jw_session` 并通过。
- **不是发现12小时配置就能解释**：浏览器学校 vault、v2 access、v2 device 是不同生命周期。
- Cookie 仍存在只能证明已保存，不能证明学校仍接受；真实到期、SSO要求再次验证、学校端撤销均仍可能。
- 缺少连接失败原因码与探测结果分类，当前 persisted `reconnect_required` 无法倒推出是哪一个分支触发。
- 暂未证明 Android关闭导致任何服务端写入；应从恢复时刻的请求序列和状态变化取证。

## 建议最小修复顺序（尚未执行）

1. **升级不丢票据**：将强 probe 后已验证的 Cookie 快照交给原子升级事务，创建 v2 时保存最终快照；保留重复 request_id、旧 token 吊销和并发升级约束。加入“probe换发SESSION→升级→下一次check使用新值”回归。
2. **统一 Cookie 导入/旋转规则**：明确 host-only/domain 属性策略，处理 dot-domain 等价冲突，以本次响应的已验证旋转值为依据，避免依赖 CookieJar 遍历顺序随意选一个。覆盖初次授权、check、worker reporter、升级四入口。
3. **只允许安全的并发合并**：保持设备存活/撤销/generation校验；只在对应 Cookie 的持久当前值仍等于请求基线时合并本次变更，冲突则丢弃并可重查。分离服务状态版本，避免仅 young 状态更新阻塞 JW Cookie。也可先串行同设备学校连接更新，但需考虑 worker/多进程。
4. **完善分类与可观测性**：重定向上限归临时不可用；增加无敏感值的 reason code、probe/reconnect耗时、Cookie写入成功/冲突/格式拒绝计数。Cookie-only持久化应保留原 `connections` 与 `checked_at`，不要伪装为一次同结果检查；若需记录失败尝试，分开表示最后成功时间、最后尝试时间和结果，并同步移动端严格schema。401/403的语义须基于学校实际响应特征确定。不能仅延长TTL或把所有失败都显示connected。
5. **验收**：合成验证上述路径，加真实设备“登录→划掉→重开”“断网/学校暂不可用→恢复”“access过期续期”“v1升级后重开”；只在用户批准的实际连接验证中使用学校凭据。当前审计不执行登录或学校探测。

## 验证记录

- `.venv-local/bin/python -m pytest tests/web/test_mobile_sessions_v2.py tests/web/test_school_reconnect.py tests/web/test_mobile_context.py -q`：**35 passed**，11.49s。
- `PYTHONPATH="$PWD" .venv-local/bin/python -m pytest /tmp/test_school_restore_server_audit.py -q`：**5 passed**，8.45s。临时文件为合成复现，断言当前错误行为和失败不删Cookie；不代表缺陷已修复。网络被测试夹具阻断或替换。
- 合成脚本已按审计授权保存为 `docs/school-restore-audit-2026-11-01/server-synthetic-repro.py`；可用 `PYTHONPATH="$PWD" .venv-local/bin/python -m pytest docs/school-restore-audit-2026-11-01/server-synthetic-repro.py -q` 重跑。
- 追加 S5 的 probe/reconnect 两参数后，使用上述持久路径重跑：**7 passed**，5.19s。测试将合成时间推进60秒，分别确认503之后的status、checked_at、revision及Cookie保存形状；未访问真实学校。
- 合成测试使用临时数据库和固定虚构身份；没有输出/读取真实凭据。测试运行伴随与本次无关的本地 reranker 文件权限警告；5 项断言均通过。
- 仓库没有 `.venv/bin/python`，使用已存在的 `.venv-local/bin/python`；未安装依赖。
