# 小蛙助手手机界面：GitHub 参考研究

核查日期：2026-10-29。研究范围：课表与成绩、校园服务、活动发现。资料来自 GitHub 连接器的仓库搜索、README、LICENSE、实际界面源码，以及官方仓库页面与预览图。没有登录任何学校服务，没有读取账号凭据，没有运行这些项目。

本次是信息架构与交互研究，不是建议更换小蛙现有 React + Capacitor 技术栈。下文“借鉴”均指交互思想；HTML 样例应自行实现，以黄色奶蛙为品牌，只使用合成课程、成绩和活动。第三方图标、海报、校徽、角色与截图不进入样例包。

## 结论

优先做三个首屏任务不同的方向：**今日行程、学业主屏、校园发现**。共有的移动规则是：底部保留稳定的主导航；当前页面只展开一个主要任务；筛选和详情按需展开；状态与数据来源紧贴内容。不要把桌面工作区所有面板等比例挤进手机首屏。

| 项目 | 最值得看的部分 | 对小蛙的适配 | 核实的许可证 |
| --- | --- | --- | --- |
| [XDYou / Traintime PDA](https://github.com/BenderBlog/traintime_pda) | 今日/明日日程卡、周课表、状态反馈 | 今日首页、课表详情 | MPL-2.0；部分文件为 MIT / Apache-2.0，须看文件 SPDX |
| [微北洋](https://github.com/twtstudio/WePeiYang-Flutter) | 今日课程、常用工具、自习室/GPA/考试预览 | 校园首页、成绩层级 | GPL-3.0-or-later（README声明）；LICENSE 为 GPL v3 |
| [Ionic React Conference App](https://github.com/ionic-team/ionic-react-conference-app) | 按时间分组、搜索、分类筛选、收藏 | 活动发现与个人活动清单 | MIT |
| [Konsta UI](https://github.com/konstaui/konsta) | 固定底栏、分段切换、底部详情面板、安全区 | 手机交互基础、轻量原生感 | MIT |
| [福 uu / fzuhelper-app](https://github.com/west2-online/fzuhelper-app) | 工具箱、学期成绩列表 | 仅作为界面观察补充 | LICENSE 为 AGPL v3；README另有用途限制表述，见第5项 |

## 1. XDYou / Traintime PDA：把下一步行动放在完整课表之前

**来源与核查**

- [README](https://github.com/BenderBlog/traintime_pda/blob/main/README.md)：西电校园信息应用，支持课程、考试、成绩、空教室、图书馆等。
- [主页日程卡源码](https://github.com/BenderBlog/traintime_pda/blob/main/lib/page/homepage/info_widget/classtable_card.dart)：实际读取并区分 fetching/error/none/fetched、全部/部分来源加载、失败来源；显示今日或明日、日期、教学周、剩余安排、地点、开始和结束时间，点击进入课表。
- [课表内容源码](https://github.com/BenderBlog/traintime_pda/blob/main/lib/page/classtable/class_page/content_classtable_page.dart)：周选择与课表 PageView 联动；考虑底部系统导航和屏幕圆角安全距离。
- [官方界面海报](https://github.com/BenderBlog/traintime_pda/blob/main/XDYou-Poster.jpg)：已通过浏览器查看，包含周课表、成绩、图书馆、电量和论坛界面。海报是参考证据，不是样例素材。

**实际可借鉴**

1. 首页用“下一节课/今天还剩几项”加一条短日程，承担快速确认任务；完整七天课表进入二级页面。
2. 时间、地点和课程名同屏可读，点击整块卡片查看详情，避免小链接成为唯一入口。
3. 区分“没有课程”和“数据加载失败”。小蛙已有本地缓存，应在卡片旁标明“缓存 · 更新于…”或“刷新失败，仍显示上次内容”。
4. 完整课表保留教学周切换和当前周入口；底部留出导航与手势安全区。

**适配问题**：打开 App 后只想知道下一节课在哪里，不应先阅读问候、统计、说明和所有服务。课表时间缺失不能被解释为没有安排。

**授权**：[LICENSE](https://github.com/BenderBlog/traintime_pda/blob/main/LICENSE) 为 MPL-2.0。主页卡文件 SPDX 为 MPL-2.0，所读课表内容文件为 MPL-2.0 OR Apache-2.0；README说明部分文件另有授权，且 XDYou 图标和开屏图有专门限制。本轮仅重新设计布局，不复制代码或品牌图。

## 2. 微北洋：今日课程 + 常用服务 + 渐进式学业信息

**来源与核查**

- [README](https://github.com/twtstudio/WePeiYang-Flutter/blob/flutter3.44/README.md)：课表、自习室、校园公告、GPA、失物招领等校园模块。
- [主页内容源码](https://github.com/twtstudio/WePeiYang-Flutter/blob/flutter3.44/lib/home/view/wpy_page.dart)：TodayCoursesWidget 在上；功能卡横向排列并可重新排序；下方以页内标签切换自习室、GPA 预览和考试信息。
- [主导航源码](https://github.com/twtstudio/WePeiYang-Flutter/blob/flutter3.44/lib/home/view/home_page.dart)：底部主导航有 SafeArea；全局页面切换与页内内容切换分开。
- [GPA 页面源码](https://github.com/twtstudio/WePeiYang-Flutter/blob/flutter3.44/lib/gpa/view/gpa_page.dart)：包含均分/GPA/学分摘要、趋势曲线、可排序课程列表；成绩非数值时保留 rawScore。

**实际可借鉴**

1. 第一层展示今日课程和少量常用服务，第二层才是自习室、考试和成绩等扩展信息。
2. 学业页先给读得懂的摘要，再给课程列表；课程行用名称与学分作左侧信息，成绩在右侧突出，适合手机纵向扫描。
3. 页内“课表/成绩/考试”与底部“今日/学业/校园/我的”承担不同层级，样式也应不同。
4. 常用服务以后可以由用户整理，但样例先固定四个常用项，把其余入口收进完整服务页。

**适配问题**：功能多但优先级接近，用户难以判断当前页面最重要的内容。小蛙成绩必须保留官方 GPA、学分、均分与成绩原文；只借鉴展示层级，不沿用他校计算规则。微北洋大面积雷达图会占据首屏，小蛙本次无需照搬。

**授权**：[LICENSE](https://github.com/twtstudio/WePeiYang-Flutter/blob/flutter3.44/LICENSE) 为 GPL v3，README明确 GPL-3.0-or-later。当前只研究信息层级，样例不移植 Flutter 源码、图标或学校品牌。

## 3. Ionic React Conference App：把活动列表变成可筛选、可收集的日程

**来源与核查**

- [README](https://github.com/ionic-team/ionic-react-conference-app/blob/main/README.md)：官方的虚构会议演示应用，支持 React、Android/iOS/Web；仓库有 Capacitor 工程。
- [SchedulePage](https://github.com/ionic-team/ionic-react-conference-app/blob/main/src/pages/SchedulePage.tsx)：All/Favorites 分段、搜索栏、筛选弹层、刷新反馈。
- [SessionList](https://github.com/ionic-team/ionic-react-conference-app/blob/main/src/components/SessionList.tsx)：按时间分组，分组标题 sticky，空结果有明确反馈。
- [SessionListFilter](https://github.com/ionic-team/ionic-react-conference-app/blob/main/src/components/SessionListFilter.tsx)：分类多选及重置/完成。
- [SessionListItem](https://github.com/ionic-team/ionic-react-conference-app/blob/main/src/components/SessionListItem.tsx)：标题、时间与地点同行，点击进入详情，滑动操作收藏。

**实际可借鉴**

1. 小蛙活动页可拆成“全部 / 已收藏”，避免把发现活动与回看已收藏活动混在同一列表。
2. 上方短日期条 + 少量类别 chips；更多条件放筛选面板。列表按日期/时段组织，时间和地点始终可见。
3. 筛选没有结果时解释当前条件，并提供“清除筛选”，不出现空白屏幕。
4. 收藏保留一个可见按钮；滑动操作可以作为快捷方式，但不成为唯一操作入口。

**适配问题**：活动如果只有大图和标题，用户仍须逐项点开才能判断是否有空、在哪里、是否已结束。小蛙可在活动卡的次级信息中补报名截止、校区和来源。

**授权**：[LICENSE](https://github.com/ionic-team/ionic-react-conference-app/blob/main/LICENSE) 为 MIT。若以后实质复用代码应保留相应版权与许可文本；本轮样例自行编写，不复制演示人物、会场照片或 Ionic 品牌。

## 4. Konsta UI：用可理解的移动控件减轻首屏负担

**来源与核查**

- [README](https://github.com/konstaui/konsta/blob/master/README.md) 与 [React 官方文档](https://konstaui.com/react)：React/Vue/Svelte 的移动 UI 组件，包含 iOS 与 Material 风格。
- [Tabbar 示例](https://github.com/konstaui/konsta/blob/master/kitchen-sink/react/pages/Tabbar.jsx)：固定底栏、图标与文字、当前选中项，页面底部留出含安全区的间距。
- [SegmentedControl 示例](https://github.com/konstaui/konsta/blob/master/kitchen-sink/react/pages/SegmentedControl.jsx)：明确的单一选中状态，用于同页视图切换。
- [SheetModal 示例](https://github.com/konstaui/konsta/blob/master/kitchen-sink/react/pages/SheetModal.jsx)：从底部展开详情，提供显式关闭入口和遮罩关闭，底部使用安全区。

**实际可借鉴**

1. 全局底栏保持位置与标签稳定，不随卡片内容改变。
2. 日/周课表、全部/收藏使用页内分段切换，减少反复返回。
3. 课程详情、活动筛选、服务说明放在底部面板；关闭后回到原来的列表位置。
4. 小蛙主色、奶蛙插画与内容排版独立设计，不必为了有“原生感”更换整套技术框架。

**适配问题**：手机屏幕无法同时容纳所有字段、筛选和操作；按需展开能保留上下文。样例可用原生 HTML dialog 或自写面板表达这一思想，不需要引入 Konsta 依赖。

**授权**：[LICENSE](https://github.com/konstaui/konsta/blob/master/LICENSE) 为 MIT。

## 5. 福 uu：只观察工具箱与成绩列表，避免代码/素材复用

**来源与核查**

- [README](https://github.com/west2-online/fzuhelper-app/blob/master/README.md)：React Native 校园应用，提供官方课表、工具箱、成绩等预览。
- [工具箱预览](https://github.com/west2-online/fzuhelper-app/blob/master/docs/images/preview/toolbox.jpeg) 与 [成绩预览](https://github.com/west2-online/fzuhelper-app/blob/master/docs/images/preview/scores.jpeg)：已通过浏览器查看。工具箱采用密集图标网格和底部四栏；成绩页采用学期条、摘要与逐门课程卡。预览图可能早于当前源码，不据此断言当前发布版本完全一致。
- [工具箱源码](https://github.com/west2-online/fzuhelper-app/blob/master/app/%28tabs%29/toolbox.tsx)：依屏宽计算列数；图标与短标签；提供“更多”入口。
- [成绩卡源码](https://github.com/west2-online/fzuhelper-app/blob/master/components/academic/GradeCard.tsx)：课程名/考试类型、教师/课程类型、学分/绩点与成绩分层展示。

**可观察的通用模式**：学期切换应贴近成绩列表；摘要只保留几项关键指标；服务入口用短名和一致图标尺寸。小蛙首屏可以更克制地保留四个常用服务，完整网格放“全部服务”。

**授权核查结果**：[LICENSE](https://github.com/west2-online/fzuhelper-app/blob/master/LICENSE) 实际为 GNU AGPL v3，而 README称“宽松开源协议”并同时写有不允许用于非官方应用的附加限制表述。两处说法不一致，本研究不将其列为可直接复用代码或素材的模板。HTML 不移植该项目代码、图片、图标和版面。

## 三个可比较的 HTML 方向

这些是基于上面证据做出的设计推导，不是原项目已经实现的小蛙方案。

| 方向 | 用户第一眼要解决的事 | 首屏顺序 | 关键交互 | 主要参考 |
| --- | --- | --- | --- | --- |
| A 今日 · 奶蛙陪伴 | 下一节课在哪、今天还要做什么 | 日期/教学周 → 下一节课主卡 → 今日时间线 → 4个常用服务 → 今日活动 | 点击课程看底部详情；今天/明天切换；问小蛙入口可随时到达 | XDYou 日程卡 + 微北洋今日课程 |
| B 学业 · 课表优先 | 看整周安排与学业数据 | 紧凑标题 → 学期/教学周 → 日/周切换 → 课表主屏；成绩页为官方摘要→课程列表 | 切周/回本周；点课程看详情；课表/成绩/考试页内切换 | XDYou 周课表 + 微北洋学业层级 + Konsta 分段与面板 |
| C 校园 · 发现入口 | 找服务、选活动 | 搜索 → 常用服务 → 服务类别 → 日期/活动类别 → 活动列表 | 分类筛选；全部/收藏；活动详情；明显的清除筛选入口 | Ionic 活动流程 + Konsta 底部面板 |

### 样例比较原则

- 三份样例保留同一黄色奶蛙品牌、同一套合成资料，差异集中在信息顺序和操作路径，便于判断哪种结构更适合真实使用。
- 小蛙是校园助手，问答入口应稳定可见；不要让悬浮角色挡住筛选、发送按钮、底栏或列表末项。
- 首屏仅保留一个主要视觉焦点，黄色用于品牌和主要行动。次级卡片以浅底、深字和细分隔保持阅读效率。
- 课表严格显示时间与周次；成绩保留原文和官方统计口径；演示状态统一标明“样例数据”。真实产品不可把合成数据或来源未知信息展示为已同步学校数据。
- 手机横向避免整体页面溢出。确需横向滚动的周课表局部处理，并保留日视图；服务和成绩列表以纵向操作为主。

## 本次核查边界

已完成：5个真实仓库检索、README和LICENSE核查、相关界面源码阅读，XDYou官方海报以及福uu工具箱/成绩截图的浏览器视觉查看。未安装或运行第三方 App，未验证其学校账号流程和当前生产接口；本笔记评价的是已查到的界面结构与可迁移思路。
