import {useState} from 'react';
import {Database,HardDrive,Trash2,ShieldCheck} from 'lucide-react';
import {apiMutation} from '../lib/api';
import {useSession} from '../session/SessionProvider';
import {usePersonalData} from './PersonalDataProvider';
type Action='local'|'server'|'history'|'preferences'|'devices';
const descriptions:Record<Action,{name:string;detail:string}>={
 local:{name:'清除本机个人缓存',detail:'删除这台设备保存的课表、成绩、培养方案和青春科大数据，保留登录。'},
 server:{name:'删除服务器个人缓存',detail:'删除服务器的学业短期缓存，同时清除本机副本；下次刷新会重新从学校读取。不删除你创建的日程。'},
 history:{name:'删除全部聊天记录',detail:'删除该账号在服务器的聊天记录与关联回答事件；受限备份按独立期限淘汰。'},
 preferences:{name:'清除活动偏好',detail:'删除你在服务器保存的活动偏好。'},
 devices:{name:'退出所有设备',detail:'撤销所有设备登录，包括当前设备；其他设备联网后生效。不会删除聊天历史。'},
};
export function DataManagement(){
 const {session,mobile,offline,logout}=useSession();const {state,store}=usePersonalData();
 const [confirm,setConfirm]=useState<Action|null>(null),[busy,setBusy]=useState(false),[notice,setNotice]=useState('');
 if(!session?.principal.authenticated||session.principal.auth_mode!=='cas')return null;
 const entries=Object.values(state.resources).filter(e=>e?.data);const bytes=new TextEncoder().encode(JSON.stringify(state.resources)).length;
 const run=async(action:Action)=>{
  setBusy(true);setNotice('');
  try{
   if(action==='local'||action==='server')await store?.clearLocal();
   if(action==='server')await apiMutation('/data/cache',session.csrf_token,{method:'DELETE'});
   if(action==='preferences')await apiMutation('/data/preferences',session.csrf_token,{method:'DELETE'});
   if(action==='history'){window.dispatchEvent(new Event('xiaowa:history-deleting'));await apiMutation('/conversations',session.csrf_token,{method:'DELETE'});}
   if(action==='devices'){await apiMutation('/auth/mobile/revoke-all','',{method:'POST',body:'{}'});await logout();}
   setConfirm(null);setNotice(action==='local'?'本机个人缓存已清除。':'操作已完成。');
  }catch(reason){setNotice(reason instanceof Error?reason.message:'操作未完成，请重试。');}finally{setBusy(false);}
 };
 return <section className="profile-settings" aria-labelledby="personal-data-management"><h2 id="personal-data-management">数据与设备</h2>
  <p className="profile-data-note">{entries.length} 项个人数据 · 约 {Math.ceil(bytes/1024)} KB{mobile?' · 已加密保存在本机':' · 当前页面内存'}。学校连接过期不影响查看已保存的数据。</p>
  {(['local','server','history','preferences',...(mobile&&session.session_version===2?['devices']:[])] as Action[]).map(action=><button type="button" key={action} disabled={busy||(offline&&action!=='local')} onClick={()=>{setConfirm(action);setNotice('');}}>{action==='local'?<HardDrive size={20}/>:action==='devices'?<ShieldCheck size={20}/>:action==='server'?<Database size={20}/>:<Trash2 size={20}/>}<span>{descriptions[action].name}</span></button>)}
  {confirm&&<div className="profile-data-confirm" role="group" aria-label="确认数据操作"><p>{descriptions[confirm].detail}</p><button type="button" disabled={busy} onClick={()=>void run(confirm)}>{busy?'正在处理…':'确认操作'}</button><button type="button" disabled={busy} onClick={()=>setConfirm(null)}>取消</button></div>}
  {notice&&<p role="status" className="profile-data-note">{notice}</p>}
 </section>;
}
