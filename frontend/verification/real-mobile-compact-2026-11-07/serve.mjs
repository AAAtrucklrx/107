// Isolated acceptance server. Synthetic data only; never forwards API requests.
// This file is outside src/public and is not included in any app build.
import { createServer } from 'vite';
import { fileURLToPath } from 'node:url';
import { apiFixture, session, events } from '../fixtures.mjs';

const root = fileURLToPath(new URL('../../', import.meta.url));
const time = new Date().toISOString();
const source = { kind: 'real', label: '合成验收数据', demo: false, stale: false };
const serviceNames = ['教务系统', '青春科大', '图书馆', '校园邮箱', '课程评教', '校园网络', '心理咨询', '校园地图'];
function fixture(path, method) {
  if (path === '/campus/services') return { items: serviceNames.map((name, index) => ({ name, url: `https://www.ustc.edu.cn/synthetic-ui-${index}`, description: '合成入口说明，用于检查详情收起和展开。', category: index % 2 ? '生活服务' : '教务学习', featured: index < 4, priority: index + 1 })), categories: ['教务学习', '生活服务'], source: { ...source, kind: 'curated_config' } };
  if (path === '/campus/activities') return { items: [
    { id:'a1', title:'秋日校园音乐会（合成）', category:'单次项目', module:'m', location:'东区 · 学生活动中心', start_time:'2026-11-08T19:00:00+08:00', end_time:'2026-11-08T21:00:00+08:00', deadline:'2026-11-08T12:00:00+08:00', description:'合成活动详情。用于检查手机抽屉、时间地点与报名截止展示。', url:'https://young.ustc.edu.cn/' },
    { id:'a2', title:'人工智能与未来科学跨学科沙龙（合成）', category:'系列项目', module:'z', location:'西区 · 图书馆报告厅', start_time:'2026-11-09T14:00:00+08:00', end_time:'2026-11-09T16:00:00+08:00', registration_deadline:'2026-11-08T18:00:00+08:00', description:'合成活动详情，保留完整介绍。', url:'https://young.ustc.edu.cn/' },
    { id:'a3', title:'校园志愿服务（合成）', category:'单次项目', module:'d', location:'地点待确认', start_time:null, url:'https://young.ustc.edu.cn/' }
  ], complete:true, total:3, schema_version:1, scope:'account', owner:{student_id:session.principal.id}, fetched_at:time, source: { ...source, kind:'young_live' }, limitations:['所有展示数据均为合成验收数据。'] };
  if (path.startsWith('/campus/activities/')) return {item: fixture('/campus/activities', 'GET').items.find(item => item.id === path.split('/').pop()), owner:{student_id:session.principal.id}, stale:false};
  if (path.startsWith('/campus/tools')) return { items:[], categories:[], unread_count:0, namespace:'synthetic', source };
  let value = apiFixture(path, method);
  if (path === '/academic/young') value = { profile:{total_hours:20,modules:[]}, labels:[], pending_activities:[], sections:Object.fromEntries(['profile','labels','pending_activities'].map(key=>[key,{status:'ok',complete:true,fetched_at:time}])), limitations:[] };
  if (path === '/academic/schedule' && value) value = { ...value, courses:[...value.courses, {
    course_code:'SYN-LAB', course_name:'模拟与数字电路实验（合成）',teacher:'演示教师',credits:2,semester:'2026-2027-1',
    meetings:[{meeting_id:'lab-sat',weekday:6,day:'周六',week_numbers:[8,9,10],weeks:'第8–10周',periods:[6,7,8,9],period_label:'第6–9节',start_time:'14:00',end_time:'17:35',location:'合成实验室 A101',raw:'合成周末实验'},
    {meeting_id:'lab-sun',weekday:7,day:'周日',week_numbers:[9],weeks:'第9周',periods:[1,2],period_label:'第1–2节',start_time:'07:50',end_time:'09:25',location:'合成实验室 B202',raw:'合成周日补课'}]
  }] };
  if (value && path.startsWith('/academic/')) return { ...value, schema_version:1, grade_contract_version:2, scope:'account', owner:{student_id:session.principal.id}, fetched_at:time, source:{...source,kind:path.endsWith('/young')?'young_live':path.endsWith('/program')?'personal':'real'} };
  return value;
}

const server = await createServer({root, server:{host:'127.0.0.1',port:5229,strictPort:true}, plugins:[{
  name:'synthetic-mobile-acceptance',
  configureServer(server) {
    server.middlewares.use((req,res,next)=>{
      const url = new URL(req.url,'http://127.0.0.1:5229');
      if(url.pathname === '/__preview') {
        const width = [320,360,390,430,700].includes(Number(url.searchParams.get('width'))) ? Number(url.searchParams.get('width')) : 390;
        res.setHeader('Content-Type','text/html; charset=utf-8');
        res.end(`<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>小蛙实际前端 · 合成数据验收</title><style>body{margin:0;background:#e8e7e2;font:14px system-ui;color:#444;display:grid;justify-content:center;gap:14px;padding:18px}header{text-align:center}iframe{border:1px solid #d0cfc7;border-radius:24px;background:#fff;width:${width}px;height:820px;box-shadow:0 16px 50px #0002}a{color:#3c6953}</style><header>小蛙助手 · 合成验收数据<br><small>${width}px · <a href="/__preview?width=320">320</a> / <a href="/__preview?width=390">390</a> / <a href="/__preview?width=430">430</a></small></header><iframe title="手机应用" src="/academic"></iframe></html>`);
        return;
      }
      if(!url.pathname.startsWith('/api/')) return next();
      res.setHeader('Cache-Control','no-store');
      const path=url.pathname.replace(/^\/api\/v1/,'');
      if(path === '/chat/runs/synthetic-run/events') { res.setHeader('Content-Type','text/event-stream');res.end(events);return; }
      const value=fixture(path,req.method);
      res.setHeader('Content-Type','application/json; charset=utf-8');
      if(value === undefined) { res.statusCode=404;res.end(JSON.stringify({error:{code:'FIXTURE_NOT_FOUND',message:'合成验收接口未定义'}})); }
      else res.end(JSON.stringify(value));
    });
  }
}]});
await server.listen();
console.log('Synthetic UI acceptance: http://127.0.0.1:5229/__preview');
