# Ledger — 2026-11-10-backend-debug
Ruling: Work within existing dirty workspace and deploy only explicitly scoped files, preserving earlier changes; no commits.
Ruling: User's latest instruction forbids product frontend changes. Use separate diagnostic window (login/question/trace), not a product UI rebuild; API/backend is identical.
Task 1 complete: 7 red regressions -> 23 related green. Verified candidate gate and readable references.
Task 2 complete: diagnostics privacy unit tests + owned final SSE integration. Full backend 1936 green. Actual journal initially missed output because __name__ logger was outside xiaowo namespace; fixed dedicated logger, 10 focused green, real journal verified.
Task 3 complete: isolated desktop entry and launcher; 7 Node tests, public live smoke and token revocation. Independent reviewer race fixed with epoch and run credential capture. School login remains user-run acceptance.
Task 4 complete: independent review, encrypted scoped deployment twice (logger wiring correction), live/ready/hash checks, safe log retrieval, no APK/frontend/environment changes.

## 用户切换手机验证

按用户要求撤下独立桌面调试入口，并归档其代码、启动器和隔离配置；保留 tools/backend-debug/logs.sh。后端部署及诊断记录保留，不修改前端、不构建 APK。归档路径：/home/aaatrucklrx/.local/share/xiaowa-retired/20261110-212955。


## 2026-11-10 问候误联网修复已上线

早上好快速路径、跨层纯对话完成标记、未命中闲聊来源移除、联网回退耗时与原因记录已部署；道谢规则收紧以保留嵌入的真实任务。全量1963项通过。生产匿名API早上好后台18.05ms、往返133.09ms，确认无联网。详见 `docs/backend-debug-2026-11-10/conversation-fix/README.md` 与 `decision-rules.md`。未更新APK。
