# 2026-11-10 全应用来源、材质与连续性验收

用户确认：来源和核查合并默认折叠；清晰优先的统一毛玻璃；轻量过渡并保留页面状态。本轮不打 APK。

## 已实现

- 唯一“查询过程与来源”入口，默认折叠；真实引用编号可展开并聚焦资料。只呈现查询动作，不呈现模型内部推理。
- 本地检索片段、网页摘录、匹配原句最多800字符。先检查全文敏感内容再截断；不复制个人工具结果，不新增任意 source_id 查询接口。
- 来源 URL 仅 http/https 且拒绝 URL 凭据；缓存占位不计来源。旧记录无片段如实说明；网络来源从安全 URL 回退域名。
- “依据与限制”区分整答参考依据与具体 claim 核查，整答元数据不冒称逐条证实。
- 浅色暖黄、深色灰蓝暖白共用玻璃层级；课表/学业/活动/来源/点评/个人页/Portal 弹窗及登录空错态使用一致主题变量。修复浅色旧透明规则覆盖顶栏、暗色金底白字、来源文字过大等实际发现。
- 五个主导航页面首次访问后保留，隐藏页 inert，不接收交互。保留学业子页、周次/日周模式、筛选与滚动；隐藏时停止相关计时/请求并关闭弹窗。换号、重新登录、demo重置按会话边界销毁旧状态。
- 主导航与学业标签使用160ms原生画面交叉过渡，真实玻璃层保持静止；详情轻微缩放。支持系统减少动态效果，无 blur/减少透明度时使用更实背景。后续反馈修订见下节。

## 模糊与切换修订

用户反馈“模糊度可以低一点，切换动画还是不丝滑”后，统一 blur 从14px降为6px，饱和度115%降为108%；移除校园空态重复模糊和不透明奶蛙菜单的无效模糊，透明度与主题颜色不变。

原方案直接对内容祖先做 opacity 0→1，会改变 backdrop root；同时旧页立即隐藏，导致壁纸闪出、模糊在结束时跳变。现用默认根快照包含完整壁纸做160ms交叉淡化，不平移真实内容、不为透明子容器命名，也不添加常驻 will-change。浏览器不支持、页面在后台或系统要求减少动态效果时，直接稳定切换。

学业与校园代码在空闲时预载，仍在访问时才读个人数据。冷代码下载期间保留原页；导航取消、快照失败、登录/退出/换号会让过期回调失效，避免跳回旧页。首次直达URL保留原有加载提示，真实数据慢时仍如实显示加载状态。

学业当前标签重选能够撤销待提交的旧目标；Radix 的 mouseDown/focus 同目标事件合并成一次快照。已开始的动画与其他页面导航不受取消影响。匿名学业登录门禁不等待学业代码包。

生产预览还复现了 Vite 8 / Lightning CSS 的声明顺序缺陷：标准 `backdrop-filter` 在手写 WebKit 前缀之前时，压缩产物只剩前缀，现代 Chromium 实际 computed blur 为 none。22组声明重排为前缀在前、标准在后；产物保留18条标准玻璃规则及同值WebKit回退。新增 `verification/check-built-glass.mjs` 直接解析产物CSS，旧产物失败、新产物通过；已接入网页/移动debug/移动release构建，今后打包时自动阻断此回归。

生产预览：先 `cd frontend && npm run build`，再从仓库根运行 `PREVIEW_BUILD=1 node frontend/verification/ui-unification-2026-11-10/serve.mjs`。响应时注入的导航采样只存在于合成验收服务，不进入产品构建；给预览URL增加 `&motion=1` 后显示采样入口。

## 真实源码预览

启动：`node frontend/verification/ui-unification-2026-11-10/serve.mjs`。
地址：http://127.0.0.1:5229/__preview?width=390 。合成身份与数据，不访问用户教务资料。

已逐页人工检查主应用五个页面，以及学业四个子页、成绩选择器、课程详情、课程点评浮窗、来源收起/展开/定位、活动分类/列表/详情、校园工具返回、个人背景设置、学校连接页。深浅色检查覆盖主要页面与共用弹窗。320px长课程名浮窗正常换行；320/430px body.scrollWidth分别等于clientWidth，无页面横向溢出；390px为主验收尺寸。

实测保留：课程页→活动→课程仍是原子页；成绩春季筛选保留；课表滚动518.222px切活动再返回仍518.222px。时间轴尾部21:00/22:15分离，没有原先重叠。

截图目录：`frontend/verification/ui-unification-2026-11-10/`。
代表图：dark-sources.jpg、dark-review.jpg、dark-course-detail.jpg、dark-activity-detail.jpg、dark-program.jpg、light-program.jpg、light-schedule.jpg、light-320-course-detail.jpg、light-430-schedule.jpg。

管理后台与网络失败等非主流程进行了CSS/代码审查和自动回归，未声称逐个真实账号/真实网络状态完成视觉验收。此次未在安卓真机测帧率，也未更新手机安装包。

## 自动与线上验证

- `npm test`：49文件，522项通过。
- `.venv-local/bin/python -m pytest tests/web -q`：1974项通过。
- `npm run build`：TypeScript与Vite生产构建通过。
- `git diff --check`：通过（既有seed_data.py CRLF提示，无差异错误）。
- 来源/状态保持由不同实施代理交叉只读review；修复发现的干净进程导入循环、隐藏聊天抽屉返回重开、旧浅色透明规则和来源字号覆盖。
- 服务器仅同步来源所需4个Python文件，baseline比对通过，先加密备份再原子安装，健康检查成功。未改数据库，未发布前端，未提交Git。
- 真实公开问题：本地5条来源全部有local_chunk片段，SSE也含5条；联网3条来源全部有web_page片段，SSE也含3条。分别约8.74秒、9.75秒。问候约140.58毫秒，不走网络证据链。
- 临时匿名测试凭据只驻留内存，用毕撤销并验证401；报告仅计数、耗时与非敏感run_id，无正文或凭据。

后续切换修订：前端50文件、535项通过；TypeScript与生产构建通过。新增竞态、身份变更取消、预载重试、原生API失败回退、当前标签重选、键盘返回及重复事件合并回归。前端状态修订已交叉复查；本次未改后端、未部署、未打包APK。

最终生产预览的浅深主题 computed blur 均为 `blur(6px) saturate(1.08)`；真实内容面板没有 opacity/transform 动画。成绩春季筛选经活动/我的/问答再返回学业后仍保留。两组独立合成导航采样各6次（每次750ms观察窗口，期间不逐次读取无障碍树），均观察到原生快照且无50ms以上JavaScript长任务；浅色最大帧间隔24.1–42.4ms，深色24.3–66.6ms。该数据来自本机内嵌浏览器，不代表安卓真机或持续60fps；个别切换开始仍有帧间隔峰值。原始记录 `motion-light-metrics.txt` / `motion-dark-metrics.txt`，截图 `motion-light-schedule.jpg` / `motion-dark-schedule.jpg`，均在上述验收截图目录。

## 参考依据

- MDN backdrop-filter：https://developer.mozilla.org/en-US/docs/Web/CSS/Reference/Properties/backdrop-filter
- WAI-ARIA disclosure：https://www.w3.org/WAI/ARIA/apg/patterns/disclosure/
- Chrome同文档过渡/渐进增强：https://developer.chrome.com/docs/modern-web-guidance/guides/ui-behaviors/same-document-transitions
- W3C快照渲染与backdrop root：https://www.w3.org/TR/css-view-transitions-1/#view-transition-name-prop
- Vite8标准模糊属性丢失问题：https://github.com/vitejs/vite/issues/22649
- Lightning CSS前缀顺序问题：https://github.com/parcel-bundler/lightningcss/issues/1327

采用统一半透明表面、按钮式可访问折叠、合成属性轻动画。没有为简单切换额外引入动画库。
