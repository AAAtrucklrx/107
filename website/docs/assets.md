# 官网素材来源与恢复

核对日期：2026-11-18。遵守仓库 `AGENTS.md` 的运行素材外置要求：图片不入 Git，源码仓库只保留准备脚本、清单与说明。裸 clone 不包含完整官网图片；发布或交接时必须带上外置素材，或执行以下恢复步骤。

## 当前素材策略：独立虚构数据替换

2026-11-18，用户撤回个人数据截图的公开展示授权，并要求官网改用非个人数据。此前允许公开22张个人截图的决定不再适用于当前或后续发布。保留22个视图、五类纵向排列、同类横向滑动及放大交互；重建图像，不沿用旧个人截图像素。

- 使用本地隔离的真实App界面和独立虚构fixture；不读取手机、既有登录态、私人截图记录、真实账号或学校/模型API。
- 个人身份、课表、成绩、培养进度、学时、兴趣、活动状态、聊天及历史标题全部重建；奶蛙和弹窗背后的页面同样检查。公共服务目录可使用公开源码清单，也可使用明确标注的虚构入口；不访问对应服务账号。
- 新展示文件使用`public/assets/demo-v2/<id>.webp`；`content/screenshots.json`保留22个视图的排序，说明与alt明确“App界面演示，数据为虚拟示例”。图内保留演示标识，不把本地界面截屏称为Android真机验收。
- 旧`/assets/phone/`路径整体撤回，发布核验要求目录、原22张图及未知子路径均返回410。新包不得包含旧phone图、原始截图、内部manifest或来源文档。
- 新图manifest须记录`kind=app-ui-demo`、`data=fictional`、`source=isolated App fixture preview`及独立新原图路径、实际尺寸、字节数和SHA-256。采集与核验完成前不填写推测值，不沿用旧截图哈希。
- 图片和字体继续外置；新交付包按本轮manifest包含22张新WebP、所需背景/角色/字体和许可。旧图只留在非公开历史资料中，不能因恢复旧归档再次进入公开目录。

本轮22张独立虚构演示图已采集、逐图审查并于2026-11-18 13:16:33 CST随`website-20261118T051602Z`上线。CUA在隔离的真实App界面中操作并保存391×844 JPEG，随后仅编码为同尺寸WebP（quality 92、method 6），不缩放、修图、重绘或复用个人截图；22张WebP合计874,474字节。原始JPEG及`capture-manifest.json`位于从`website/`起算的`../../调研/小蛙官网虚构演示_20261118/`；本轮撤回的public/dist派生图及撤回清单转存`../../调研/小蛙官网个人素材撤回_20261118/`，不再从官网目录公开。

根域和www的22张新图均与本次manifest哈希匹配；原22张旧图在两域共44个URL全部410，完整记录见[本次发布与验收](deployment-2026-11-18/demo-update.md)。下文保留既有素材及首次发布的来源记录，便于追溯，不构成对旧个人截图的继续公开授权。

## 当前演示图恢复与重建

已有交付素材时，优先按`capture-manifest.json`恢复22张`demo-v2` WebP并核对哈希。需要重新采集时，在主仓库根目录按以下流程执行：

1. 恢复App运行素材和已声明依赖后，运行`node website/scripts/demo-server.mjs`；仅监听`127.0.0.1:5198`，在CUA浏览器中打开`http://127.0.0.1:5198/__demo/`。该预览使用`website/demo-preview/`独立虚构fixture，不加载环境文件，不转发真实业务API；外部连接及服务入口被阻止。
2. 在新隔离来源中按目录的22个视图和操作说明，用CUA操作原App界面并保存截图。使用390×844左右的手机视口，本次保存像素为391×844；保持完整App内容及演示标记。逐图检查欢迎称呼、学业、兴趣、聊天历史、来源面板和奶蛙/弹窗背后的页面。每张存为外置目录中的`<id>.jpg`，ID以`content/screenshots.json`为准；不得从私人截图制作或用生成图替代界面。
3. 运行`.venv-local/bin/python website/scripts/prepare-demo-screenshots.py --source "../调研/小蛙官网虚构演示_20261118"`，仅进行JPEG→WebP编码。脚本更新`public/assets/manifest.json`及外置`capture-manifest.json`，记录当前fixture哈希、原图/衍生图哈希、尺寸及授权来源。输出仍需逐图审核、构建与发布核验，重新编码本身不等于部署。
4. 当前采集方式为CUA界面操作，不运行旧`prepare-assets.capture.mjs`的Playwright流程，也不运行旧个人截图准备/恢复流程。公开包只包含经确认的演示WebP；原JPEG、内部manifest、撤回资料均留在公开目录之外。

## 既有素材来源记录（不代表本轮公开许可）

| 页面文件（`public/assets/`） | 像素尺寸 | 来源和使用范围 |
| --- | --- | --- |
| `campus-1600.webp` | 1600 × 1200 | 用户提供的校园奶蛙群像，完整画幅缩放及 WebP 压缩 |
| `campus-960.webp` | 960 × 720 | 同一用户原图，中档响应式背景 |
| `campus-640.webp` | 640 × 480 | 同一用户原图，小屏响应式背景 |
| `app-services.webp` | 780 × 1679 | 2026-11-18 的真实 Android App 1.3.15 校园服务页截图，无可见个人信息 |
| `app-academic-demo.webp` | 780 × 1688 | 当前未修改的 App React 源码本地渲染；学业姓名、专业、年级、成绩和课程均为虚拟演示数据 |
| `app-schedule-demo.webp` | 780 × 1688 | 同一真实 App 的课表界面；课程、教师、地点、日期安排均为虚拟演示数据 |
| `app-chat-demo.webp` | 780 × 1688 | 同一真实 App 的校园问答界面；使用纯合成回答流，保留 App 原生“演示数据”模式标记 |
| `naiwa-idle.png` | 288 × 368 | 原字节复制现有 `frontend/public/naiwa/frog/idle.png`，用于 FAQ 陪伴图及 favicon 来源 |

## MiSans 与角色出处

`public/assets/fonts/` 从现有 `frontend/src/appearance/fonts/` 原字节复制 **56 个 WOFF2 分片**，同时复制 `misans.css`、`LICENSE.txt` 和 `README.md`。字体二进制合计 4,523,768 字节；浏览器依据原 CSS 中的 `unicode-range` 只加载页面文字所需分片，不应 preload 全套字体。无需也不会新下载字体。

网站可用 `<link rel="stylesheet" href="/assets/fonts/misans.css">` 加载，CSS 字体族使用 `"MiSans VF"`。未修改原字形、字重、分片或 CSS。保留“小米提供 MiSans 字体”的页脚署名与现有许可；本目录 `fonts/README.md` 记录官方来源和许可链接。字体文件由 `fonts/.gitignore` 排除，CSS、许可、说明和哈希清单可随源码保存。

奶蛙静态图的原作者与项目为 **yugh6（握石竹）/ Naiwa**（<https://github.com/yugh6/Naiwa>）；`public/assets/README.md` 记录完整来源路径与 SHA-256，原许可原样保留为 `public/assets/NAIWA-LICENCE.txt`。图片与源文件逐字节一致，保持原角色和透明通道；没有把代码 MIT 许可当作角色素材许可。

## 图像处理与截图边界

原始群像为 **1448 × 1086**。1600 档是常规 Lanczos 插值放大，不是 AI 超分辨率，也不增加原始细节；所有档位都保持原比例、原角色和完整内容，无裁切、调色或重绘。

服务页保留实机系统状态栏，只有等比缩小和 WebP 压缩。学业和课表截图是浏览器中的真实共用 App 界面，不能描述为 Android 实机验收：使用 390 × 844 CSS 像素、2 倍像素密度，使用 App 自有的“纯色”背景偏好和减少动画设置；没有覆盖截图 CSS、替换页面结构或修改 App 源码。

学业数据通过隔离浏览器中拦截 API 后返回纯合成响应生成；未使用已有浏览器登录态、学校接口、真实学生档案或手机中的个人成绩。两张图均保留 App 原生“演示数据”标签，官网展示时须保留该标签，并在说明中注明“界面展示，数据为虚拟示例”。截图证明界面的呈现，不证明示例成绩、课程或当前后台响应。

问答图使用当前真实输入框发送“校园服务入口在哪里？”，由本地合成 SSE 回答“打开底部「服务」，可以查看教务、课程目录、图书馆等入口；实际办理要求以相应服务页面为准。”没有调用模型或学校后台，不填造开放时间、官方来源、引用或来源数量；图内保留 App 原生的“演示数据”标记。此图展示问答界面的工作方式，不应标为某次真实AI回答或实际联网检索结果。

禁止将 `combined-visual-v1.png` 或其他 Image Gen 视觉稿中的 App 局部裁出来作正式截图。视觉稿只定义网站构图，里面生成的文字和数据不属于准确 App 资产。

## 既有素材恢复记录（旧截图流程不用于本轮发布）

以下命令及输入说明记录先前版本的复现方式。当前替换不得执行旧个人截图恢复或把旧phone图重新打包；新图以隔离虚构数据采集流程和本轮manifest为准。

1. 恢复主 App 所需的外置素材，按根目录 `AGENTS.md` 和 `scripts/restore_runtime_assets.py` 执行。截图脚本引用真实 `frontend/`，其运行图片、字体缺失时不能声称截图完整。准备脚本还要从这里读取 `src/appearance/fonts/`、`public/naiwa/frog/idle.png` 与奶蛙许可；默认使用同仓库 `frontend/`，可用 `--frontend-dir` 指定已恢复素材的其他现有前端目录。
2. 准备用户提供的两个外置输入，放在同一目录：`user-campus-background-original.png`、`phone-services-clean-candidate.png`。默认位置是仓库上级的 `调研/小蛙官网视觉迭代_20261118/`；可以使用 `--source-dir` 显式指定。
3. 安装现有 `frontend/package-lock.json` 对应依赖，以及 Python Pillow。用当前 App 源码生成合成数据截图，再转换全部素材：

```sh
node website/scripts/prepare-assets.capture.mjs
python3 website/scripts/prepare-assets.py --source-dir /path/to/external-inputs
```

若本机已存在 Chromium，但与当前 Playwright 默认版本不同，可以指定现有可执行文件；不需要操作或重装手机 App：

```sh
node website/scripts/prepare-assets.capture.mjs --browser-path=/absolute/path/to/chrome
```

截图脚本自行启动和关闭仅监听 `127.0.0.1:5197` 的 Vite 服务，使用全新的非持久化浏览器上下文，阻止所有非该本地来源请求，并替换全部 `/api/` 请求；未知 API、外部请求、页面错误和横向溢出会使脚本失败。浏览器退出后删除自己的临时 Vite 缓存。该脚本不读取密钥，不登录，不修改手机、数据库或 App 业务源码。

## 验证与交付边界

- `public/assets/manifest.json` 保存每张图片的实际尺寸、字节数和 SHA-256，以及56个字体分片、字体 CSS 和许可的校验信息，可以随源码保留。
- `public/assets/capture-report.json` 保存截图运行结果和使用的视口；不包含真实账户、Cookie 或 API 密钥。
- `app-*-demo.png` 为可重复生成的原始浏览器截屏，也是外置素材；正式页面优先引用 WebP。
- 完成后逐张看图，确认“演示数据”标签清晰、没有真实姓名学号与成绩、没有加载错误、没有被截断的关键控件。
- 用 `git check-ignore website/public/assets/*.webp website/public/assets/*.png website/public/assets/fonts/*.woff2` 确认图片和字体被忽略。不要强制加入 Git。
- 外置交付包至少包含上述七张 WebP、`naiwa-idle.png`、`fonts/` 的56个WOFF2分片，并携带字体和角色许可。构建及发布流程需要先恢复这些素材；禁止将带有个人信息的历史截图放入官网 `public/` 或公开包。
- 本次子任务只准备素材与复现脚本，不发布官网、APK 或服务器变更。

## 历史记录：2026-11-18 首次发布的22张真实手机截图（授权已撤回）

以下是首次采集及发布时的事实记录，保留原始来源和核验数字。用户随后撤回其中个人数据的公开展示；本节的授权和准备命令均不是当前执行依据，现行范围以上方“当前素材策略”为准。

用户已在本轮明确授权，将指定的 22 张真实手机截图及其中实际手机数据用于当前本地官网展示。这一授权覆盖此前针对本轮截图“仅使用虚拟数据”的限制；**后续用户已审阅当前图集并明确授权在中科奶蛙.com正式上线，授权记录在content/publication.json**。上文关于 `app-*-demo.webp` 的合成数据来源仍然成立，既有素材记录保持不变，不能将本轮真机图写成“演示数据”，也不能将旧合成图改写为真机截图。

外置原图位于项目上级的 `调研/小蛙官网真机截图_20261118/`，均为 1316 × 2832 的 PNG。入选内容由用户授权、主代理看图核实，并在准备时逐图复核标题和说明；没有新增手机操作、登录或接口请求。按用户后续明确要求，从展示副本中去掉原图最顶端 138 像素的手机通知/状态栏，保留其下方完整 App 界面、原始数据状态、缓存提示和真实 UI 文字，不以截图中的记录日期代表现时数据。原 PNG 始终保持不变。

`content/screenshots.json` 保存 `capturedAt: "2026-11-18"` 和 22 条有序条目，每条包含 `id`、`category`、`title`、`description`、`image`、`alt`。`image` 使用相对 `/assets/` 的 `phone/<id>.webp`；分类限于学业、校园服务、校园活动、校园问答、奶蛙与设置。`academic-overview` 对应整周课表，`activities-progress` 对应兴趣标签与活动入口。

按页面顺序，只纳入以下原图，文件扩展名均为 `.png`：

1. `chat-schedule-answer`、`academic-overview`、`services-home`、`activities-overview`
2. `academic-program`、`chat-sources`、`pet-companion`、`academic-grades`
3. `academic-day`、`academic-course-detail`、`academic-grade-stats`、`academic-courses`
4. `services-study-abroad`、`services-personal`、`services-tools`、`activities-progress`
5. `activities-categories`、`activities-list`、`pet-settings`、`pet-menu`、`chat-table`、`chat-current`

`00-current`、`01-*`、`02-*`、`03-*`、`04-*`、`activities-detail`、`profile-settings`、`activities-current`、`chat-evidence` 和其他未列原图不参与准备。脚本使用固定入选清单，不扫描目录自动收录。

运行素材准备脚本（从主仓库根目录执行）：

```sh
python3 website/scripts/prepare-phone-screenshots.py
python3 website/scripts/prepare-phone-screenshots.py --check
```

若从外置归档恢复原图，可传入 `--source-dir /path/to/小蛙官网真机截图_20261118`。依赖为 Python Pillow；先在内存副本上精确保留原像素矩形 `[0,138,1316,2832)`，去掉顶部 138 像素系统栏，得到 1316 × 2694 的 App 画幅，再等比例 Lanczos 缩小到 780 像素宽，高度按比例取整为 1597 像素，以 WebP quality 90、method 6 编码。没有其他裁剪、调色、重绘、替换文字或删除 App 中的个人数据。原 PNG 不被修改，生成文件位于 `website/public/assets/phone/`，继续遵守图片外置、不入 Git 的规则。

脚本可重复执行：仅写入这 22 张衍生图，并在 `public/assets/manifest.json` 中按文件名更新本轮条目，保留所有原有的其他图片、字体、许可与来源记录。新增条目记录原图/衍生图 SHA-256、字节数、尺寸、采集日期、编码设置，以及 `authorization.local_preview=true`，并从`content/publication.json`读取对应22张图的公开授权。`crop_source_pixels` 记录裁剪边界（右、下边界不包含在内），`retained_source_size` 记录裁剪后原像素尺寸。`--check` 不改文件，核对 22 条顺序、文件格式、裁剪边界、尺寸、源/目标哈希和已记录的发布授权状态。

当前生成结果：**22 张，统一 780 × 1597，总计 1,784,204 字节**，已替换本轮初始保留系统栏的 780 × 1679 展示副本。裁剪边界以 `services-home.png` 核实：原图第 137 行仍是系统栏灰色像素，第 138 行开始为 App 顶部背景，因此不切入 App 标题。22 张原 PNG 的 SHA-256 与裁剪前一致。实际执行准备脚本和 `--check` 均通过 22 条核验。

本地交付需包含这 22 张外置 WebP；重新生成还需保留获授权的 22 张原 PNG。本轮已取得明确公开授权；发布脚本仅打包已确认的22张展示副本，不包含原PNG、未选用截图、内部manifest和来源文档。
