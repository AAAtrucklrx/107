# 官网运行素材

图片和字体二进制按仓库约定外置；恢复方法、截图边界和校验清单见 `website/docs/assets.md` 与本目录 `manifest.json`。所有素材由 `website/scripts/prepare-assets.py` 从已存在的本地素材准备，不从网络下载。

## MiSans VF

本目录 `fonts/` 原样复制自 `frontend/src/appearance/fonts/`：56 个 WOFF2 分片及 `misans.css`、`LICENSE.txt`、`README.md`。未修改字体、字形、字重、Unicode 分段或源 CSS；CSS 的相对 URL 在网站同目录加载，浏览器按 `unicode-range` 请求使用到的分片。

字体名称为 `MiSans VF`，由 Xiaomi Inc. 提供。官网使用字体时保留页脚署名“字体：MiSans，由小米提供”，并保留 `fonts/LICENSE.txt`。官方来源、CSS 和许可链接在 `fonts/README.md` 中；此处使用既有嵌入资源，不单独提供字体下载服务。

## 奶蛙静态图

`naiwa-idle.png` 原字节复制自 `frontend/public/naiwa/frog/idle.png`，288 × 368，49,837 字节，SHA-256：

```text
2e73e47325e7596cff8b59a5b690a40a559e4fe5810c2cd545affe5772c116e8
```

原作者及项目：**yugh6（握石竹）/ Naiwa** — <https://github.com/yugh6/Naiwa>。本地素材档案的原版本记录为 `553afb87508d3b05cda3af935616ed00e94dd3e4`，现有来源和许可记录见 `frontend/public/naiwa/THIRD-PARTY-NOTICES.md`、`frontend/public/naiwa/asset-manifest.json`。原许可全文原样保留为 `NAIWA-LICENCE.txt`（PolyForm Noncommercial 1.0.0）。桌宠代码的 MIT 许可不涵盖角色素材。

本官网沿用现有角色图，用于 FAQ 陪伴小图及 favicon 来源；没有重绘、替换角色、裁切、改色或修改透明通道。保持作者、项目地址和许可随项目保留。

## 背景与 App 截图

校园背景来自用户提供的 `user-campus-background-original.png`，只做完整画幅等比缩放和格式压缩。`app-services.webp` 是无可见个人信息的实机服务页；`app-academic-demo.webp` 和 `app-schedule-demo.webp` 是真实 App 界面本地渲染，数据全部虚构，须保留画面中的“演示数据”标签。禁止使用 AI 视觉稿中的生成 App 局部作为正式截图。

`app-chat-demo.webp` 同样使用未修改的真实 App 界面，输入一个服务入口问题，以本地合成回答流演示交互，并保留原生“演示数据”模式标记。不包含真实模型调用、开放时间或伪造官方来源。
