import './network-guard.mjs';
// Delete known stores only on this dedicated origin, without reading their data.
await Promise.all(['xiaowo-browser-history','xiaowa-appearance'].map(name=>new Promise((resolve,reject)=>{
  const request=indexedDB.deleteDatabase(name);
  request.onsuccess=resolve;request.onerror=()=>reject(request.error);
  request.onblocked=()=>reject(new Error('请关闭同一演示地址的旧标签后刷新，以隔离聊天记录。'));
})));
// Replace only the isolated origin's visual preference, never read a profile.
const { wallpaperStore } = await import('/src/appearance/wallpaperStore.ts');
await wallpaperStore({mode:'cloud'});
await import('/src/main.tsx');
