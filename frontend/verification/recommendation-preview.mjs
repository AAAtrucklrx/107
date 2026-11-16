// Local-only UI verification. Synthetic responses never enter the production build.
import { createServer } from 'vite';
import { apiFixture, fixtureDate } from './fixtures.mjs';

const rows = ['合成艺术赏析', '合成音乐欣赏', '合成文化导论', '合成美术史', '合成哲学导论'].map((name, i) => [name, '合成教师' + (i+1), '作业评价较少，符合轻松需求；艺术文化方向', '作业较少 · 28 条评价', '历史评论提及课程论文；考勤暂无明确证据', '9.2分·30条', '难度较低；给分较好；先修暂无明确证据', '其他教师 · 8.5分 · 12条评价', '历史评课；本学期开课及学分认定需核验', '2030春 · 合成教师：“期末论文”', 'https://icourse.club/course/101/']);
const table = {title:'发现适合你的课',source_tool:'recommend_courses',columns:['课程','教师','适合原因','作业负担','考核与考勤','评分·样本','难度与给分','其他班级','开课状态','证据摘录','评课来源'],rows,source_label:'合成验收数据',range_label:'全校公开评课范围',row_questions:rows.map(row=>`点评${row[0]}`)};
const runs = new Map();
const api = {
  name: 'synthetic-light-results',
  configureServer(server) {
    server.middlewares.use(async (req, res, next) => {
      const url = new URL(req.url, 'http://127.0.0.1');
      if (url.pathname === '/__preview') {
        const width = Math.max(320, Math.min(1440, Number(url.searchParams.get('width')) || 390));
        res.setHeader('Content-Type', 'text/html; charset=utf-8');
        res.end(`<!doctype html><html lang="zh"><meta name="viewport" content="width=device-width, initial-scale=1"><title>小蛙 · 课程发现预览（合成数据）</title><style>body{margin:0;background:#e9e8e2;display:grid;place-items:center;height:100vh}iframe{border:0;width:min(100vw,${width}px);height:min(100vh,844px);background:#fff;box-shadow:0 0 0 1px #dcdad1}</style><iframe title="小蛙手机预览" src="/chat"></iframe></html>`);
        return;
      }
      if (!url.pathname.startsWith('/api/')) return next();
      const path = url.pathname.replace('/api/v1', '');
      if (path === '/chat/runs' && req.method === 'POST') {
        let raw = ''; for await (const chunk of req) raw += chunk;
        const question = JSON.parse(raw).question || '';
        const id = String(runs.size + 1);
        const markdownOnly = question.includes('表格');
        const answer = markdownOnly
          ? '这里是一份课程对比，完整信息可点开查看。\n\n| 课程 | 学分 | 教师 | 上课时间 |\n| --- | --- | --- | --- |\n' + rows.map(row => `| ${row[1]} | ${row[3]} | ${row[2]} | ${row[4]} |`).join('\n')
          : '可以先看**合成艺术赏析**和**合成音乐欣赏**，历史评价中的作业负担较低。\n\n考核和教师差异可点开卡片查看；本学期开课情况仍需核实。';
        const events = [...(markdownOnly ? [] : [{type:'data.table', data:table}]), {type:'answer.completed', data:{markdown:answer, sources:[], claims:[], structured:markdownOnly ? [] : [table], terminal_reason:'local_answer'}}];
        runs.set(id, events.map((event,index) => `data: ${JSON.stringify({...event,id:index + 1,run_id:id,at:fixtureDate})}\n\n`).join(''));
        res.setHeader('Content-Type', 'application/json');
        res.end(JSON.stringify({run_id:id,conversation_id:null,requested_mode:'auto',effective_mode:'auto',events_url:`/chat/runs/${id}/events`})); return;
      }
      const match = /^\/chat\/runs\/(\d+)\/events$/.exec(path);
      if (match) { res.setHeader('Content-Type','text/event-stream'); res.end(runs.get(match[1]) || ''); return; }
      const value = apiFixture(path, req.method);
      res.setHeader('Content-Type','application/json');
      if (value !== undefined) res.end(JSON.stringify(value));
      else { res.statusCode = 404; res.end(JSON.stringify({error:{code:'SYNTHETIC_ONLY',message:'Preview fixture unavailable'}})); }
    });
  },
};
const server = await createServer({plugins:[api],server:{host:'127.0.0.1',port:5212,strictPort:true}});
await server.listen();
console.log('Synthetic preview: http://127.0.0.1:5212/__preview?width=390');
