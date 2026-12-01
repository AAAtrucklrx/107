# 小蛙助手介绍网站

基于2026-11-18确认的巨字群像首屏与模糊玻璃功能区。React/Vite独立官网，沿用现有App与API服务。

官网于 **2026-11-18 12:24:56 CST** 首次发布，独立虚构数据图集与手机首屏调整已于 **13:16:33 CST** 更新至 [中科奶蛙.com](https://xn--fiqy8y78zk5k.com/)，[Android 1.3.15 APK](https://xn--fiqy8y78zk5k.com/downloads/xiaowa-1.3.15-release.apk) 已公开下载。运营署名为**小蛙助手项目组**，支持、隐私与数据删除请求邮箱为 [211277318@qq.com](mailto:211277318@qq.com)。

官网内容包括响应式首屏、四项功能切换、22个App视图的分类图集与放大、7类95篇校园知识库及示例问题复制、奶蛙说明、使用指南、更新说明、[隐私说明](https://xn--fiqy8y78zk5k.com/privacy.html)、FAQ及联系邮箱。**用户已于2026-11-18撤回个人数据截图的公开展示授权，要求改用非个人数据；本轮已完成独立虚构数据图集并上线。旧`/assets/phone/`素材不再获准公开或用于新发布，线上整体返回410。**

首次发布编号为 `website-20261118T042900Z`，共92个文件、55,462,666字节。该次通过nginx reload启用官网，API进程未重启；当时的 `release:check`、build、17项下载测试和4项Sites测试均通过。随后，虚构演示图发布 `website-20261118T051602Z` 包含92个文件、54,554,290字节，新图与旧路径撤回的96项URL核验、8项域名兼容核验和live/ready健康检查均通过。历史凭据与素材回滚限制见[虚构演示图更新记录](docs/deployment-2026-11-18/demo-update.md)及[首次部署记录](docs/deployment-2026-11-18/README.md)。

随后修复原始中文Host误入旧410站点的问题；根域和`www.中科奶蛙.com`的中文、Punycode两种请求均已通过公网验证，见[兼容修复记录](docs/deployment-2026-11-18/idn-fix.md)。

**当前发布 `website-20261129T133724Z` 于2026-11-29 21:39:56（北京时间）上线。** 首页与独立隐私页的页脚展示 `湘ICP备2026051478号-1` 和 `App备案：湘ICP备2026051478号-2A`，两个编号均链接至工信部备案系统。此次使用 `deploy-website-remote.py --static-only` 切换静态入口。备份在 `/var/backups/xiaowa-website/website-20261129T133724Z`，执行该目录的 `rollback.py` 可恢复上一版静态链接。

## 开发与检查

```bash
npm run dev -- --host 127.0.0.1 --port 4173 --strictPort
npm run build
npm test
npm run test:sites
npm run release:check
```

本地预览仅监听回环地址。开发服务器保留仅供回环访问的APK校验路由，从主仓库`mobile/artifacts/`读取文件，大小和SHA-256匹配才提供下载。页面现使用正式HTTPS下载地址；生产APK由独立的`downloads/`目录提供，加入发布归档，不复制进开发用`public/`或`dist/client/`。执行 `npm run build` 后运行 `npm run release:check`，校验发布资料和首页、隐私页构建产物里的备案链接。

## 内容与素材

- `src/App.jsx`：页面及交互；`src/styles.css`：响应式视觉。
- `content/`：公开版本信息、支持邮箱、指南、更新说明与隐私资料；`screenshots.json` 与 `knowledge.json` 保存本轮图集及知识库清单。
- `src/ScreenshotGallery.jsx`、`src/KnowledgeSection.jsx`：App界面图集和知识库主题展示。
- [知识库核查记录](docs/knowledge-audit-2026-11-18.md)：当前本地95篇资料的分类、来源和适用边界。
- `src/download.js`、`scripts/local-download-plugin.mjs`：下载状态与本地文件校验。
- [素材来源与恢复](docs/assets.md)：二进制素材依照主仓库规则外置；裸clone需恢复素材。
- [验收记录](design-qa.md)：截图对照、浏览器操作与限制。
- [发布资料](docs/release-readiness.md)：当前发布状态、验证边界与初始准备阶段的历史记录。

1.3.15的构建日期为2026-11-17，公开发布日期为2026-11-18。已完成构建、签名与文件校验，并确认一台设备安装该版本；覆盖升级、真实学校会话失效重登、验证码、网络切换和多机型测试尚未完成。官网与APK公开不表示这些验证已经通过。

最新素材范围是：使用真实App界面呈现独立编写的虚构身份、课程、成绩、培养进度、五育、兴趣、活动和问答；不读取手机、真实账号或学校/模型API。欢迎称呼、最近聊天、来源面板、奶蛙背后的历史与自选壁纸也纳入替换。新图使用`/assets/demo-v2/`路径，并保留“演示数据”标识；不能称为真实个人记录或Android真机验收。

22个视图仍按五类纵向排列，同类横向滑动，保留箭头、键盘与点击放大。新图由CUA操作隔离App界面采集为391×844 JPEG，再仅编码为同尺寸WebP，22张合计874,474字节；原图与capture-manifest位于`../../调研/小蛙官网虚构演示_20261118/`。旧`/assets/phone/`路径已整体返回410，原22个URL在根域与www共44次核验通过；撤回派生图转存`../../调研/小蛙官网个人素材撤回_20261118/`，旧截图、原始JPEG/PNG及内部核验素材均未进入新公开包。历史证据和私人原图不改写或重新发布。手机下载栏现以正常文档流排在群像下方12px，栏高56px；320/390/431/699/1440 CSS像素宽度验收无横向溢出。采集、逐图审查和本次发布核验已完成，结果见[更新记录](docs/deployment-2026-11-18/demo-update.md)。
