import http from 'node:http';

// Never forward thrown messages, upstream response bodies, URLs, or queries.
const errors = {
  INVALID_REQUEST: [400, 'Invalid request.'], FORBIDDEN: [403, 'Local service access required.'],
  NOT_FOUND: [404, 'Route not found.'], METHOD_NOT_ALLOWED: [405, 'Method not allowed.'],
  REQUEST_TOO_LARGE: [413, 'Request body too large.'], UNSUPPORTED_MEDIA_TYPE: [415, 'JSON body required.'],
  BUSY: [429, 'Service is busy; retry later.'], CREDENTIAL_MISSING: [503, 'Search is not configured.'],
  WEB_PROVIDER_CREDENTIAL_MISSING: [503, 'Search is not configured.'],
  WEB_PROVIDER_ERROR: [502, 'Search provider did not return usable results.'],
  WEB_RESPONSE_TOO_LARGE: [413, 'Provider response exceeded the limit.'],
  WEB_TIMEOUT: [504, 'Operation timed out.'], WEB_ABORTED: [499, 'Operation cancelled.'],
  SSRF_BLOCKED: [403, 'Target address is not allowed.'], ROBOTS_DISALLOWED: [403, 'Target robots policy does not allow fetching.'],
  FETCH_FAILED: [502, 'Page could not be fetched.'], INTERNAL_ERROR: [500, 'Operation failed.'],
  WEB_INVALID_URL: [400, 'Invalid public URL.'], WEB_INVALID_ARGUMENT: [400, 'Invalid request limits.'],
  WEB_BLOCKED_URL: [403, 'Target address is not allowed.'], WEB_REDIRECT_BLOCKED: [403, 'Redirect is not allowed.'],
  WEB_UNSUPPORTED_CONTENT_TYPE: [415, 'Page content type is not supported.'], WEB_FETCH_TOO_LARGE: [413, 'Page exceeded the limit.'],
  WEB_FETCH_TIMEOUT: [504, 'Page fetch timed out.'], WEB_CONVERSION_FAILED: [502, 'Page conversion failed.'],
};
function fault(code) { const [statusCode, message]=errors[code] || errors.INTERNAL_ERROR; return Object.assign(new Error(message),{code,statusCode}); }
function send(res, status, data) {
  if(res.destroyed || res.writableEnded) return;
  res.writeHead(status, {'Content-Type':'application/json; charset=utf-8','Cache-Control':'no-store','X-Content-Type-Options':'nosniff'});
  res.end(JSON.stringify(data));
}
function readJson(req, signal) {
  if(!/^application\/json(?:\s*;|$)/i.test(req.headers['content-type'] || '')) return Promise.reject(fault('UNSUPPORTED_MEDIA_TYPE'));
  if(Number(req.headers['content-length'])>8192) { req.resume(); return Promise.reject(fault('REQUEST_TOO_LARGE')); }
  return new Promise((resolve,reject)=>{
    const chunks=[]; let length=0; let done=false;
    function finish(error,value) { if(done)return;done=true;clearTimeout(timer);signal.removeEventListener('abort',onAbort);req.removeListener('data',onData);req.removeListener('end',onEnd);req.removeListener('error',onError);error?reject(error):resolve(value); }
    function onAbort(){finish(fault('WEB_ABORTED'));}
    function onError(){finish(fault('INVALID_REQUEST'));}
    function onData(chunk){length+=chunk.length;if(length>8192){finish(fault('REQUEST_TOO_LARGE'));req.resume();}else chunks.push(chunk);}
    function onEnd(){try { finish(null,JSON.parse(Buffer.concat(chunks).toString('utf8'))); } catch { finish(fault('INVALID_REQUEST')); }}
    const timer=setTimeout(()=>{finish(fault('WEB_TIMEOUT'));req.resume();},3000);
    req.on('data',onData);req.on('end',onEnd);req.on('error',onError);signal.addEventListener('abort',onAbort,{once:true});
    if(signal.aborted)onAbort();
  });
}

export function createApp({search,fetchPage,searchTimeoutMs=45000,fetchTimeoutMs=20000,maxConcurrentSearch=2,maxConcurrentFetch=4}) {
  const lifetime=new AbortController();
  const states={search:{ready:false,lastSuccessAt:null,lastFailureAt:null,lastError:null},fetch:{ready:false,lastSuccessAt:null,lastFailureAt:null,lastError:null}};
  const active={search:0,fetch:0}; const limits={search:maxConcurrentSearch,fetch:maxConcurrentFetch};
  function health(){return {status:states.search.ready&&states.fetch.ready?'ok':'degraded',ready:states.search.ready&&states.fetch.ready,
    search:{...states.search,provider:'deepseek'},fetch:{...states.fetch,egress_protection:true,robots:true,allow_internal_urls:false,peer_ip_verification:true}};}
  async function run(kind,input,externalSignal) {
    if(active[kind]>=limits[kind]) throw fault('BUSY');
    active[kind]++;
    const controller=new AbortController();
    const signal=AbortSignal.any([controller.signal,lifetime.signal,...(externalSignal?[externalSignal]:[])]);
    const timer=setTimeout(()=>controller.abort(fault('WEB_TIMEOUT')),kind==='search'?searchTimeoutMs:fetchTimeoutMs);
    try {
      const result=await (kind==='search'?search:fetchPage)(input,{signal});
      const verified=kind==='search'?Array.isArray(result.results)&&result.provider==='deepseek':result.status===200&&result.robots_allowed===true&&result.peer_ip_verified===true&&result.untrusted===true&&!result.truncated;
      if(verified) { states[kind].ready=true;states[kind].lastSuccessAt=new Date().toISOString();states[kind].lastError=null; }
      return result;
    } catch(error) {
      if(controller.signal.aborted) error=fault('WEB_TIMEOUT');
      // Target-specific rejections do not imply that the service is unavailable.
      if(kind==='search' && !['INVALID_REQUEST','WEB_ABORTED'].includes(error?.code)) {
        states.search.lastError=errors[error?.code]?error.code:'WEB_PROVIDER_ERROR';
        states.search.lastFailureAt=new Date().toISOString();
        states.search.ready=false;
      }
      if(kind==='fetch' && !['INVALID_REQUEST','WEB_INVALID_URL','WEB_INVALID_ARGUMENT','WEB_ABORTED'].includes(error?.code)) {
        states.fetch.lastError=errors[error?.code]?error.code:'WEB_PROVIDER_ERROR';
        states.fetch.lastFailureAt=new Date().toISOString();
      }
      throw error;
    } finally {clearTimeout(timer);active[kind]--;}
  }
  const server=http.createServer({maxHeaderSize:8192,requestTimeout:5000,headersTimeout:5000},async(req,res)=>{
    const controller=new AbortController();
    const onClose=()=>{if(!res.writableEnded)controller.abort(fault('WEB_ABORTED'));};
    res.once('close',onClose);
    try {
      const host=req.headers.host || '';
      if(!/^(127\.0\.0\.1|localhost|\[::1\])(?::\d+)?$/.test(host) || req.headers.origin || req.headers['sec-fetch-site'])throw fault('FORBIDDEN');
      if(req.url==='/health'&&req.method==='GET'){send(res,200,health());return;}
      const kind=req.url==='/v1/search'?'search':req.url==='/v1/fetch'?'fetch':null;
      if(!kind)throw fault('NOT_FOUND');
      if(req.method!=='POST')throw fault('METHOD_NOT_ALLOWED');
      if(active[kind]>=limits[kind])throw fault('BUSY');
      const input=await readJson(req,controller.signal);
      const allowed=kind==='search'?['query','maxResults']:['url','maxBytes','timeoutMs'];
      if(!input || typeof input!=='object'||Array.isArray(input)||Object.keys(input).some(k=>!allowed.includes(k)))throw fault('INVALID_REQUEST');
      send(res,200,await run(kind,input,controller.signal));
    } catch(error) {
      const code=errors[error?.code]?error.code:'INTERNAL_ERROR';
      const [status,message]=errors[code];send(res,status,{error:{code,message}});
    } finally {res.removeListener('close',onClose);}
  });
  server.keepAliveTimeout=3000;server.maxRequestsPerSocket=100;server.maxConnections=64;
  let warmupPromise;let warming=false;
  const probePage={url:'https://www.teach.ustc.edu.cn/',maxBytes:2000000,timeoutMs:20000};
  function warmup(){
    if(warming)return warmupPromise;
    if(!warmupPromise) {
      warming=true;
      warmupPromise=Promise.allSettled([
        run('search',{query:'中国科学技术大学 教务处 官方网站',maxResults:1}),run('fetch',probePage),
      ]).then(()=>health()).finally(()=>{warming=false;});
    } else if(!states.fetch.ready && !lifetime.signal.aborted) {
      // Recover a transient boot-time network failure without another paid search.
      warming=true;
      warmupPromise=run('fetch',probePage).catch(()=>{}).then(()=>health()).finally(()=>{warming=false;});
    }
    return warmupPromise;
  }
  return {server,health,warmup,abort:()=>lifetime.abort(fault('WEB_ABORTED'))};
}
