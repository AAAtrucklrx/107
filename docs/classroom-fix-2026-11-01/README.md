# 空教室接口与算法复核（2026-11-01）

本记录仅包含公开教室信息、聚合统计与合成测试。部署后的本人验证仅在服务器内存中使用用户已授权的本人会话，未输出、导出或另存学校凭据；原始全校课程/教师内容未写入仓库。

**状态：已部署新服务器 150.158.32.37，1716 项后端回归通过，6 项真实学校数据查询与匿名 HTTPS/SSE 验收通过。无需更新 APK。** 匿名请求没有应用登录门槛，但学校限制当前云服务器的校外匿名数据访问，详见下文；本次不宣称云端匿名数据获取已恢复。

## 历史记录复核

已直接核对服务器中相关空教室问答：11月1日询问二教、三教、五教“今天全天”时，旧结果把二教只统计为26间、三教17间，并声称整天无空闲、五教数据不完整；10月29日的另一次结果把返回列表截为10间，又将10当成全部空闲数量。根因分别是以当天占用推导目录、将“全天”误解为连续24小时空闲、官方午夜哨兵值解析失败，以及列表截断影响计数。

## 官方接口及访问边界

- 官方页面：<https://catalog.ustc.edu.cn/query/classroom>
- 页面当前引用脚本：<https://catalog.ustc.edu.cn/assets/index-DeAsVxMB.js>
- 实时占用：`GET /api/teach/timetable-public-all/YYYY-MM-DD`，响应 `timetable` 包含 `lessons`、`tmpLessons`、`roomOccupies`、`exams`、`makeupExams`、`tmpExams` 六类数组。字段至少为 `buildingCode`、`classroomName`、`start`、`end`。
- 本机原生 curl，无 Cookie、无 UA 伪装，HTTPS 校验开启，可以匿名读取页面与真实 JSON；`/api/restricted` 为 `false`。本机 Python requests 默认 UA 返回 502，项目真实应用标识 `XiaowaAssistant/1.0` 返回 200。不能据此声称公共接口必须用户登录，也不能据此声称公网服务器一定可匿名访问。
- 同时从新云服务器匿名请求：`/api/restricted` 返回 `true`，公共占用 JSON 返回401；页面本身200仅代表能加载网页壳。现有学校登录会话通过正常 SSO 可读取数据。未增加应用登录门槛，未共享任何用户 Cookie 给匿名请求，未绕过学校网络访问策略。
- 服务端现有 SSO/权限处理保持不变。匿名校外受限时，回答明确区分访问失败与“没有空教室”，给出官方公开页面，不再被联网搜索替换。校园网可匿名查询不代表云服务器的出网地址也被允许。

## 独立官方教室目录

官方页面没有从当天课程推导教室清单，而是读取脚本中的 `FN` 目录，筛选 `enabled && (canBorrow || arrangeSchedule)`，再按显示教学楼分组。267 条目录经标志筛选剩 258 条；其中一间 buildingCode=17 不在页面显示的教学楼清单，本次查询目录保留其余 **257 间**。二教54、三教72、五教35间。

`config/catalog_classrooms.json` 保存官方目录公开字段、来源页、脚本 URL、脚本 SHA-256、检索日期及版本。未保存备注中的联系人/电话等非查询必需字段。这是有版本的官方静态目录快照，不把它标成实时目录；占用数据仍实时读取。学校页面更新时应复核并更新该文件，新增的目录外占用将生成 `unlisted_rooms` 和警告，而不会被直接当作新增空教室。

旧算法把“当日有占用记录”误当所有教室，11月1日仅得到二教26间、三教17间；当天完全无占用的教室被漏掉。新算法用完整目录减去实时占用，房名保持官方 `3A102` 等值，不再拼成“三教3A102”。

## 官方时间与行政说明处理证据

官方脚本时间转换：

```js
ag = e => Number(e.replace(":", ""))
hs = e => { if (e === 0) return "00:00"; /* ... */ }
```

当天五教5105有 `start=":0", end="23:59"` 的占用记录，学校转换结果为午夜。小蛙仅接受这个已核实的 `:0` 哨兵值，任意其它坏时间不会被猜成有效时间。可定位到房间的坏时间排除该房间并标记 `unknown_rooms`，不使整栋教学楼失效；没有房号而无法定位的目标楼占用仍返回无法判断。

官方仅对三个指定教室的临时借用说明使用以下过滤：

```js
lO = ["5101", "3B103", "2721"]
cO = [/shaomy/, /63606483/, /登记/, /申请/, /确认/]
if (lO.includes(l.classroomName) && o === "tmpLessons"
    && Q.some(cO, u => l.courseName.match(RegExp(u)))) return
```

本次按上述精确条件执行，并返回 `ignored_notice_count`。其他教室、正常课程、考试及普通临时借用仍计占用，合成回归覆盖这些边界。

官方当前显示教学楼均使用 `layout=1`，课程时刻格从 **07:50到21:55**。这是全天总览的展示范围，不是教室开门时间。`mode=day_overview`（“全天/整天”）合并占用区间后取补集，返回各教室实际空档；半开区间使14:00结束的占用不挡14:00开始的查询。明确“全天都空/连续一整天”及显式00–24仍使用 `mode=range`，要求整个时窗均无占用。全天列表按整窗无占用优先、最长连续空档降序、房名排序；保留短课间的真实空档，不声称一定适合自习。

## 输出与验证

- `count` 是满足当前模式的完整数量；`displayed_count` 是实际返回列表长度；后端不再截10。
- `fully_free_count` 是整段无占用数量，不能与全天“有空档”混淆。
- `empty_rooms[].free_intervals` 是结构化区间，`free_slots` 保留显示字符串，`room` 保留官方房名。
- `outcome` 为 `ok` / `empty` / `partial` / `unavailable` / `unsupported`，用于防止问答链把已完成的工具结果替换成联网搜索。
- `total_rooms` 为快照中该楼目录总数；`unknown_rooms`、`unlisted_rooms` 和 `warnings` 明确标识不确定性。
- `source=real` 指实时占用，另附 `inventory_version`、`inventory_source_url`、`inventory_retrieved_on` 说明目录来源。无占用不等于教室已开放或允许自习。

匿名真实响应回放只保存聚合统计于 `public-replay-counts.json`，未把原始课程、教师、借用人内容放入仓库。11月1日全天总览：二教54间有空档、28间整个展示窗口无占用；三教72/55；五教34/11，5105正确排除。下午整段无占用分别41/63/21间。

## 时间、上下文与回答链

- 支持明确日期、月日、上下周、中文时钟与学校节次；跨天、倒序、冲突日期及含糊边界要求澄清，不猜测。
- “二教三教五教今天全天”分别查询；“一教或者二教”仍先澄清；随后回复“都查”可查全部。“五教呢”替换楼栋，“明天呢”保留此前有效时段。
- 空教室回答直接由工具结果生成，明确区分整段空闲、有空档、未知和上游失败，不让模型补写虚假的“放心去”等结论。完整表格继续支持现有客户端折叠、展开与历史恢复。

## 部署与验收

- 最终 `.venv-local/bin/python -m pytest tests/web -q`：**1716 passed in 103.24s**。包含真实问答图、工具计算、LegacyQaRunner 与 EvidenceAwareRunner 串联的契约测试，以及日期、目录、边界、异常、上下文、匿名状态和多楼栋回归。
- 仅更新六个相关文件：`tools/api_client.py`、`tools/course_tools.py`、`utils/time_parser.py`、`agents/qa/routing.py`、`agents/qa/nodes.py`、`config/catalog_classrooms.json`。部署前确认无运行问答，核对原文件和上传文件 SHA-256；原子替换后重启 `xiaowo-web`，部署后哈希一致。
- 加密回滚备份：`/var/backups/xiaowa-encrypted/releases/classroom-20261101T141751Z.tar.gcm`。使用服务器独立备份密钥，不保存明文凭据；未改 `.env`、数据库、旧服务器或 APK。
- HTTPS `live` 与 `ready` 均200，`ready.status=ready`。诊断字段 `approved_index=false` 仍存在，未将本次空教室修复作为解决该独立索引问题的证据。
- 服务器实时读取11月1日占用，二教/三教/五教“全天空档”和“下午整段”共6次查询均与官方公开响应回放聚合结果一致；三教全天整段无占用55间，亦与官方页面可见55间一致。见 `server-verification.json`、`public-replay-counts.json`。
- 实际匿名移动令牌 → `mode=auto` → 三楼栋工具调用 → HTTPS SSE 完整结束；校外受限回答包含三楼栋和官方链接，没有伪造0间、空表或联网搜索替换。测试令牌随后退出并验证401，原用户会话保留。见 `public-api-verification.json`。
- 前端只读兼容性复核通过：完整 `rows.length` 为数量，默认预览3行，展开完整；楼栋、日期、时间标签和每间空档按后端字段显示，无前端重复计算。

`release-manifest.json` 记录服务器部署前后文件哈希，`deployment.json` 记录部署结果。日志同目录。`verify_server.py` 仅供取得相应账号明确授权后的诊断使用，必须显式传入该账号标识，不创建/扩权诊断会话。
