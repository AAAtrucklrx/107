# 回答链路与 embedding 修复实施计划

> For agentic workers: use systematic debugging, test-driven-development and verification-before-completion. 用户已批准审计方案并要求修复、验收；在当前工作区按文件分工并行实施，不提交 Git。

**Goal:** 修复审计发现的答案覆盖、参数/上下文丢失、澄清和手机展示问题，并使百炼 embedding 在真实批量初始化中正常工作。

**Architecture:** 沿用 FastAPI/LangGraph/React/Capacitor。统一有效问句和工具参数；最终正文与证据声明分离；结构化历史加密保存；embedding 在统一适配层切批校验，成功后原子发布分类向量。

**Tech Stack:** Python/httpx/OpenAI-compatible embedding、TypeScript/React、Android Capacitor。

**Spec:** `docs/answer-chain-audit-2026-10-29.md`，以及用户本轮提供的 116 条意图例句超出百炼单次限制的故障链。

## Global Constraints

- 保留现有未提交修改；只部署新服务器 150.158.32.37，不操作旧服务器。
- 不记录凭据、原始个人数据；个人历史结构化结果继续加密；不恢复共享个人会话与缓存。
- 不自行重算学校官方成绩统计；不静默决定空教室楼栋和时段。
- 不改变既定课程推荐/冲突产品边界；不使用生产调试后门。
- 已批准实施，无需重复请求对同一方案的确认。

## Review Focus

- 116条与非整批输入顺序/维度；中途失败不会发布半套向量。
- 模型/上游失败、取消与超时后，线程上限和部分回答历史仍正确。
- 单门课、指定学期、同工具多参数不会退化到全表或漏任务。
- 私人表格后的指代不外传；独立的公开问题仍可正常检索。
- 手机窄屏、历史重开、多条核验声明不会截断或替换正文。

## Tasks

- [x] Embedding：`knowledge/vector_store.py`、`knowledge/intent_classifier.py`；失败回归→按官方限制切批/校验/初始化锁→真实116条公开例句验收。
- [x] 路由：`agents/qa/nodes.py` 路由段及新 `routing.py`、`domain.py/state.py`；有效问句/参数/任务、教秘身份、空教室澄清、课表日期、自然课程点评；合成反例先红后绿。
- [x] 交付与历史：`chat/manager.py/models.py` 与 `frontend/ChatWorkspace`；最终正文契约、加密结构历史及有界上下文、部分回答保存、先结论后折叠明细；后端与Vitest回归。
- [x] 根代理整合：`chat/runner.py`、`evidence/runner.py`、`nodes._build_tool_summary`、`course_tools.find_empty_room`；scope标签、有效/公开query、非阻塞fallback、官方指标/缓存来源、精确时段边界。
- [x] 整体验收：审计反例、后端全量、前端全量/build、手机尺寸浏览器走查；独立审查后修复遗漏。
- [x] 交付：同签名新版APK；新服务器加密备份、候选/健康验证和原子发布；公网SSE与embedding实测；记录版本、哈希、验收边界和回滚路径。

## 验收用例

“只查我的图论成绩”“我这学期的绩点”“下周四课表”“上周课表”“查成绩和课表”“两个学期GPA对比”；“点评我培养方案中的图论”；“我的教密是谁”与显式学院；“找空教室”→补楼栋时段；“高新B今天10:00到12:00”；第二课堂→“那下周呢”；展示课程→“第二门怎么样”；两条正文+首条未核验claim；超时部分正文重开；真实116条embedding且分类不是fallback。

完成记录：[1.2.5交付与验收](../../answer-chain-release-2026-10-29.md)。
