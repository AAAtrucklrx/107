# 回答交付与数据卡合成验收

所有账号、课程、成绩声明和 API 响应均为合成夹具。脚本启动独立的无持久化 Chromium context，拦截全部 API，并阻止外域请求；不连接学校、不读取现有浏览器或登录态。

在仓库根目录启动前端，再运行脚本：

```sh
npm --prefix frontend run dev -- --host 127.0.0.1 --port 5207 --strictPort
node frontend/verification/answer-chain-2026-10-29/verify.cjs
```

可通过 `XIAOWA_VISUAL_URL` 指定本地预览地址，通过 `XIAOWA_CHROMIUM_PATH` 指定 Chromium 可执行文件。不要将预览地址设为真实服务：此脚本只用于本地合成验收。

验收宽度为 375 / 768 px，高度 812 px。检查结论先行、完整第二段保留、未核实 claim 不替换正文、默认预览 3 行、展开 8 行、收起、历史恢复课程卡与部分回答标记、页面无横向溢出、无浏览器脚本错误。

`report.json` 为断言结果；`*-preview.png`、`*-expanded.png`、`*-history.png` 是对应截图。页面中的桌宠保持应用默认行为。
