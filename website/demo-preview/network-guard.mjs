// Executes before App imports. This preview owns a fresh, dedicated loopback origin.
const origin = location.origin;
const view = new URL(location.href).searchParams.get('demoView') || 'pet-companion';
const nativeFetch = window.fetch.bind(window);
const blocked = [];
function localURL(input) {
  const url = new URL(input instanceof Request ? input.url : String(input), origin);
  if (url.origin !== origin || !['http:','https:'].includes(url.protocol)) {
    blocked.push(url.origin); throw new TypeError('仅允许本地合成演示请求');
  }
  if (url.pathname.startsWith('/api/')) url.searchParams.set('demoView',view);
  return url;
}
window.fetch = (input,init) => {
  try { const url=localURL(input); return nativeFetch(input instanceof Request ? new Request(url,input) : url,init); }
  catch(error) { return Promise.reject(error); }
};
const nativeOpen=XMLHttpRequest.prototype.open;
XMLHttpRequest.prototype.open=function(method,url,...rest){return nativeOpen.call(this,method,localURL(url).href,...rest);};
const NativeEventSource=window.EventSource;
window.EventSource=class extends NativeEventSource { constructor(url,options){super(localURL(url),options);} };
const NativeWebSocket=window.WebSocket;
window.WebSocket=class extends NativeWebSocket { constructor(url,protocols){const u=new URL(url,origin);if(u.host!==location.host||!['ws:','wss:'].includes(u.protocol))throw new TypeError('远程连接已禁用');super(u,protocols);} };
window.open=(url)=>{ if(url) { try {localURL(url);} catch {return null;} } return null; };
if(navigator.sendBeacon) navigator.sendBeacon=(url,data)=>{try{localURL(url);}catch{return false;}return false;};
if(navigator.serviceWorker) navigator.serviceWorker.register=()=>Promise.reject(new Error('演示预览禁止 Service Worker'));
document.addEventListener('click',event=>{
  const link=event.target instanceof Element ? event.target.closest('a[href]') : null;
  if(link) { try {localURL(link.href);}catch{event.preventDefault();event.stopImmediatePropagation();} }
},true);
document.addEventListener('submit',event=>{ const form=event.target;if(form instanceof HTMLFormElement && form.action && new URL(form.action,origin).origin!==origin){event.preventDefault();event.stopImmediatePropagation();}},true);
Object.defineProperty(window,'__demoSafety',{value:Object.freeze({syntheticOnly:true,view,blocked}),writable:false});
// Clear only this newly allocated preview origin; never inspect prior values.
localStorage.clear();sessionStorage.clear();
localStorage.setItem('xiaowo-theme','dark');
localStorage.setItem('xiaowa-visual-style','frog');
localStorage.setItem('xiaowa.pet.preferences.v1',JSON.stringify({sound:false,reducedMotion:true,hidden:false,gradeReaction:false}));
// Fixed, invented reference time keeps the synthetic timetable reproducible.
const RealDate=Date;const now=RealDate.parse('2026-11-18T10:00:00+08:00');
window.Date=class extends RealDate { constructor(...args){super(...(args.length?args:[now]));}static now(){return now;} };
