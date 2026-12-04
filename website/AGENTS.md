# Prototype Instructions

Run the local server yourself and open the preview in the browser available to this environment. Do not give the user server-start instructions when you can run it.

Before making substantial visual changes, use the Product Design plugin's `get-context` skill when the visual source is unclear or no longer matches the current goal. When the user gives durable prototype-specific design feedback, preferences, or decisions, record them in `AGENTS.md`.

When implementing from a selected generated mock, treat that image as the source of truth for layout, component anatomy, density, spacing, color, typography, visible content, and hierarchy.

Build app UI in `src/`. Keep `.openai/hosting.json`, `worker/index.js`, `scripts/prepare-sites-build.mjs`, and `tests/sites-worker.test.mjs` intact so the same local prototype can be handed to Sites. Before a Sites handoff, run `npm run build` and `npm run test:sites`; the build must leave `dist/client/index.html`, `dist/server/index.js`, and `dist/.openai/hosting.json`.

## 已确认的官网方向（2026-11-18）

- 以 `../../调研/小蛙官网视觉迭代_20261118/combined-visual-v1.png` 为视觉基准：群像巨字首屏与模糊玻璃功能介绍区，背景连续，不重新换成大块奶黄色卡片。
- 手机将标题排为两行，在完整群像上方；不能把横幅竖裁而丢失角色。
- 2026-11-18 用户补充手机首屏偏好：下载胶囊栏必须紧凑并排在完整群像下方，以正常文档流布局，不得覆盖角色；隐藏重复功能标签，下载触控区至少 44px，向下探索使用小链接，整栏约 56px 高。此调整仅用于手机布局，桌面巨字与群像视觉基准保持。
- 2026-11-18 用户最新要求不使用其个人数据，撤回旧个人截图的展示授权，覆盖此前“各种信息都可以展示”的许可。官网仅使用 `demo-v2` 目录中独立制作的 22 张 App 界面演示图，明确标注“App界面演示 · 数据为虚拟示例”；不得将虚拟数据宣称为实测或真实查询结果。旧 `phone` 目录素材不得用于官网预览、发布包或公开下载。1.3.15 下载、运营署名和公开联系邮箱的既有授权保持不变。
- 官网保留按功能分类的界面演示图集与知识库主题清单；知识库覆盖与数量须核实当前实际资料，区分资料问答和个人数据查询。
- 界面演示图不展示最顶端系统通知/状态栏，保留完整 App 内容。22 条图片及分类结构保持；同类横向滑动、不同类纵向排列，使用紧凑缩略图并保留点击放大。
- 用户已批准将1.3.15作为官网公开下载，域名为中科奶蛙.com；保留签名和哈希核验，不扩大为其他版本或其他素材。
- 用户提供公开联系邮箱 `211277318@qq.com`，后续可能补充；用户随后明确确认运营署名为“小蛙助手项目组”，该邮箱同时用于隐私和删除请求。
- 2026-11-18上线后修复中文Host兼容：域名nginx配置保留Punycode及精确中文根域/www名称，避免原始UTF-8 Host落到旧410默认站点。后续部署须保留该兼容项并运行`scripts/verify-domain-aliases.py`核对，证据见`docs/deployment-2026-11-18/idn-fix.md`。
- 手机-105后续已定位为网址同音字差异：用户实际地址`www.xn--fiqy8ydmaq46h.com`解码是“中科奶娃.com”（女字旁），正确为“中科奶蛙.com”（虫字旁）/`www.xn--fiqy8y78zk5k.com`，正确链接已由用户确认可打开。此前浏览器中文兼容性推测已撤回；不添加或绑定拼错域名，不据此修改正常DNS。

## 2026-12-04 首页设计更新

- 保留晴空群像 Hero、手机群像下方的下载胶囊和连续景深背景。首屏之后依次展示深海青蓝场景对比、亮白 Bento、九类知识库、图集、奶蛙试玩、下载和常见问题。
- 图集按分类筛选，默认精选六张，可展开当前分类并浏览大图。使用获准的 25 张虚构演示图，截图标出演示属性。奶蛙试玩复用现有静态立绘，照顾键盘与减少动态效果偏好。
