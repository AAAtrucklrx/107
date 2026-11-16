# 个人数据缓存与青春科大本人概览

用户要求应用端保存本人数据，每次登录刷新，并让 Young 支持本人数据而非统一服务器样本。保留现有奶家口袋 UI、React/Capacitor 和正常学校认证。

## 行为

- 服务器验证登录后，后台刷新课表、成绩概览、课程、培养方案及 Young 本人概览。页面共享同一账号数据，切页不重复请求；再次登录及手动刷新重新请求。
- 各资源独立记录成功数据和更新时间。网络失败保留同账号上次成功值，显示缓存/失败提示；错误不能转成“没有课程/活动”。Young 分区部分失败保留该分区原成功值及时间。
- Android 使用独立 Keystore AES-GCM 密钥与 no-backup 原子密文文件，单账号、最多 1 MiB。账号命名空间包含规范 API 来源和服务端验证学号。浏览器仅内存缓存，不写明文 WebStorage；iOS 暂无原生持久化实现。
- 资源超过 7 天丢弃；退出、确定认证失效、匿名切换、换账号清理。以 generation、AbortSignal、原生 lease 和 bearer 绑定阻止迟到写入。
- 冷启动仍需原有服务端身份验证。缓存不恢复认证权限，不宣称支持离线登录。
- 不缓存完整 auth/session 响应、Cookie、Young token、CSRF、密码或验证码。既有学校 Cookie 仍由后端加密管理。

## Young API

`GET /api/v1/academic/young`，必须真实 CAS 身份且 `current_client.student_id` 与 principal 相符；不接受客户端传学号。使用正常学校 SSO 获取短期 Young 会话，仅服务器内存保存。

响应字段：schema_version=1、owner.student_id、fetched_at、source(kind=young_live)、profile(total_hours、modules[{key,name,hours,score}])、labels[{id,name,chosen_at}]、pending_activities[{id,item_id,name,start_time,end_time,state}]、sections(profile/labels/pending_activities，各含 status/fetched_at/complete/error)、limitations。

profile.username 必须与认证学号一致。学时/成绩缺失为 null，不猜 0。待参与只代表待参与，不能称完整报名历史。分页须有界且不能把第一页冒充全部。Young 自身认证问题返回 409 YOUNG_AUTH_REQUIRED，不误撤销有效 App bearer。个人接口不回退共享 YOUNG_TOKEN 或服务器样本。禁止使用未按用户隔离的 `/personal/scExperience/list`。

## 逐资源账号归属

既有四个 `/academic/*` 响应统一增加 `schema_version:1`、`owner.student_id`、`scope:account|demo`、`fetched_at`，由路由当前 principal 覆盖写入，不信任业务层/客户端的 owner。前端在显示和缓存前核对每个响应归属；发现不一致立即清旧缓存并重新验证 session，防止另一个浏览器标签页切换 Cookie 后串号。

## 原生契约

Capacitor `PersonalData`：`open({owner}) -> {lease,snapshot:string|null}`，`replace({owner,lease,snapshot:string})`，`clear()`。owner 为 SHA-256 64位十六进制；snapshot 为 `{schema_version:1,resources:{...}}`。原生独立验证大小、schema、敏感字段，owner 和内容均在密文中。`SecureToken.remove` 同步作废 lease 并清缓存。

## 验证与发布

合成测试覆盖用户隔离、退出晚写、重新登录刷新、部分失败、数据源拒绝、缓存损坏/过期和原生密文。运行 Python web、前端、native unit、APK 构建；设备在场才做仪器/真机测试。仅部署新服务器 150.158.32.37，保留备份、环境和已有诊断会话。不自提交 Git，不操作旧服务器。
