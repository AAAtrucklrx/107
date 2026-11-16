# 活动五育字段：最小后端配套补丁

2026-11-07。**主任务已将这个最小补丁部署到新服务器。** 部署前核对两个源码基线和在途聊天数量为 0，部署后核对源码哈希，公网域名 live 返回 200。未更改配置、数据库或 nginx；未操作旧服务器。见 [部署记录](../real-mobile-compact-2026-11-07/deployment.json)。

正式 APK 的五育分类需要学校原始 `module`。学校客户端 `YoungActivity` 和服务端账号缓存已经保留该字段；活动工具输出与 API DTO 两次投影遗漏，导致前端拿不到分类。本补丁只补这两个输出字段，不改变取数、推荐、筛选或缓存策略。

## 可审查文件

- [activity-module.patch](activity-module.patch)：两个文件增加三行，其中一行是注释；不包含整份本地 dirty 文件。
- [manifest.json](manifest.json)：补丁及两个文件的变更前后 SHA-256。
- [verify.py](verify.py)：只读检查补丁、源码哈希与 Python 语法；不导入应用、不读取 `.env`、不连接任何服务。
- [deploy.py](deploy.py)：限定新主机、两个文件和固定哈希的部署器；只读查询在途聊天，备份源码，更新失败恢复源码与服务。

精确旧、新上下文全部在补丁中：

| 文件 | 原上下文 | 新增字段 |
|---|---|---|
| `tools/activity_tools.py` | 活动输出中的 `organizer`、`category` 与 `start` 之间 | `"module": getattr(a, "module", None)` |
| `xiaowo_web/campus/service.py` | API DTO 中的 `name`、`category` 与 `description` 之间 | `"module": a.get("module")` |

本地逆推出的变更前文件与 [2026-11-05 成功部署清单](../campus-reliability-2026-11-05/deployment-manifest.json) `files` 中的两个哈希完全一致。后续 [API-only 发布](../apk-domain-release-2026-11-05/README.md) 没有替换这两个文件。主任务本次重新核对线上 before 哈希，与这些历史记录一致；应用补丁后，两文件 after 哈希也与清单一致。

## 兼容性

- 保留学校返回的 `d/z/t/m/l`，也保留未知字符串、空字符串或 `null`；缺失值在 API 中为 `null`。不根据标题、主办方或“单次/系列项目”猜五育。
- 新增可选字段，不增加 API 请求、学校访问、定时任务、依赖、数据库表或迁移。`schema_version=1`、账号隔离、完整列表标记与更新时间不变。
- 配套 APK 的 `CampusActivity.module?: string | null` 与本机缓存白名单已经补齐。旧 APK 忽略新增字段；新 APK 读取旧缓存/旧服务端响应仍正常，分类显示“未分类”。
- **不会清掉旧缓存或强制重新登录。** 后端部署后，用户正常刷新完整活动列表即可保存新字段；切换五育分类使用本机完整列表，不按分类额外请求服务器。学校源自身未给分类的活动继续保留在“未分类”。
- 服务端已有活动缓存包含 `YoungActivity.module`，无需为本补丁清缓存；正常 TTL 与手动刷新语义保持原样。
- 后端回滚后，已保存分类的手机缓存可继续读取；后续刷新若源响应缺字段，则回到“未分类”，不得伪造分类。

## 部署流程与后续复核

已确认代码目录为 `/opt/xiaowo`，服务名为 `xiaowo-web`，应用数据库为 `/opt/xiaowo/database/xiaowo.db`。仅面向新主机；不操作旧服务器。根域与静态网页继续保持 API-only，不重新上传 `frontend/dist`，不改 nginx、证书、配置、密钥或数据文件。以下是本次流程；已部署服务器应使用 `verify.py ... after`，不要重复应用。

1. 仅上传本目录的补丁、清单、校验器和部署器到独立暂存目录。先检查在途聊天，选择短暂重启窗口；记录部署前 live/ready 的实际状态。本次在途聊天为 0，上传的四个临时文件部署后已清理。
2. 运行只读校验。下例暂存路径为占位，执行前替换为实际目录：

   ```sh
   python3 /tmp/xiaowa-activity-module/verify.py /opt/xiaowo before
   git -C /opt/xiaowo apply --check /tmp/xiaowa-activity-module/activity-module.patch
   ```

   任一基线不符即停止，重新审查差异。不得使用强制覆盖、模糊补丁或整个本地源文件替换。`verify.py` 同时拒绝补丁内容被修改；不需要服务器有 `.git`。

3. 本补丁仅涉及两份已核对的非敏感 Python 源码，使用 root 写入的 0600 tar 备份，目录权限 0700，不包含配置、个人数据库或学校会话。部署器会读回备份并校验两个 before 哈希。**不要直接复跑 11-05 的旧部署脚本**，它们有额外前端/配置操作。
4. 部署器在隔离临时目录应用补丁并编译，核对 after 哈希，再次检查基线和在途聊天；停止服务后原子替换两个源码，重启 `xiaowo-web` 并轮询 live。任一步失败恢复两个源码与服务。实际执行入口为 `sudo python3 /tmp/xiaowa-activity-module/deploy.py /tmp/xiaowa-activity-module --database /opt/xiaowo/database/xiaowo.db`，暂存路径须按实际替换。
5. 主任务已确认 after 哈希、公网域名 live=200。实际账号验收仍需从新版 APK 手动刷新活动：只记录请求结果、总数、已分类/未分类数量，不导出活动内容或凭据。五育数量加未分类数量应等于完整列表数量，切分类不应产生新网络请求。公开匿名检查不能冒充登录后接口验收。

本次源码备份：`/var/backups/xiaowa-source/activity-module-20261106T161106645588Z.tar.gz`。日期部分为 UTC，发布记录日期为北京时间。

## 回滚

停服务后，先验证 `after` 哈希，再用 `git apply --reverse --check` 检查并反向应用同一个补丁，运行 `verify.py /opt/xiaowo before` 后恢复服务并检查健康。如任一文件已发生后续变更，不直接逆补丁或覆盖，先重新比对，必要时从本次仅含两个源码的备份恢复。

## 本地验证与边界

- 新增测试先复现字段丢失，再验证真实活动浏览函数、跨请求缓存、DTO、客户端 sanitize/序列化/恢复。
- 后端活动相关回归 41 项通过；前端缓存相关回归 56 项通过。覆盖五育值、未知/缺失值、旧缓存、账号隔离、重复 ID 与不完整快照拒绝。
- 补丁在隔离临时目录通过 `git apply --check`、实际应用、Python 内存编译、反向检查与回滚；回滚后哈希等于记录基线。
- 部署器通过合成源码/SQLite 与模拟服务的五种场景：正常更新、健康失败回滚、有在途聊天拒绝、基线变化拒绝、补丁变化拒绝，见 [脚本验证](deployment-script-validation.json)。
- 完整 `tests/web` 结果另见本目录的 `verification.md`。源码已上线；真实学校账号的分类数据验收尚未执行。
