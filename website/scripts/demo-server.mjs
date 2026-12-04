import {createRequire} from 'node:module';
import {dirname,resolve} from 'node:path';
import {fileURLToPath,pathToFileURL} from 'node:url';
import {config,session,overview,program,courses,grades,schedule,services,activities,young,toolsDirectory,source,views,stamp,chatFixture} from '../demo-preview/fixtures.mjs';
const website=resolve(dirname(fileURLToPath(import.meta.url)),'..');
const frontend=resolve(website,'../frontend');
const preview=resolve(website,'demo-preview');
export const policy="default-src 'self'; connect-src 'self'; img-src 'self' data: blob:; font-src 'self' data:; media-src 'self' blob:; style-src 'self' 'unsafe-inline'; script-src 'self' 'unsafe-inline'; worker-src 'none'; object-src 'none'; frame-src 'none'; base-uri 'none'; form-action 'none'";
const loopback = value=>value==='127.0.0.1'||value==='::1'||value==='::ffff:127.0.0.1'||value==='localhost'||value==='[::1]';
const api={ '/config/public':config,'/auth/session':session,'/conversations':{items:[]},'/academic/overview':overview,'/academic/program':program,'/academic/courses':{courses,grades,source,limitations:['课程与成绩为独立虚构示例。']},'/academic/schedule':schedule,'/academic/young':young,'/campus/services':services,'/campus/activities':activities,'/campus/tools':toolsDirectory,'/campus/tools/applications/mine':{items:[],unread_count:0,namespace:'demo'},'/campus/tools/notifications':{items:[],namespace:'demo'} };
const escaped=value=>String(value).replace(/[&<>"']/g,c=>({'&':'&amp;','<':'&lt;','>':'&gt;','"':'&quot;',"'":'&#39;'}[c]));
function directory(){return `<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>隔离合成数据预览</title><style>body{font:16px system-ui;max-width:960px;margin:40px auto;padding:0 20px;line-height:1.6}li{margin:12px 0}small{display:block;color:#555}code{background:#eee}</style><h1>合成演示数据 · 22 个视图</h1><p>本地原 App 界面。所有身份、课程、成绩、五育、兴趣和活动均为独立虚构。仅回环服务，无业务代理；外部连接与服务入口已禁用。</p><p>用浏览器设备视口 390 × 844（或同等手机比例）。所有交互通过原页面按钮完成，截图保留“演示数据”标识。</p><ol>${views.map(v=>`<li><a href="${escaped(v.url)}">${escaped(v.id)}</a><small>${escaped(v.steps)}${v.id.startsWith('chat-')?' · '+escaped(chatFixture(v.id).question):''}</small></li>`).join('')}</ol></html>`;}
export function demoMiddleware(){return (req,res,next)=>{
  let url;try{url=new URL(req.url,'http://127.0.0.1');}catch{res.statusCode=400;return res.end();}
  let host;try{host=new URL(`http://${req.headers.host}`).hostname;}catch{host='';}
  res.setHeader('Content-Security-Policy',policy);res.setHeader('Cache-Control','no-store');res.setHeader('X-Content-Type-Options','nosniff');
  const send=(status,data,type='application/json; charset=utf-8')=>{res.statusCode=status;res.setHeader('Content-Type',type);res.end(req.method==='HEAD'?'':typeof data==='string'?data:JSON.stringify(data));};
  if(!loopback(host)||!loopback(req.socket.remoteAddress))return send(403,{error:{code:'LOCAL_ONLY'}});
  if(url.pathname==='/__demo/blocked')return send(403,{error:{code:'DEMO_ONLY',message:'演示入口禁止连接真实服务。'}});
  if(url.pathname==='/__demo/catalog')return send(200,{syntheticOnly:true,views});
  if(url.pathname==='/__demo/'||url.pathname==='/__demo')return send(200,directory(),'text/html; charset=utf-8');
  if(!url.pathname.startsWith('/api/'))return next();
  const path=url.pathname.replace(/^\/api\/v1/,'');
  if(req.method==='POST'&&path==='/chat/runs'){
    const view=views.some(v=>v.id===url.searchParams.get('demoView'))?url.searchParams.get('demoView'):'chat-current';
    return send(200,{run_id:`demo-${view}`,conversation_id:null,requested_mode:'auto',effective_mode:'auto',events_url:`/chat/runs/demo-${view}/events`});
  }
  if(!['GET','HEAD'].includes(req.method))return send(405,{error:{code:'DEMO_ONLY',message:'演示预览不保存修改。'}});
  const events=/^\/chat\/runs\/demo-([a-z-]+)\/events$/.exec(path);
  if(events){const {answer,structured,sources,truncated=false,terminal_reason='completed'}=chatFixture(events[1]);return send(200,[{type:'answer.segment',data:{markdown:answer}},{type:'answer.completed',data:{answer_id:`demo-${events[1]}`,answer,structured,sources,claims:[],limitations:['演示数据：所有个人内容均为独立虚构。'],truncated,terminal_reason}}].map((event,i)=>`data: ${JSON.stringify({id:i+1,run_id:`demo-${events[1]}`,at:stamp,...event})}\n\n`).join(''),'text/event-stream; charset=utf-8');}
  if(path.startsWith('/campus/activities/')){const item=activities.items.find(a=>a.id===decodeURIComponent(path.split('/').pop()));return item?send(200,{item,source}):send(404,{error:{code:'DEMO_ONLY'}});}
  if(Object.hasOwn(api,path)){
    let data=api[path];
    if(path==='/campus/services'){const category=url.searchParams.get('category');const q=url.searchParams.get('q')||'';data={...services,items:services.items.filter(s=>(!category||s.category===category)&&(!q||`${s.name} ${s.description}`.includes(q)))};}
    return send(200,data);
  }
  return send(404,{error:{code:'DEMO_ONLY',message:'未定义的演示 API，禁止转发。'}});
};}
export async function startDemoServer({port=5198}={}){
  process.chdir(frontend);
  const require=createRequire(resolve(frontend,'package.json'));
  const {createServer}=await import(pathToFileURL(require.resolve('vite')));
  const {default:react}=await import(pathToFileURL(require.resolve('@vitejs/plugin-react')));
  const youngOriginal=resolve(frontend,'src/data/YoungCard.tsx');
  const server=await createServer({root:frontend,configFile:false,envDir:false,envPrefix:'DEMO_UNUSED_',cacheDir:resolve(preview,'.vite-cache'),plugins:[{
    name:'isolated-demo',enforce:'pre',
    configureServer(vite){vite.middlewares.use(demoMiddleware());},
    resolveId(id,importer){if(id==='demo-original-young')return youngOriginal+'?demoOriginal';if(id.endsWith('/YoungCard')||id.endsWith('/YoungCard.tsx')){if(importer!==resolve(preview,'YoungDemo.tsx'))return resolve(preview,'YoungDemo.tsx');}},
    transformIndexHtml(html){return html.replace('src="/src/main.tsx"',`src="/@fs/${resolve(preview,'bootstrap.mjs')}"`);},
  },react()],server:{host:'127.0.0.1',port,strictPort:true,hmr:false,proxy:{},fs:{strict:true,allow:[frontend,preview,resolve(frontend,'../mobile/src')]},cors:false},logLevel:'warn'});
  await server.listen();return server;
}
if(process.argv[1]&&fileURLToPath(import.meta.url)===resolve(process.argv[1])){
 const server=await startDemoServer();console.log('DEMO_READY http://127.0.0.1:5198/__demo/');
 for(const signal of ['SIGINT','SIGTERM'])process.on(signal,async()=>{await server.close();process.exit(0);});
}
