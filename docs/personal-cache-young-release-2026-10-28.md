# 个人数据缓存与青春科大本人概览：验收记录

## 范围

本轮按用户要求增加应用内本人数据缓存和每次登录刷新，保留奶家口袋布局与现有认证。Android 加密持久保存最近成功的学业及 Young 数据；浏览器仅页面内存。冷启动仍验证真实会话，不凭缓存恢复登录权限。

Young 新接口只读取当前账号五育学时/成绩、兴趣标签及待参与活动，不使用服务器共享个人样本。待参与并非完整报名/参与历史。本轮没有新增活动报名、签到或修改学校数据的操作，也没有改问答意图和工具注册。

每个资源附成功时间，部分失败保留本人旧成功值并提示。缓存最多1MiB、资源7天；退出、认证失效或换号清理。Android 原生 lease、当前 bearer、账号来源 hash 和前端请求代次共同阻止旧响应写回。学校 Cookie 和 Young token 不进入客户端数据缓存。

## 后端真实验证

新服务器 `150.158.32.37` 已部署并验证，API 仍为 `https://150.158.32.37/api/v1`。本轮备份：

- Young 核心4文件：`/var/backups/xiaowa-young-personal-20261028T011607Z`。
- 每资源 owner 元数据与 Young 错误分类：`/var/backups/xiaowa-academic-owner-20261028T013713Z`。
- 学业接口冷启动：`/var/backups/xiaowa-academic-cold-start-20261028T014822Z`。
- 正常网页构建23文件：`/var/backups/xiaowa-personal-ui-20261028T014850Z`。

时间均为 UTC。每次后端更新先确认无活动问答、核对前后文件哈希并备份，再原子替换和重启；网页先放资源再替换入口，保留旧哈希资源供已打开的客户端读取。原环境与移动加密密钥未修改，旧服务器未操作，未自动 Git 提交。

之前保留的诊断会话虽然 App 记录未到期，学校校验已返回 `SCHOOL_SESSION_INVALID`。用户于本轮手动重新登录 APK 后，按十秒登录时间窗定位唯一会话，解密后核验既有授权学号，仅在内存创建一次正常 PKCE 临时 App 会话完成 HTTP 测试。

最终重启后、未先发起问答的 HTTPS 实测：

| 接口 | 结果 |
|---|---|
| `/academic/young` | HTTP200，约1.91秒；五育5模块、兴趣标签17项、待参与0项；三个分区均 `ok / complete=true` |
| `/academic/overview` | HTTP200；27条成绩，实时来源 |
| `/academic/program` | HTTP200；本人方案221门、5模块 |
| `/academic/courses` | HTTP200；12门当前课程、27条成绩，实时来源 |
| `/academic/schedule` | HTTP200；11门可排课、1门时间待确认，实时来源 |

所有接口 owner 均匹配当前授权账号，学业接口 `scope=account`。只记录状态与条数，未保存或导出个人内容。Young 响应白名单未包含 token、Cookie、电话等凭据/附加个人字段。临时测试会话退出200、旧token再用401；用户原新登录保留。

验收发现并修复既有冷启动缺陷：学业接口原先依赖首次问答初始化数据库，登录后直接刷新可能500。现在真实身份验证后由学业接口独立初始化业务库，多个预取请求等待完整建表；已有库复用，失败不发布半成品并允许重试。不加载向量、不填种子、不登录全局 CAS，也不改问答逻辑。

公网移动冒烟覆盖 HTTPS、准确 Origin、匿名 bootstrap、个人接口拒绝、SSE completed、退出及旧token401，通过。

## 自动测试与设备边界

- 后端全量 `tests/web`：**1181 passed**，1项已有 Chroma 弃用提示；包含8项冷启动/并发/失败恢复测试。
- 前端：**173 tests / 28 files passed**；TypeScript 与 Vite 生产构建通过。
- 浏览器：375/768宽度 × 浅/深色共4组检查通过，无横向溢出；覆盖 Young 展开、失败保留缓存、个人方案、导航复用、退出隐藏身份及不写私人数据到浏览器存储。全部使用合成数据，见 [结果](personal-cache-verification/report.json)。
- Android：18项 JVM 单测通过；instrumentation APK 编译、lint、mobile TypeScript 检查通过。新增5项设备测试覆盖密文、换号、迟到写、token清理、损坏和丢密钥。
- 当前 ADB 无设备，未执行新增设备测试，未安装新 APK。不得把编译成功称为 Keystore 真机持久化验收通过。

## 新 APK

产物：[`mobile/artifacts/xiaowa-personal-cache-debug.apk`](../mobile/artifacts/xiaowa-personal-cache-debug.apk)，17,116,166字节，约17.12MB。内置同一 HTTPS API，调试签名与旧服务器直连包一致，可覆盖安装；属于测试包，尚非正式发行签名。

SHA-256：`f9b76195a08ea2d8a9b2a6ef836e3991f240b5aada50cbd5fa6887672d65080d`。

检查了包内 API 元数据、前端桥、原生类和文件扩展名；没有打入 `.env`、私钥、学校凭据文件、Python 或数据库。网页部署不会更新 APK 内置前端，手机需安装本次新包才能使用新增客户端缓存。

设备补验步骤：覆盖安装后确认登录自动刷新 → 进入“校园”的本人青春科大卡片 → 临时断网并在已登录进程内查看缓存/失败提示 → 重开联网验证身份后复用并刷新 → 退出后本人内容不可见。检查新缓存文件仅为密文，并执行新增 instrumentation tests。离线冷启动仍需联网验证身份，不承诺缓存可直接赋予登录权限。

独立审查发现并修复 Young 模块合法 `key` 被原生敏感字段策略误拒；还补充服务端逐资源 owner，防止另一浏览器标签页更换 Cookie 后把 B 的资源缓存进 A 名下。最终前端/原生契约和冷启动补丁审查无新增阻断。所有具体实现和策略见 [设计](superpowers/specs/2026-10-28-personal-cache-young.md)、[隐私草案](../mobile/PRIVACY.md)。

本轮本人数据用于页面与客户端缓存。现有问答活动推荐的画像/共享快照逻辑未随之重构，不把新接口的实测结果扩大为所有推荐路径均已使用本人数据。
