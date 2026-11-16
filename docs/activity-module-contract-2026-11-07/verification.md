# 活动 module 配套修复验证

2026-11-07。最终后端完整回归：**1926 passed，0 failed，124.94 秒**。结果索引见 [verification.json](verification.json)，完整输出见 [backend-full-final.log](backend-full-final.log)。

## 命令与隔离边界

从 `107_repo` 执行：

```sh
env -u ALL_PROXY -u all_proxy -u HTTP_PROXY -u http_proxy \
  -u HTTPS_PROXY -u https_proxy -u NO_PROXY -u no_proxy \
  PYTHON_DOTENV_DISABLED=1 \
  LLM_API_KEY=synthetic-test-key LLM_BASE_URL=http://127.0.0.1:9/v1 \
  XIAOWO_EMBEDDING_API_KEY=synthetic-test-key \
  XIAOWO_EMBEDDING_API_BASE=http://127.0.0.1:9/v1 \
  .venv-local/bin/python -m pytest tests/web -q
```

未读取真实 `.env`，模型与向量使用合成占位凭据及回环假地址。测试中的 SDK 构造/关键词降级不代表线上模型状态。学校请求由既有合成 fixture 替代；没有使用真实账号活动数据。

## 保留失败记录

1. [第一轮](backend-full-initial.log)：1923 passed、3 failed。`test_activity_recommender_wiring` 使用没有 `module` 属性的旧兼容对象，本轮直接读取 `a.module` 触发异常。已改为 `getattr(a, "module", None)`，不推断分类。
2. 另两项失败是 `test_disabled_node_preserves_explicit_legacy_config`、`test_create_llm_disables_thinking`。继承的 `ALL_PROXY` 使用 httpx 不支持的 `socks://` scheme；[第二轮](backend-full-proxy-clean.log) 清除此代理后，残留 `NO_PROXY` 的 IPv6 写法仍使 httpx 构造报 `Invalid port: ':1]'`。第二轮为 1924 passed、2 failed，没有新的活动错误。
3. 同时清除大小写代理及 `NO_PROXY` 后，这两项先独立重跑通过，再跑完整 `tests/web`，最终 **1926 passed**。没有为通过测试改动联网、代理或模型实现。

## 相关契约

- 活动专用测试先复现 DTO/缓存字段丢失。新回归覆盖真实 `browse_activities` → `CampusService.activities` 与跨请求缓存，五育 `d/z/t/m/l`、未知值、空字符串、`null` 和缺失值均保留对应语义。
- 修复旧对象兼容后，[活动缓存与旧推荐接线回归](backend-associated.log) 共 **15 passed**。断言完整列表数量/身份/采集时间不变，跨请求只读取学校一次，不拉活动详情。
- 前端 `activityCache.test.ts`、`personalCache.test.ts`、`personalCache.concurrent.test.ts` 共 **56 passed**：包含 sanitize、序列化、恢复、旧缓存兼容、账号隔离、30天过期、重复 ID 与不完整快照拒绝。前端完整回归由主任务记录。
- 最小补丁在隔离目录完成应用检查、实际应用、语法编译、反向检查及回滚哈希核验。
- [部署器五场景合成验证](deployment-script-validation.json) 通过：正常部署、健康失败回滚、在途聊天拒绝、源码基线变化拒绝、补丁变化拒绝。测试中的服务命令与健康检查均被模拟，没有操作本机真实服务。

## 线上状态与未验证项

主任务已部署两个字段投影，核对 before/after 哈希、公网域名 live=200，见 [部署记录](../real-mobile-compact-2026-11-07/deployment.json)。仅备份两份非敏感源码到 0600 tar.gz，未改变既有敏感数据的加密备份策略。

本次没有用真实学校账号刷新分类列表；五育实际数量及旧缓存升级后的用户界面仍须在新版 APK 中刷新验证。未知或学校未提供的分类必须继续显示“未分类”。
