import { createApp } from './src/app.js';
import { createSearch } from './src/search.js';
import { fetchPage } from './src/fetch.js';

const port=Number(process.env.PORT || 11300);
if(!Number.isInteger(port)||port<1024||port>65535) throw new Error('Invalid sidecar port');
const app=createApp({search:createSearch({apiKey:process.env.DEEPSEEK_API_KEY || '',model:process.env.DEEPSEEK_MODEL || 'deepseek-v4-flash',timeoutMs:45000}),fetchPage});
app.server.listen(port,'127.0.0.1',()=>{
  console.info('xiaowa-web-sidecar listening on loopback');
  app.warmup().then(h=>console.info(JSON.stringify({event:'warmup',searchReady:h.search.ready,fetchReady:h.fetch.ready})));
});
const probeTimer=setInterval(()=>{if(!app.health().fetch.ready)void app.warmup();},60000);
probeTimer.unref();
let stopping=false;
function stop(){if(stopping)return;stopping=true;clearInterval(probeTimer);app.abort();app.server.close(()=>process.exit(0));setTimeout(()=>{app.server.closeAllConnections();process.exit(1);},10000).unref();}
process.on('SIGTERM',stop);process.on('SIGINT',stop);
