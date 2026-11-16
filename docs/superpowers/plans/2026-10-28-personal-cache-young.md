# 个人缓存与 Young 实施记录

依据：[设计](../specs/2026-10-28-personal-cache-young.md)。用户已要求实施；继续已有工作区，保留所有先前未提交改动，不自提交。并行任务按文件归属隔离。

1. 后端：扩展当前用户 Young 只读会话、白名单 DTO、`/academic/young` 和安全/分页/故障测试。负责人 python_sidecar。
2. 原生：独立加密 PersonalDataVault/Plugin、token 生命周期绑定、TypeScript bridge 契约及 unit/instrumentation tests。负责人 node_fetch。
3. 前端：账号缓存状态机、session 生命周期、学业/Young/今日卡消费、时间及刷新展示，竞态与部分失败测试。负责人 deepseek_search。
4. 集成：审查边界，更新隐私和接口文档，完整构建验证；部署新服务器并验证 API，生成 HTTPS 直连 APK。负责人 root。

## 决策

- 不加入新的状态管理框架；浏览器仅内存、Android 加密持久化，避免将身份数据写入明文 localStorage。
- 不以缓存替代后端身份验证。离线冷启动保持原有认证行为。
- 公共可报名活动与本人待参与活动分开；危险管理接口不在任何允许路径中。
- 分工并行依据开发者要求，沿用原有脏工作区，禁止覆盖先前代码或提交。

## 进度

- [x] 三方只读审查并确定接口。
- [x] 后端实现及测试。
- [x] 原生实现、JVM 测试和 instrumentation 编译。
- [x] 前端实现及测试。
- [x] 集成审查、完整验证、部署、APK 与真实 API 实测记录。
- [ ] 新缓存真机补验：当前 ADB 无设备；新增 APK 尚未安装，设备测试尚未运行。

结果与限制见 [验收记录](../../personal-cache-young-release-2026-10-28.md)。额外修复学业接口依赖首次问答的冷启动500；1181项后端、173项前端、18项 JVM 测试及4组浏览器检查通过。
