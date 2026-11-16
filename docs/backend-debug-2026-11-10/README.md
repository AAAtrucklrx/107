# 2026-11-10 后端排查第一批交付

## 已完成

- 去除模型失败时未命中的知识候选泄漏；确认命中时保留可读片段和来源，不输出 score/is_official 等模型专用摘要字段。
- answer.completed 增加只含事实元数据的 diagnostics；同请求编号写入 `xiaowo.chat.diagnostics` 日志。原有 SSE 及手机展示契约保留，不改产品 frontend、不更新 APK。
- 独立桌面调试入口完成过验证；现按用户要求撤下，入口、专用代码和隔离配置已移至本机私有归档。旧桌面壳未改。

## 验证

- 红测试：新增 7 个候选降级回归全部失败，修复后相关 23 项通过。
- 后端全量 tests/web：1936 passed。日志输出配置补修后 manager/diagnostics 相关 10 项再次通过。
- 桌面纯函数及身份切换生命周期：7 passed。独立审查发现迟到创建与退出竞态，已修复并复审。
- 真实匿名 greeting 与 public_course_discovery SSE 完成，诊断字段到达；课程推荐 recommend_courses、5 行卡、148 字正文、无 score/is_official 泄漏。测试令牌退出后401。证据 live-smoke-final.log。
- 服务端 journal 记录与请求 ID 一致，见 server-diagnostics.log；ready/live正常，approved_index=false 是既有状态，未在本次改动范围。
- 用户后续在手机端登录提问，本轮未代为登录或读取真实个人成绩。不能把匿名验收当作个人登录验收。

## 部署与回滚

仅4个后端文件：agents/qa/nodes.py，xiaowo_web/chat/runner.py，manager.py，新增 diagnostics.py。未改环境、密钥、数据库、nginx、手机或产品前端。

上传与服务器基线哈希核对、确认无运行中问答、加密备份验证解密、原子替换、启动健康及部署后哈希验证。首次备份 `/var/backups/xiaowa-encrypted/releases/backend-debug-20261110T131757Z.tar.gcm`；修正 logger 名称后的备份 `backend-debug-20261110T131921Z.tar.gcm`。AAD 为 `xiaowa-backend-debug-v1`，备份内有 release-manifest.json，恢复本轮之前状态应使用首次备份，删除原先不存在的 diagnostics.py。未 Git 提交。

## 下一轮排查

用户在手机端提问，遇到问题时提供问题原文、截图或大致提问时间；据此匹配后台请求日志。日志查询脚本保留在 `tools/backend-debug/logs.sh`。按识别/改写、工具选择、候选相关性、生成降级、联网兜底的顺序逐个复现。当前发现的泄漏只是已证实的一条路径，不代表所有“无用内容”都已解决。

观察：公开推荐当前 tool_outcomes 标为 legacy/account，这是现有工具契约标注，后续需结合真实案例检查它是否影响联网与缓存判断；本次未擅自改变路由语义。


## 2026-11-10 问候误联网修复已上线

早上好快速路径、跨层纯对话完成标记、未命中闲聊来源移除、联网回退耗时与原因记录已部署；道谢规则收紧以保留嵌入的真实任务。全量1963项通过。生产匿名API早上好后台18.05ms、往返133.09ms，确认无联网。详见 `docs/backend-debug-2026-11-10/conversation-fix/README.md` 与 `decision-rules.md`。未更新APK。
