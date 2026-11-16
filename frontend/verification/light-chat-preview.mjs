// Local-only UI verification. Synthetic responses never enter the production build.
import { createServer } from 'vite';
import { apiFixture, fixtureDate } from './fixtures.mjs';

const rows = Array.from({length: 24}, (_, i) => [
  `SYN${i + 1}`, ['图论与组合数学', '人工智能基础与应用', '算法设计与分析'][i % 3] + (i > 2 ? ` · 合成${i + 1}` : ''),
  `合成教师${i + 1}`, '3', '周二第3–4节，第1–16周', '合成教学楼 3A102',
  '合成推荐依据：关注课程的先修要求与考核安排，具体信息在这里按需阅读。'.repeat(4),
]);
const table = {title: '选课建议', source_tool: 'recommend_courses', columns: ['课程码', '课程', '教师', '学分', '时间', '地点', '推荐依据'], rows, source_label: '合成验收数据', range_label: '2026 秋季', row_questions: rows.map(row => `点评${row[1]}`)};
const runs = new Map();
const api = {
  name: 'synthetic-light-results',
  configureServer(server) {
    server.middlewares.use(async (req, res, next) => {
      const url = new URL(req.url, 'http://127.0.0.1');
      if (url.pathname === '/__preview') {
        const width = Math.max(320, Math.min(1440, Number(url.searchParams.get('width')) || 390));
        res.setHeader('Content-Type', 'text/html; charset=utf-8');
        res.end(`<!doctype html><html lang="zh"><meta name="viewport" content="width=device-width, initial-scale=1"><title>小蛙 · 轻量问答预览（合成数据）</title><style>body{margin:0;background:#e9e8e2;display:grid;place-items:center;height:100vh}iframe{border:0;width:min(100vw,${width}px);height:min(100vh,844px);background:#fff;box-shadow:0 0 0 1px #dcdad1}</style><iframe title="小蛙手机预览" src="/chat"></iframe></html>`);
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
          : '可以先了解**图论与组合数学**和**人工智能基础与应用**。\n\n两门课的关注点不同，结合你的先修基础选择；其余课程和具体安排放在下方，按需查看即可。';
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
const server = await createServer({plugins:[api],server:{host:'127.0.0.1',port:5211,strictPort:true}});
await server.listen();
console.log('Synthetic preview: http://127.0.0.1:5211/__preview?width=390');
