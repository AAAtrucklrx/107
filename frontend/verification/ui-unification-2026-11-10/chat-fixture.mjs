const runs=new Map();
export async function chatFixture(req,res,path){
 if(path==='/chat/runs' && req.method==='POST'){
  let raw='';for await(const chunk of req) raw+=chunk;
  const question=JSON.parse(raw).question||'',id='ui-'+(runs.size+1),at=new Date().toISOString();
  const sources=[
   {source_id:'local-example',citation:1,title:'合成校园办事说明',level:'local_curated',validity:'active',fetched_at:at,excerpt:'这是本次回答实际使用的合成本地片段。办理事项应以学校公开通知为准。',excerpt_kind:'local_chunk'},
   {source_id:'web-example',citation:2,title:'合成公开网页资料',display_url:'https://www.ustc.edu.cn/',level:'official_primary',validity:'current',fetched_at:at,excerpt:'合成网页原句：学校公开服务提供课程与校园活动信息。',excerpt_kind:'web_page'},
   {source_id:'legacy-example',citation:3,title:'旧回复未保存片段的示例',display_url:'https://www.ustc.edu.cn/',level:'official_primary',validity:'cached'}
  ];
  const table={title:'合成课程点评',source_tool:'recommend_courses',columns:['课程','教师','适合原因','作业负担','考核与考勤','评分·样本','难度与给分','其他班级','开课状态','证据摘录','评课来源'],rows:[['合成艺术赏析','合成教师','艺术文化方向，关注鉴赏与讨论','每周短作业','历史评论提及期末论文','9.2分 · 30条','难度较低；先修暂无证据','其他班级暂无数据','本学期开课待核实','合成评课原句：课程包含艺术史讨论与鉴赏作业。','https://icourse.club/course/101/']],source_label:'合成验收数据'};
  const review=/点评|选课/.test(question),markdown=review?'可以先了解**合成艺术赏析**。下面的历史点评只作为参考，开课情况仍需确认。[2]':'这是一条用于验收来源的合成回答。本地资料和网页原句都可以展开查看。[1][2]';
  const claims=[{claim_id:'c1',text:markdown,kind:'factual',status:'confirmed',verification_scope:'answer',evidence:[{source_id:'local-example',citation:1,relation:'supports'}]},{claim_id:'c2',text:'学校公开服务提供课程与校园活动信息。',kind:'factual',status:'confirmed',verification_scope:'claim',evidence:[{source_id:'web-example',citation:2,relation:'supports',quote:'学校公开服务提供课程与校园活动信息。'}]}];
  const data=[{type:'stage.changed',data:{stage:'local_retrieval',message:'正在检索本地资料'}},{type:'stage.changed',data:{stage:'web_search',message:'正在查询公开资料'}},...(review?[{type:'data.table',data:table}]:[]),{type:'answer.completed',data:{answer_id:id,markdown,sources,claims,structured:review?[table]:[],limitations:['合成验收数据，不代表真实查询结果。'],terminal_reason:'local_answer'}}];
  runs.set(id,data.map((e,i)=>`data: ${JSON.stringify({...e,id:i+1,run_id:id,at})}\n\n`).join(''));
  res.setHeader('Content-Type','application/json');res.end(JSON.stringify({run_id:id,conversation_id:null,requested_mode:'auto',effective_mode:'auto',events_url:'/chat/runs/'+id+'/events'}));return true;
 }
 const match=/^\/chat\/runs\/(ui-\d+)\/events$/.exec(path);
 if(match){res.setHeader('Content-Type','text/event-stream');res.end(runs.get(match[1])||'');return true;}
 return false;
}
