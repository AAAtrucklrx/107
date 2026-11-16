import { useState } from "react";
import { Info, LogIn, ShieldCheck, X } from "lucide-react";
import { apiMutation } from "../lib/api";
import { Brand } from "./Brand";
import { useOptionalSession } from "../session/SessionProvider";
import type { PublicConfig } from "../types";
/** The normal browser cannot import a school session; use a native login surface. */
export function LoginPage({ busy, error, onClose }: { config: PublicConfig; busy: boolean; error?: string|null; onDemoLogin:()=>void; onClose:()=>void }) {
 const [notice,setNotice]=useState(false);const context=useOptionalSession();const managing=!!context?.session?.jw_session;const [disconnecting,setDisconnecting]=useState(false);const [failure,setFailure]=useState("");
 const disconnect=async()=>{if(!context?.session)return;setDisconnecting(true);setFailure("");try{await apiMutation("/auth/sso_cookie",context.session.csrf_token,{method:"DELETE"});await context.reload();}catch(e){setFailure(e instanceof Error?e.message:"未能断开，请重试。");}finally{setDisconnecting(false);}};
 const bridge=(window as unknown as {xiaowoDesktop?:{loginJw?:()=>void}}).xiaowoDesktop;
 return <div className="login-page" role="dialog" aria-modal="true" aria-label={managing?"管理学校连接":"登录小蛙助手"}><div className="login-page__card">
  <header className="login-page__head"><Brand/><button type="button" className="login-page__close" onClick={onClose} aria-label="返回小蛙助手"><X size={18}/></button></header>
  <h1 className="login-page__title">{managing?"管理教务连接":"连接你的校园"}</h1><p className="login-page__lead">连接自己的课表、成绩与培养方案。</p>
  {(error||failure)&&<p className="login-page__error" role="alert">{error||failure}</p>}
  <section className="login-page__option"><h2 className="login-page__option-title">中国科学技术大学 · 统一身份认证</h2>
   <button type="button" className="login-page__primary" disabled={busy} onClick={()=>{if(bridge?.loginJw)bridge.loginJw();else setNotice(true);}}><LogIn size={18}/>{bridge?.loginJw?"用学校账号登录":"如何连接学校账号"}</button>
   <p className="login-page__note"><ShieldCheck size={14}/>请在小蛙助手 App 或桌面客户端完成学校登录。密码与短信验证仅在学校页面完成。</p>
   {notice&&<p className="login-page__notice" role="status"><Info size={14}/>普通浏览器暂不支持连接学校账号。请打开已安装的小蛙助手 App 或桌面客户端，选择“用学校账号登录”。</p>}
  </section>
  {managing&&<button type="button" className="login-page__ghost" disabled={disconnecting} onClick={()=>void disconnect()}>断开教务连接</button>}
  <button type="button" className="login-page__ghost" onClick={onClose}>{managing?"返回小蛙助手":"先匿名体验"}</button>
 </div></div>;
}
