# 官网校园知识库内容核查

核查日期：2026-11-18。范围为当前仓库的基础 FAQ 文档、加载器、当前本地 Chroma 索引、相关工具源码和来源声明；未连接生产服务器，未调用学校接口、模型或公开搜索。本记录核实的是“有哪些资料以及代码如何读取”，不是重新确认所有政策条款在今天仍然有效。

## 官网展示口径

官网 `content/knowledge.json` 和 `src/KnowledgeSection.jsx` 展示 7 类主题、95 篇整理资料。数量旁固定说明“本地资料核对于2026年11月18日”，并说明具体政策与办理时间以学校最新通知为准。示例按钮只把所选问题复制到剪贴板；成功提示“已复制，打开 App 试着问”，失败明确提示手动复制。组件不调用问答 API、不生成答案，也不声称点击后已在 App 中发出问题。

| 官网类别 | 源目录 | 文档数 | 当前加载器片段数 |
| --- | --- | ---: | ---: |
| 教务与选课 | `knowledge/data/教务/` | 31 | 405 |
| 校园办事 | `knowledge/data/办事/` | 18 | 140 |
| 校园生活 | `knowledge/data/生活/` | 15 | 72 |
| 第二课堂 | `knowledge/data/第二课堂/` | 13 | 153 |
| 科研与升学 | `knowledge/data/科研与升学/` | 9 | 87 |
| 就业与离校 | `knowledge/data/就业/` | 6 | 35 |
| 校内联系 | `knowledge/data/通讯/` | 3 | 109 |
| 合计 | `knowledge/data/` | **95** | **1001** |

95 是 Markdown 文件数；部分文档主题相近，不等于95个互不重复的问题。1001 是检索分块数，只用于本记录的技术核查，不放在产品页面。官网没有采用“95篇官方权威资料”“覆盖所有校园问题”“政策实时同步”等无法证明的表述。

## 复核方法与实际结果

1. 只读枚举 `knowledge/data/` 下的 Markdown 文件，共95个；按一层分类目录计数。
2. 直接运行 `knowledge/document_loader.py` 的纯文档加载函数，不初始化服务、不导入凭据配置、不联网，得到95个基础文档ID、1001个片段。
3. 用 SQLite `mode=ro` 打开 `knowledge/chroma_db/chroma.sqlite3`。其中 `faq_knowledge` 集合实际有1001条；逐项比较 `faq_XXXX_chunkN` ID和 `chroma:document` 正文，**1001条全部与当前源文档加载输出一致**。
4. 检查来源段、资料正文中的依据名称及日期形式；仅记录来源声明，没有将“写着官方”视为已完成外部真实性复核。
5. 对照 `agents/tool_registry.py`、`tools/faq_tools.py`、`xiaowo_web/chat/runner.py` 等源码，区分资料检索、个人数据与公开检索。

## 来源结构与限制

- 34篇资料注明教务处《2025本科学习指南》，主要涉及教务、科研和成绩证明办理；这不是2026年所有政策已重新核实的证明。
- 15篇资料注明《第二课堂用户指南（2026版）》，分布为第二课堂13篇、办事1篇、通讯1篇；其中一些只有原资料名称，没有可直接打开的原文URL。
- 其他来源声明包括教务处选课通知、教学日历与四六级通知，财务处缴费通知，学生工作部离校指南、学生火车票答疑，信息公开网资助细则，以及校内服务单位入口。
- 75篇文件含HTTP来源链接，20篇没有。20篇中一部分仍有具名的资料出处或服务地点，不能简单认定均为无来源；但以下7篇确实没有“相关链接”来源段：`生活/周边交通.md`、`生活/快递收发.md`、`生活/打印复印.md`、`生活/校车时刻表.md`、`生活/洗澡洗衣.md`、`生活/运动场馆.md`、`生活/食堂指南.md`。
- 一些链接只指向机构首页，无法单靠该链接证明文档中的每一个数字、地址、时间和规定。生活、就业等旧摘要不适合在官网直接宣传具体营业时间、收费、办理条件或法律结论。
- 资料存在相近或重复主题，如两类目录都有“学生证补办”；“选课退课规则”与“选课通知”也有重叠。本次没有去重，也没有修改知识库内容。
- 32篇文件的BOM使现有加载器取不到标题；34篇文件的非表格日期未被加载器识别。源文件仍有可阅读标题或日期，这不改变本次正文一致性结论；问题留给独立知识库维护任务。
- `knowledge/document_loader.py` 的 `is_official` 是通过排除少数“非官方/经验/仅供参考”关键词判断的启发式标记，不是逐篇来源审核结果；官网不据此宣称所有内容均经官方认证。

## 导入与检索链路

`config.py` 的 `KNOWLEDGE_DATA_DIR` 指向 `knowledge/data/`，`CHROMA_PERSIST_DIR` 允许环境变量覆盖；本次只检查已存在的本地索引，不输出或验证运行环境中的配置值。`knowledge/document_loader.py` 解析正文与注意事项并切分。`services/service_container.py` 仅在索引为空时自动导入；已有索引并不会因为源文档更新而每次自动重建。`rebuild_kb.py` 是需要显式 `--yes` 的重建入口，本次未运行。

`tools/faq_tools.py` 提供 `search_faq` 和 `get_faq_categories`。当前统一问答在实际需要时初始化基础知识索引；`xiaowo_web/chat/runner.py` 的 `knowledge_search` 可附加当前有效的批准索引候选，未命中资料不会作为回答引用。以上机制不代表每个示例问题本次都已通过真实模型端到端验收。

本地 `knowledge/chroma_db/web_approved/` 包含32个demo历史集合及重复代次，不计入95篇。历史资料中的“60条已批准”等数字也没有沿用为当前公开语料数量。2026-11-17发布记录将 `approved_index=false` 描述为已有软状态；本次没有连接线上刷新该状态。

## 与其他能力的边界

- 个人课表、成绩、考试、个人培养方案、五育概览等来自当前身份的学校接口或明确标记的缓存，属于查询工具，不是基础知识库文档。官网明确要求在App中登录学校账号后查看自己的数据。
- 课程推荐、课程对比和评课使用课程目录、结构化数据库及评课资料，不计入这95篇FAQ；课程推荐也不自动保证课表无冲突。
- `config/links.yaml` 是服务导航清单，不是知识文档。其“知识库80篇”旧注释已过期。
- `agents/tool_registry.py` 有33个内置工具，其中包括FAQ查询、日程写入和其他操作，不能将其称为33个实时查询接口。公开搜索由问答运行器另外注入。
- 公开联网检索和模型一般知识不能合并算作本地资料覆盖，也不能承诺所有最新政策已由本地库收录。

## 完整源文件清单

以下清单从核查时的源文件生成。“来源声明”保留资料标题与HTTP链接，省略来源段中的电话号码；无来源段会明确标注。路径均以主仓库根目录为基准，只用于维护审计，不展示在产品页面。

| 源文件 | 来源声明 | 文件标记日期 |
| --- | --- | --- |
| `knowledge/data/办事/勤工助学.md` | 学校信息公开网《中国科学技术大学勤工助学实施细则》：https://xxgk.ustc.edu.cn/2017/1025/c13970a205978/page.htm | 2017-10-25 |
| `knowledge/data/办事/医保报销.md` | 校医院：https://hospital.ustc.edu.cn | 2026-07-01 |
| `knowledge/data/办事/国家助学贷款.md` | 学校信息公开网《中国科学技术大学国家助学贷款实施细则》：https://xxgk.ustc.edu.cn/2017/1025/c13969a205976/page.htm；学工一体化系统：http://xgyth.ustc.edu.cn | 2017-10-25 |
| `knowledge/data/办事/在学证明.md` | 教务处：https://jwc.ustc.edu.cn | 2026-07-01 |
| `knowledge/data/办事/奖助体系与困难补助.md` | 中国本科招生网「奖助体系」：https://zsb.ustc.edu.cn/_t4927/jztx/list.psp | 2026-01-09 |
| `knowledge/data/办事/奖助学金申请.md` | 学生处：https://sa.ustc.edu.cn | 2026-07-01 |
| `knowledge/data/办事/学生证补办.md` | 教务处：https://jwc.ustc.edu.cn | 2026-07-01 |
| `knowledge/data/办事/学费住宿费缴纳.md` | 财务处《2026-2027学年本科老生缴费通知》：https://finance.ustc.edu.cn/2026/0729/c21813a748969/page.psp；中国科学技术大学校园缴费平台：https://revenues.ustc.edu.cn；财务处官网：https://finance.ustc.edu.cn | 2026-07-29 |
| `knowledge/data/办事/成绩单打印.md` | 教务处：https://jwc.ustc.edu.cn | 2026-07-01 |
| `knowledge/data/办事/户籍迁移.md` | 保卫处：https://bwc.ustc.edu.cn | 2026-07-01 |
| `knowledge/data/办事/教务处常见事务办理时间.md` | 教务处《本科生常见事务办理时间》：https://www.teach.ustc.edu.cn/notice/notice-info/4226.html；常见事务办理流程：https://www.teach.ustc.edu.cn/category/service/svc-student | 2026-07-31 |
| `knowledge/data/办事/数据安全与个人信息保护管理办法.md` | 第二课堂领导小组办公室《第二课堂用户指南（2026版）》 | 2026-08-01 |
| `knowledge/data/办事/本科学习指南_成绩单与证明办理.md` | 教务处《2025本科学习指南》：https://www.teach.ustc.edu.cn；综合教务系统：https://jw.ustc.edu.cn；学生学业指导中心：https://xyzd.ustc.edu.cn | 2025-07-01 |
| `knowledge/data/办事/校园卡办理.md` | 一卡通中心：东区食堂旁 | 2026-07-01 |
| `knowledge/data/办事/网上教学资源.md` | 教务处《2025本科学习指南》：https://www.teach.ustc.edu.cn；综合教务系统：https://jw.ustc.edu.cn | 2025-07-01 |
| `knowledge/data/办事/证明开具.md` | 教务处：https://jwc.ustc.edu.cn | 2026-07-01 |
| `knowledge/data/办事/请假条模板.md` | 教务处下载中心：https://jwc.ustc.edu.cn；科大APP | 2026-07-01 |
| `knowledge/data/办事/请假流程.md` | 学生处：https://sa.ustc.edu.cn | 2026-07-01 |
| `knowledge/data/就业/三方协议.md` | 就业指导中心：https://career.ustc.edu.cn | 2026-07-01 |
| `knowledge/data/就业/创业支持.md` | 团委：https://youth.ustc.edu.cn；合肥市人社局创业服务 | 2026-07-01 |
| `knowledge/data/就业/实习指南.md` | 就业指导中心：https://career.ustc.edu.cn | 2026-07-01 |
| `knowledge/data/就业/报到证.md` | 就业指导中心：https://career.ustc.edu.cn | 2026-07-01 |
| `knowledge/data/就业/本科毕业生离校指南.md` | 学生工作部处《2025届本科毕业生离校指南》：https://stuhome.ustc.edu.cn/_upload/article/files/a9/c6/77999ace48b4b4dc7d54337c9dbd/c2c82a86-fc6c-443b-b489-d8e7213b9cca.docx；学生工作部处：https://stuhome.ustc.edu.cn | 2025-05-20 |
| `knowledge/data/就业/档案转递.md` | 档案馆：https://archives.ustc.edu.cn；就业指导中心：https://career.ustc.edu.cn | 2026-07-01 |
| `knowledge/data/教务/GPA计算方法.md` | 教务处《2025本科学习指南》：https://www.teach.ustc.edu.cn；综合教务系统：https://jw.ustc.edu.cn | 2025-07-01 |
| `knowledge/data/教务/休学复学.md` | 教务处《2025本科学习指南》：https://www.teach.ustc.edu.cn；综合教务系统：https://jw.ustc.edu.cn | 2025-07-01 |
| `knowledge/data/教务/学业预警.md` | 教务处《2025本科学习指南》：https://www.teach.ustc.edu.cn；学生学业指导中心：https://xyzd.ustc.edu.cn | 2025-07-01 |
| `knowledge/data/教务/学位英语.md` | 教务处《2025本科学习指南》：https://www.teach.ustc.edu.cn；外语教学中心：https://www.teach.ustc.edu.cn | 2025-07-01 |
| `knowledge/data/教务/学分认定.md` | 教务处《2025本科学习指南》：https://www.teach.ustc.edu.cn；综合教务系统：https://jw.ustc.edu.cn | 2025-07-01 |
| `knowledge/data/教务/学生证补办.md` | 教务处官网：https://jwc.ustc.edu.cn | 2026-07-01 |
| `knowledge/data/教务/官方信息渠道.md` | 教务处官网：https://www.teach.ustc.edu.cn；综合教务系统：https://jw.ustc.edu.cn | 2025-07-01 |
| `knowledge/data/教务/教学评估.md` | 教学质量管理平台：https://tqm.ustc.edu.cn；教务处《2025本科学习指南》：https://www.teach.ustc.edu.cn | 2025-07-01 |
| `knowledge/data/教务/本科专业设置.md` | 教务处《2025本科学习指南》：https://www.teach.ustc.edu.cn；综合教务系统：https://jw.ustc.edu.cn | 2025-07-01 |
| `knowledge/data/教务/本科学习指南_体育与体质测试.md` | 教务处《2025本科学习指南》：https://www.teach.ustc.edu.cn；综合教务系统：https://jw.ustc.edu.cn | 2025-07-01 |
| `knowledge/data/教务/本科学习指南_入学注册与请假.md` | 教务处《2025本科学习指南》：https://www.teach.ustc.edu.cn；综合教务系统：https://jw.ustc.edu.cn | 2025-07-01 |
| `knowledge/data/教务/本科学习指南_学制学分与培养方案.md` | 教务处《2025本科学习指南》：https://www.teach.ustc.edu.cn；培养计划查询：https://catalog.ustc.edu.cn/plan | 2025-07-01 |
| `knowledge/data/教务/本科学习指南_学籍异动与毕业.md` | 教务处《2025本科学习指南》：https://www.teach.ustc.edu.cn；综合教务系统：https://jw.ustc.edu.cn | 2025-07-01 |
| `knowledge/data/教务/本科学习指南_思政课与科学与社会研讨课.md` | 教务处《2025本科学习指南》：https://www.teach.ustc.edu.cn；新生研讨课专栏：https://www.teach.ustc.edu.cn/special/ss | 2025-07-01 |
| `knowledge/data/教务/本科学习指南_成绩记载与GPA.md` | 教务处《2025本科学习指南》：https://www.teach.ustc.edu.cn；教学质量管理平台：https://tqm.ustc.edu.cn | 2025-07-01 |
| `knowledge/data/教务/本科学习指南_课程修读与选课.md` | 教务处《2025本科学习指南》：https://www.teach.ustc.edu.cn；综合教务系统：https://jw.ustc.edu.cn | 2025-07-01 |
| `knowledge/data/教务/本科学习指南_课程考核与缓考补考.md` | 教务处《2025本科学习指南》：https://www.teach.ustc.edu.cn；综合教务系统：https://jw.ustc.edu.cn | 2025-07-01 |
| `knowledge/data/教务/本科学习指南_辅修与微专业.md` | 教务处《2025本科学习指南》：https://www.teach.ustc.edu.cn；综合教务系统：https://jw.ustc.edu.cn | 2025-07-01 |
| `knowledge/data/教务/校历与学期安排.md` | 教务处《2026年秋季学期教学日历》：https://www.teach.ustc.edu.cn/calendar/20135.html；教务处《2026年春、夏季学期教学日历》：https://www.teach.ustc.edu.cn/calendar/19714.html | 2026-07-16 |
| `knowledge/data/教务/校定通修课程设置.md` | 教务处《2025本科学习指南》：https://www.teach.ustc.edu.cn；综合教务系统：https://jw.ustc.edu.cn | 2025-07-01 |
| `knowledge/data/教务/毕业审核.md` | 教务处《2025本科学习指南》：https://www.teach.ustc.edu.cn；授予学位基本要求：https://xxgk.ustc.edu.cn/syxwjbyq/list.htm | 2025-07-01 |
| `knowledge/data/教务/科技英才班选拔.md` | 教务处《关于2025级科技英才班选拔工作的通知》：https://www.teach.ustc.edu.cn/education/edu-elite/19402.html；校级科技英才班一览表：https://www.teach.ustc.edu.cn/education/edu-elite/3014.html | 2025-08-27 |
| `knowledge/data/教务/缓考申请.md` | 教务处《2025本科学习指南》：https://www.teach.ustc.edu.cn；综合教务系统：https://jw.ustc.edu.cn | 2025-07-01 |
| `knowledge/data/教务/考试纪律.md` | 教务处《2025本科学习指南》：https://www.teach.ustc.edu.cn；综合教务系统：https://jw.ustc.edu.cn | 2025-07-01 |
| `knowledge/data/教务/英语四六级考试报名.md` | 教务处《关于2026年上半年全国大学英语四、六级考试报名有关工作的通知》：https://www.teach.ustc.edu.cn/notice/notice-exam/19877.html；教务处《关于2026年上半年全国大学英语四、六级笔试工作的通知》：https://www.teach.ustc.edu.cn/notice/notice-exam/20219.html；全国大学英语四、六级考试报名网站：https://cet-bm.neea.edu.cn；中国教育考试网：https://www.neea.edu.cn | 2026-01-28 |
| `knowledge/data/教务/补考规则.md` | 教务处《2025本科学习指南》：https://www.teach.ustc.edu.cn；综合教务系统：https://jw.ustc.edu.cn | 2025-07-01 |
| `knowledge/data/教务/转专业政策.md` | 教务处《2025本科学习指南》：https://www.teach.ustc.edu.cn；综合教务系统：https://jw.ustc.edu.cn | 2025-07-01 |
| `knowledge/data/教务/辅修双学位.md` | 教务处《2025本科学习指南》：https://www.teach.ustc.edu.cn；综合教务系统：https://jw.ustc.edu.cn | 2025-07-01 |
| `knowledge/data/教务/选课管理规则.md` | 综合教务系统：https://jw.ustc.edu.cn；教务处《2025本科学习指南》：https://www.teach.ustc.edu.cn | 2026-06-15 |
| `knowledge/data/教务/选课退课规则.md` | 教务处《2026年秋季学期本科生选课通知》：https://www.teach.ustc.edu.cn/notice/notice-teaching/20425.html；综合教务系统：https://jw.ustc.edu.cn | 2026-07-16 |
| `knowledge/data/教务/选课通知_2026秋季.md` | 教务处《2026年秋季学期本科生选课通知》：https://www.teach.ustc.edu.cn/notice/notice-teaching/20425.html；综合教务系统：https://jw.ustc.edu.cn | 2026-07-16 |
| `knowledge/data/生活/周边交通.md` | 无来源段 | 2026-07-01 |
| `knowledge/data/生活/图书馆规则.md` | 图书馆：https://lib.ustc.edu.cn | 2026-07-01 |
| `knowledge/data/生活/学生优惠火车票.md` | 学生工作部处《学生证（含购买优惠火车票）相关问题答疑》：http://stuhome.ustc.edu.cn/2025/0915/c2311a700860/page.htm；铁路 12306：https://www.12306.cn；学信网：https://www.chsi.com.cn | 2026-01-09 |
| `knowledge/data/生活/宿舍管理.md` | 学生处：https://sa.ustc.edu.cn | 2026-07-01 |
| `knowledge/data/生活/心理健康.md` | 心理咨询中心：东区学生活动中心3楼 | 2026-07-01 |
| `knowledge/data/生活/心理咨询.md` | 心理咨询中心：东区学生活动中心3楼 | 2026-07-01 |
| `knowledge/data/生活/快递收发.md` | 无来源段 | 2026-07-01 |
| `knowledge/data/生活/打印复印.md` | 无来源段 | 2026-07-01 |
| `knowledge/data/生活/本科新生入学报到流程.md` | 中国科大新闻网《欢迎新同学！中国科大2026级本科新生入学报到》：https://news.ustc.edu.cn/info/1055/96002.htm | 2026-08-13 |
| `knowledge/data/生活/校医院指南.md` | 校医院：https://hospital.ustc.edu.cn | 2026-07-01 |
| `knowledge/data/生活/校车时刻表.md` | 无来源段 | 2026-07-01 |
| `knowledge/data/生活/洗澡洗衣.md` | 无来源段 | 2026-07-01 |
| `knowledge/data/生活/网络接入.md` | 网络中心：https://net.ustc.edu.cn | 2026-07-01 |
| `knowledge/data/生活/运动场馆.md` | 无来源段 | 2026-07-01 |
| `knowledge/data/生活/食堂指南.md` | 无来源段 | 2026-07-01 |
| `knowledge/data/科研与升学/保研政策.md` | 教务处《2025本科学习指南》：https://www.teach.ustc.edu.cn；研究生院：https://gradschool.ustc.edu.cn | 2025-07-01 |
| `knowledge/data/科研与升学/出国交流.md` | 国际交流与合作处：https://iao.ustc.edu.cn | 2026-07-01 |
| `knowledge/data/科研与升学/大研计划.md` | 教务处《2025本科学习指南》：https://www.teach.ustc.edu.cn；综合教务系统：https://jw.ustc.edu.cn | 2025-07-01 |
| `knowledge/data/科研与升学/学术会议.md` | 研究生院：https://grad.ustc.edu.cn | 2026-07-01 |
| `knowledge/data/科研与升学/实验室安全.md` | 实验室管理处：https://lab.ustc.edu.cn | 2026-07-01 |
| `knowledge/data/科研与升学/本科学习指南_大研大创与竞赛.md` | 教务处《2025本科学习指南》：https://www.teach.ustc.edu.cn；综合教务系统：https://jw.ustc.edu.cn | 2025-07-01 |
| `knowledge/data/科研与升学/本科学习指南_毕业论文.md` | 教务处《2025本科学习指南》：https://www.teach.ustc.edu.cn；综合教务系统：https://jw.ustc.edu.cn | 2025-07-01 |
| `knowledge/data/科研与升学/考研指南.md` | 研招网：https://yz.chsi.com.cn；研究生院：https://grad.ustc.edu.cn | 2026-07-01 |
| `knowledge/data/科研与升学/论文提交.md` | 教务处《2025本科学习指南》：https://www.teach.ustc.edu.cn；综合教务系统：https://jw.ustc.edu.cn | 2025-07-01 |
| `knowledge/data/第二课堂/劳动教育课程实施细则.md` | 第二课堂领导小组办公室《第二课堂用户指南（2026版）》 | 2026-08-01 |
| `knowledge/data/第二课堂/各学院第二课堂综测运用方案.md` | 第二课堂领导小组办公室《第二课堂用户指南（2026版）》 | 2026-08-01 |
| `knowledge/data/第二课堂/学生骨干述职评议办法.md` | 第二课堂领导小组办公室《第二课堂用户指南（2026版）》 | 2026-08-01 |
| `knowledge/data/第二课堂/志愿服务时长转化劳育学时.md` | 第二课堂领导小组办公室《第二课堂用户指南（2026版）》；青春科大平台：https://young.ustc.edu.cn | 2026-08-01 |
| `knowledge/data/第二课堂/本科生综合素质评价实施办法.md` | 第二课堂领导小组办公室《第二课堂用户指南（2026版）》 | 2026-08-01 |
| `knowledge/data/第二课堂/第二课堂培养方案与五育模块.md` | 第二课堂领导小组办公室《第二课堂用户指南（2026版）》；青春科大平台：https://young.ustc.edu.cn | 2026-08-01 |
| `knowledge/data/第二课堂/第二课堂学年静态成绩单.md` | 第二课堂领导小组办公室《第二课堂用户指南（2026版）》 | 2026-08-01 |
| `knowledge/data/第二课堂/第二课堂学时获取途径.md` | 第二课堂领导小组办公室《第二课堂用户指南（2026版）》；青春科大平台：https://young.ustc.edu.cn | 2026-08-01 |
| `knowledge/data/第二课堂/第二课堂平台使用指南.md` | 第二课堂领导小组办公室《第二课堂用户指南（2026版）》；青春科大平台：https://young.ustc.edu.cn | 2026-08-01 |
| `knowledge/data/第二课堂/第二课堂成绩单管理办法.md` | 第二课堂领导小组办公室《第二课堂用户指南（2026版）》 | 2026-08-01 |
| `knowledge/data/第二课堂/第二课堂项目建设管理办法.md` | 第二课堂领导小组办公室《第二课堂用户指南（2026版）》 | 2026-08-01 |
| `knowledge/data/第二课堂/第二课堂项目督导与处罚细则.md` | 第二课堂领导小组办公室《第二课堂用户指南（2026版）》 | 2026-08-01 |
| `knowledge/data/第二课堂/艺术实践课程实施细则.md` | 第二课堂领导小组办公室《第二课堂用户指南（2026版）》 | 2026-08-01 |
| `knowledge/data/通讯/教务处工作人员分工.md` | 教务处工作人员：https://www.teach.ustc.edu.cn/about/staff | 2026-07-31 |
| `knowledge/data/通讯/教学秘书联系方式.md` | 教务处《教学秘书联系方式及办公地点》：https://www.teach.ustc.edu.cn/service/svc-student/4427.html | 2026-07-31 |
| `knowledge/data/通讯/第二课堂通讯录.md` | 第二课堂领导小组办公室《第二课堂用户指南（2026版）》；青春科大平台：https://young.ustc.edu.cn | 2026-08-01 |

## 组件验证（2026-11-18）

- JSON的7类数量逐项与对应源目录一致，总计95篇；类别ID唯一，均有主题和示例。
- `KnowledgeSection.jsx` 与 `knowledge.css` 通过esbuild内存编译，没有额外构建产物。
- 使用既有回环预览和新的隔离浏览器上下文，仅在该上下文替换入口模块以独立渲染组件，没有修改App源码。
- 7类默认均显示；原生details可通过键盘Enter展开和收起。
- 剪贴板成功时内容与所选问题一致，并显示“已复制，打开 App 试着问”；被拒绝时显示手动复制提示。
- 不支持Clipboard API时，已验证兼容复制路径会清理临时输入框。剪贴板在测试上下文中模拟，未改动用户系统剪贴板。
- 1440px为两列，390px与320px为一列，三个尺寸均无文档横向溢出。
- 验证中没有页面脚本错误，也没有问答API请求。此次组件验证不替代主页面整合后的视觉复核和全站构建。
