// Independently invented data for local UI previews. No real account or source record.
export const stamp = '2026-11-18T02:00:00.000Z';
export const source = {kind:'website_demo',label:'演示数据',demo:true,stale:false};
export const identity = {id:'DEMO-2026-0001',name:'小蛙同学（演示）',major:'智能科学（演示）',grade:'2025级',profile_source:'website_demo'};
export const session = {jw_session:false,principal:{id:identity.id,auth_mode:'demo',authenticated:true,profile:identity,is_admin:false,review_namespace:null},capabilities:{public_chat:true,server_history:false,personal_academic:true,knowledge_review:false,production_publish:false},csrf_token:'local-synthetic-demo-only'};
export const config = {environment:'development',auth_mode:'demo',version:'1.3.18 · 合成演示',features:{chat:true,web_search:false,personal_workspace:true,review_workspace:false,ingestion_worker:false,demo_reset_enabled:false,school_sso:false,cas_callback:false,mobile_session_v2:false},time_budget_seconds:{search:4,evidence:12,generation:18,total:20}};
export const courses = [
 ['D101','计算思维导论','林示例',1,'08:10','09:45','星河楼 A101',3,[1,2]],
 ['D102','离散结构基础','周示例',1,'14:10','15:45','星河楼 B202',4,[6,7]],
 ['D103','科学表达与写作','陈示例',2,'10:00','11:35','月湾楼 C103',2,[3,4]],
 ['D104','数据艺术实践','叶示例',3,'08:10','09:45','星河楼 A102',3,[1,2]],
 ['D105','机器人创意实验','方示例',3,'14:10','15:45','创想实验室 201',3,[6,7]],
 ['D106','概率与生活','许示例',4,'10:00','11:35','月湾楼 B203',3,[3,4]],
 ['D107','跨学科设计','顾示例',5,'08:10','09:45','创想工坊 102',2,[1,2]],
].map(([course_code,course_name,teacher,weekday,start_time,end_time,location,credits,periods])=>({course_code,course_name,teacher,credits,semester:'2026年秋季学期',location,time:`${['','周一','周二','周三','周四','周五'][weekday]} ${start_time}–${end_time}`,meetings:[{meeting_id:`${course_code}-a`,weekday,day:['','周一','周二','周三','周四','周五'][weekday],week_numbers:Array.from({length:18},(_,i)=>i+1),weeks:'第1–18周',periods,period_label:`第${periods[0]}–${periods[1]}节`,start_time,end_time,location,teachers:[teacher],raw:'独立虚构排课'}]}));
export const grades = [
 ['计算思维导论',3,91,4.0],['离散结构基础',4,87,3.7],['科学表达与写作',2,94,4.3],['数据艺术实践',3,89,3.7],['探索性实验',2,96,4.3],['生活中的算法',2,88,3.7],['学术沟通入门',2,92,4.0],['运动与健康',1,90,4.0],
].map(([course_name,credits,score,grade_point],i)=>({course_code:`DG${i+1}`,course_name,credits,score,score_display:String(score),grade_point,semester:i<4?'2026年春季学期':'2025年秋季学期',can_see:true,passed:true}));
export const schedule = {semester:'2026年秋季学期（演示）',semester_code:'DEMO-2026-1',semester_start:'2026-08-31',semester_end:'2027-01-03',total_weeks:18,current_week:12,week_start_day:1,server_date:'2026-11-18',server_weekday:3,courses,unparsed_courses:[],source,limitations:['课程、教师、地点与时间均为独立虚构示例。']};
export const overview = {identity,grade_contract_version:2,metrics:{gpa:3.92,completed_credits:19,current_credits:20,grade_count:8,total_credits:19,weighted_score:90.42,arithmetic_score:90.88,failed_credits:0},grades,recent_grades:grades.slice(0,4),source,limitations:['身份、课程与成绩均为演示数据，不对应任何学生。']};
const programCourses = grades.map((g,i)=>({code:g.course_code,name:g.course_name,credit:g.credits,required:'必修',term:i<4?'1春':'1秋',category:i<3?'通识课程':i<6?'学科基础':'专业实践'}));
programCourses.push(...courses.slice(4).map((c,i)=>({code:c.course_code,name:c.course_name,credit:c.credits,required:'必修',term:'2秋',category:['专业实践','学科基础','通识课程'][i]})));
const futureProgram = [
 ['通识课程',[4,3,3,3,3,3,3,3],['文明与技术','逻辑表达','科学阅读','环境与社会','合作沟通','探索精神','公共叙事','创新伦理']],
 ['学科基础',[4,4,3,3,3,3,3,3,3,3,3,3],['数理方法','算法模型','系统思维','信息结构','智能感知','数值实验','网络基础','信号探索','计算建模','工程表达','实验设计','综合分析']],
 ['专业实践',[4,4,4,3,3],['交互原型工作坊','机器人系统实践','数据故事创作','开放项目协作','毕业设计示例']],
];
futureProgram.forEach(([category,credits,names],group)=>names.forEach((name,i)=>programCourses.push({code:`DP${group+1}-${i+1}`,name,credit:credits[i],required:'必修',term:i<4?'2春':'3秋',category})));
export const program = {program:{name:'智能科学培养方案（演示）',college:'示例学院',grade:'2025级',totalCredits:150,modules:[{category:'通识课程',required_credits:36,course_count:12},{category:'学科基础',required_credits:48,course_count:16},{category:'专业实践',required_credits:24,course_count:8}],courses:programCourses},progress:{taken_courses_known:true,percent:17.6,credits_taken:19,credits_required:108,modules_progress:[{category:'通识课程',taken:3,total:12},{category:'学科基础',taken:3,total:16},{category:'专业实践',taken:2,total:8}]},source,banner:'演示数据 · 虚构培养方案',limitations:['虚构方案包含108学分必修与42学分选修；此处展示全部必修示例。']};
const serviceRows=[
 ['教务中心','课程与学籍','教学管理',true],['图书馆','馆藏检索与借阅','学习资源',true],['课程目录','按主题浏览课程','教学管理',true],['校园邮箱','查看校园邮件','个人事务',true],
 ['成绩证明','了解材料申请流程','个人事务',false],['校园卡服务','查询服务办理入口','个人事务',false],['学生事务','查看常见办事流程','个人事务',false],
 ['交流项目','查看交流项目介绍','出国交流',false],['语言学习','探索语言学习资源','出国交流',false],['行前准备','查看行前准备清单','出国交流',false],
 ['电子资源','浏览示例学习资源','学习资源',false],['学术讲座','查看讲座安排','学习资源',false],['培养方案','查看方案说明','教学管理',false],
];
export const services = {items:serviceRows.map(([name,description,category,featured],i)=>({name,description:`${description}（演示入口，不连接实际服务）`,category,featured,priority:i,url:`http://127.0.0.1:5198/__demo/blocked?service=${i}`})),categories:['教学管理','学习资源','个人事务','出国交流'],source};
export const activities = {items:[
 ['DEMO-A1','创意机器人工作坊','wisdom','实践','2026-11-20T14:00:00','2026-11-20T16:00:00','创想工坊 102'],
 ['DEMO-A2','数据可视化分享会','wisdom','讲座','2026-11-21T15:00:00','2026-11-21T17:00:00','星河楼报告厅'],
 ['DEMO-A3','校园科普志愿日','virtue','志愿','2026-11-22T09:00:00','2026-11-22T11:00:00','示例活动中心'],
 ['DEMO-A4','星湖趣味跑','body','运动','2026-11-23T16:00:00','2026-11-23T17:00:00','星湖运动场'],
 ['DEMO-A5','光影手作展','pretty','艺术','2026-11-24T14:00:00','2026-11-24T16:00:00','月湾展厅'],
 ['DEMO-A6','绿色校园劳动体验','work','劳动','2026-11-25T09:00:00','2026-11-25T11:00:00','示例生态园'],
].map(([id,title,module,category,start_time,end_time,location])=>({id,title,module:({virtue:'d',wisdom:'z',body:'t',pretty:'m',work:'l'})[module],category,start_time,end_time,location,description:'本活动及安排为独立虚构的演示数据。',organizer:'示例学生社团',deadline:'2026-11-19T18:00:00',form:'线下体验（演示）'})),source,fetched_at:stamp,limitations:['所有活动、地点、日期和状态均为虚构示例。']};
export const young = {schema_version:1,owner:{student_id:identity.id},fetched_at:stamp,source,profile:{total_hours:72,modules:[{key:'virtue',name:'德',hours:12,score:2.4},{key:'wisdom',name:'智',hours:22,score:4.1},{key:'body',name:'体',hours:16,score:3.2},{key:'pretty',name:'美',hours:8,score:1.8},{key:'work',name:'劳',hours:14,score:2.7}]},labels:['科普创作','机器人','手工设计','校园慢跑','阅读分享'].map((name,i)=>({id:`DEMO-L${i}`,name,chosen_at:stamp})),pending_activities:[{id:'DEMO-P1',item_id:'DEMO-A1',name:'创意机器人工作坊（演示）',start_time:'2026-11-20 14:00',end_time:'2026-11-20 16:00',state:'待参与（演示）'}],sections:Object.fromEntries(['profile','labels','pending_activities'].map(k=>[k,{status:'ok',fetched_at:stamp,complete:true}])),limitations:['五育学时、评分、兴趣和参与状态均为独立虚构示例。']};
export const toolsDirectory={items:[{id:'demo-calendar',name:'示例日程助手',description:'整理虚构的学习安排。',url:'http://127.0.0.1:5198/__demo/blocked',category:'study',tool_id:'demo-calendar',application_id:'DEMO-TOOL-1',display_description:'整理虚构的学习安排。',normalized_url:'http://127.0.0.1:5198/__demo/blocked',published_at:1794967200,version:1,status:'active'},{id:'demo-reading',name:'示例阅读清单',description:'记录阅读灵感与计划。',url:'http://127.0.0.1:5198/__demo/blocked',category:'study',tool_id:'demo-reading',application_id:'DEMO-TOOL-2',display_description:'记录阅读灵感与计划。',normalized_url:'http://127.0.0.1:5198/__demo/blocked',published_at:1794967200,version:1,status:'active'}],categories:['study','life','information','community','other'],source};
export const views = [
 ['chat-schedule-answer','/','发送“明天有哪些课程？”'],['academic-overview','/academic','默认周课表'],['services-home','/campus','默认服务页'],['activities-overview','/activities','默认五育概览'],['academic-program','/academic','点击“培养方案”'],['chat-sources','/','发送“示例图书馆怎么借书？”后点击来源'],['pet-companion','/','默认欢迎页；等待奶蛙提示结束'],['academic-grades','/academic','点击“成绩”'],['academic-day','/academic','点击“日”'],['academic-course-detail','/academic','点击一节课程'],['academic-grade-stats','/academic','点击“成绩”，展开统计详情'],['academic-courses','/academic','点击“在修课程”'],['services-study-abroad','/campus','展开“出国交流”'],['services-personal','/campus','展开“个人事务”'],['services-tools','/campus','点击“校园工具”'],['activities-progress','/activities','向下滚动至“我的兴趣”和活动分类'],['activities-categories','/activities','向下滚动至五育活动分类'],['activities-list','/activities','点击“智育”分类'],['pet-settings','/profile','向下滚动至“奶蛙桌宠”'],['pet-menu','/profile','点击“和奶蛙玩一会儿”'],['chat-table','/','发送“展示我的课程成绩”'],['chat-current','/','发送“帮我整理学习计划”'],
 ['chat-rich-bubbles','/','发送“示例实验室怎么预约开放时间？”展示双色气泡与高亮外链排版'],
 ['chat-continue','/','发送“请详细整理示例新生的选课与培养方案攻略”展示长回答截断与继续生成'],
 ['chat-faculty','/','发送“示例信息学院有哪些做智能感知方向的老师和实验室？”展示师资与实验室卡片'],
].map(([id,path,steps])=>({id,path,steps,url:`${path}?demoView=${id}`}));
export function chatFixture(view){
 if(view==='chat-rich-bubbles'){
  return {
   question:'示例实验室怎么预约开放时间？',
   answer:'### 开放时段与预约\n\n1. **日常开放**：周一至周五 `08:30–21:30`，周末 `09:00–18:00`。\n2. **线上预约**：提前一天在 [示例实验预约平台](https://example.edu.cn/lab-booking) 登记工位。\n3. **安全准入**：首次进入前阅读 [实验室安全须知](https://example.edu.cn/lab-safety)。\n\n> 以上链接与时间均为虚构演示数据。',
   structured:[],
   sources:[{source_id:'DEMO-LAB-1',title:'示例创想实验室开放指南（演示资料）',display_url:'https://example.edu.cn/lab-booking',institution:'虚构校园资料库',domain:'example.edu.cn',published_at:'2026-12-01',fetched_at:stamp,level:'演示来源',validity:'仅演示',citation:1,excerpt:'周一至周五 08:30–21:30 开放，需提前一天在线登记工位。',excerpt_kind:'local_chunk',excerpt_truncated:false}],
   truncated:false,
   terminal_reason:'completed',
  };
 }
 if(view==='chat-continue'){
  return {
   question:'请详细整理示例新生的选课与培养方案攻略',
   answer:'### 一、先看培养方案模块\n\n示例智能科学方案共 **150 学分**（108 必修 + 42 选修），建议按以下顺序安排：\n\n1. **通识与数理基础**：前两学期优先修完核心基础课，避免影响后续专业课先修关系。\n2. **实验与实践学分**：尽早了解工坊类课程容量，合理搭配作业量较大的课程。\n\n### 二、选课阶段注意事项\n\n- **预选阶段**：先锁定必修课与心仪时间段，留意跨校区通勤间隔。\n- **退改选阶段**：前两周试听后再决定是否调整……',
   structured:[],
   sources:[{source_id:'DEMO-GUIDE-1',title:'示例本科选课与培养方案说明（演示资料）',display_url:null,institution:'虚构教务指南',domain:'本地演示',published_at:'2026-12-01',fetched_at:stamp,level:'演示来源',validity:'仅演示',citation:1,excerpt:'虚构选课与培养方案示例，用于展示长回答触顶后的「继续生成」续写入口。',excerpt_kind:'local_chunk',excerpt_truncated:false}],
   truncated:true,
   terminal_reason:'MAX_TOKENS',
  };
 }
 if(view==='chat-faculty'){
  return {
   question:'示例信息学院有哪些做智能感知方向的老师和实验室？',
   answer:'在虚构的「示例信息学院」演示库中，检索到以下相关师资与科研平台，可点击卡片条目继续追问研究方向：',
   structured:[
    {title:'示例信息学院 · 相关师资（演示数据）',columns:['姓名','职称','研究方向'],rows:[['林示例','教授','智能感知、边缘计算'],['周示例','特任副研究员','无线感知、物联网系统'],['陈示例','副教授','多模态信号处理']],source_tool:'query_faculty_and_org',scope:'public',source_label:'演示师资库',range_label:'示例信息学院',fetched_at:stamp},
    {title:'关联科研平台（演示数据）',columns:['实验室名称','方向关键词'],rows:[['星河智能感知实验室','智能感知、低功耗传感'],['创想物联网工坊','无线网络、嵌入式系统']],source_tool:'query_faculty_and_org',scope:'public',source_label:'演示实验室库',range_label:'示例信息学院',fetched_at:stamp},
   ],
   sources:[{source_id:'DEMO-FACULTY-1',title:'示例信息学院师资与实验室名录（演示资料）',display_url:null,institution:'虚构校园权威库',domain:'本地演示',published_at:'2026-12-01',fetched_at:stamp,level:'演示来源',validity:'仅演示',citation:1,excerpt:'以上学院、师资与实验室均为独立虚构数据，用于展示权威校园库结构化卡片。',excerpt_kind:'local_chunk',excerpt_truncated:false}],
   truncated:false,
   terminal_reason:'completed',
  };
 }
 const question=view==='chat-table'?'展示我的课程成绩':view==='chat-sources'?'示例图书馆怎么借书？':view==='chat-current'?'帮我整理学习计划':'明天有哪些课程？';
 const answer=view==='chat-table'?'下面是虚构同学的课程成绩，供界面演示。':view==='chat-sources'?'示例图书馆支持查询馆藏、预约借阅和查看归还日期。下列来源是本地演示资料，不代表实际校园规定。':view==='chat-current'?'可以先安排一段专注学习，再留出复盘与休息时间。下面是一份虚构的学习计划：\n\n1. 09:00–10:00，梳理课程笔记。\n2. 10:15–11:00，完成练习与自测。\n3. 下午整理疑问，留出运动和休息时间。\n\n你也可以按自己的节奏调整。':'演示课表中，周四安排了“概率与生活”，10:00–11:35，在月湾楼 B203。课程、时间和地点均为虚构示例。';
 const structured=view==='chat-table'?[{title:'课程成绩（演示数据）',columns:['课程','学分','成绩'],rows:grades.slice(0,4).map(g=>[g.course_name,String(g.credits),g.score_display]),source_tool:'query_grade',scope:'account',source_label:'演示数据',range_label:'虚构学期',fetched_at:stamp}]:[];
 const sources=view==='chat-sources'?[{source_id:'DEMO-SOURCE-1',title:'示例图书馆借阅说明（演示资料）',display_url:null,institution:'虚构校园资料库',domain:'本地演示',published_at:'2026-11-01',fetched_at:stamp,level:'演示来源',validity:'仅演示',citation:1,excerpt:'本地虚构资料：提供馆藏查询、借阅预约和归还提醒，仅供展示来源面板。',excerpt_kind:'local_chunk',excerpt_truncated:false}]:[];
 return {question,answer,structured,sources,truncated:false,terminal_reason:'completed'};
}
