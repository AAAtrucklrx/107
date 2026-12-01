import type { SessionPayload } from '../../../frontend/src/types';
import { canMigrateApiBase, credentialOwner } from './api-identity';
export interface SecureTokenBridge {
  get(): Promise<{ value: string | null; record?: string | null }>;
  set(options: { value?: string; record?: string; expectedRevision?: string | null }): Promise<void>;
  remove(): Promise<void>;
}
export interface TokenBundle {
  session_version: 2; access_token: string; refresh_token: string; expires_at: number; expires_in: number;
  refresh_expires_at: number; refresh_idle_expires_at: number; offline_expires_at: number; session: SessionPayload;
}
export interface PendingRequest { kind: 'refresh' | 'upgrade'; request_id: string }
export interface CredentialRecord extends TokenBundle {
  schema_version: 2; revision: string; api_base: string; owner: string; pending_request?: PendingRequest;
}
interface LegacyPending { schema_version: 1; access_token: string; revision: string; pending_request: PendingRequest }
const TOKEN=/^[A-Za-z0-9_-]{43}$/;
function descriptor(session: SessionPayload): SessionPayload {
  const p=session?.principal; const id=p?.id;
  if(session?.session_version!==2 || !p.authenticated || p.auth_mode!=='cas' || !id || !/^[A-Z0-9_-]{4,32}$/.test(id) || p.profile?.id!==id || (session.jw_identity?.student_id && session.jw_identity.student_id!==id)) throw new Error('账号信息无法验证，请重新登录。');
  const text=(s:unknown)=>typeof s==='string'?s.slice(0,200):'';
  const connection=(value:unknown)=>{
    const v=value as {status?:unknown;checked_at?:unknown}|undefined;
    return {status:(['connected','reconnect_required','unknown'].includes(String(v?.status))?v?.status:'unknown') as 'connected'|'reconnect_required'|'unknown',checked_at:typeof v?.checked_at==='number'?v.checked_at:null};
  };
  return {session_version:2,principal:{id,auth_mode:'cas',authenticated:true,is_admin:!!p.is_admin,review_namespace:p.review_namespace==='production'?'production':null,profile:{id,name:text(p.profile.name),major:text(p.profile.major),grade:text(p.profile.grade),profile_source:text(p.profile.profile_source),logged_in:true}},capabilities:{public_chat:true,server_history:!!session.capabilities?.server_history,personal_academic:!!session.capabilities?.personal_academic,knowledge_review:!!session.capabilities?.knowledge_review,production_publish:!!session.capabilities?.production_publish},csrf_token:'',jw_session:!!session.jw_session,jw_identity:{student_id:id,name:text(session.jw_identity?.name||p.profile.name),college:text(session.jw_identity?.college),major:text(session.jw_identity?.major||p.profile.major),grade:text(session.jw_identity?.grade||p.profile.grade)},connections:{jw:connection(session.connections?.jw),young:connection(session.connections?.young)}};
}
/** A single Keystore record is the only persistence destination, including rotation recovery. */
export class MobileTokenStore {
  value:string|null=null;
  record:CredentialRecord|null=null;
  refreshAccess?:()=>Promise<boolean>;
  private legacy:LegacyPending|null=null;
  private revision=0;
  private writes:Promise<unknown>=Promise.resolve();
  constructor(private readonly native:SecureTokenBridge){}
  private enqueue<T>(fn:()=>Promise<T>):Promise<T>{const next=this.writes.then(fn,fn);this.writes=next.catch(()=>{});return next;}
  async restore(apiBase?:string):Promise<string|null>{
    const revision=this.revision;
    return this.enqueue(async()=>{
      if(revision!==this.revision)return null;
      this.value=null;this.record=null;this.legacy=null;
      // Storage availability is not credential validity. A transient read/write failure
      // must leave the durable pair and pending rotation available for the next retry.
      let saved:Awaited<ReturnType<SecureTokenBridge['get']>>;
      try{saved=await this.native.get();}catch{throw new Error('安全登录状态暂时无法读取，请重试。');}
      if(revision!==this.revision)return null;
      let restored:CredentialRecord|null=null,legacy:LegacyPending|null=null,value:string|null=null;
      try {
        if(saved.record){
          const row=JSON.parse(saved.record) as CredentialRecord|LegacyPending;
          if(!TOKEN.test(row.access_token))throw new Error('INVALID');
          if(row.schema_version===2){
            if(!TOKEN.test(row.refresh_token)|| (apiBase && row.api_base!==apiBase && !canMigrateApiBase(row.api_base,apiBase)) || row.owner!==await credentialOwner(row.api_base,descriptor(row.session).principal.id!))throw new Error('INVALID');
            if(revision!==this.revision)return null;
            restored={...row,session:descriptor(row.session)};
          } else if(row.schema_version===1 && row.pending_request?.kind==='upgrade')legacy=row;
          else throw new Error('INVALID');
          value=row.access_token;
        } else {
          if(saved.value&&!TOKEN.test(saved.value))throw new Error('INVALID');
          value=saved.value;
        }
      }catch{
        if(revision!==this.revision)return null;
        await this.native.remove();throw new Error('安全凭据无法恢复，请重新登录。');
      }
      if(restored && apiBase && restored.api_base!==apiBase){
        const migrated={...restored,api_base:apiBase,revision:crypto.randomUUID()};
        try{await this.native.set({record:JSON.stringify(migrated),expectedRevision:restored.revision});}
        catch{throw new Error('安全登录状态暂时无法更新，请重试；原登录凭据仍保留。');}
        restored=migrated;
      }
      if(revision!==this.revision)return null;
      this.record=restored;this.legacy=legacy;this.value=value;
      return value;
    });
  }
  async authenticateBundle(bundle:TokenBundle,apiBase:string,current:()=>boolean=()=>true,preservePreviousOnCancel=false):Promise<boolean>{
    const session=descriptor(bundle.session); const now=Date.now()/1000;
    if(!TOKEN.test(bundle.access_token)||!TOKEN.test(bundle.refresh_token)||![bundle.expires_at,bundle.refresh_expires_at,bundle.refresh_idle_expires_at,bundle.offline_expires_at].every(v=>Number.isFinite(v)&&v>now)||bundle.offline_expires_at>bundle.refresh_expires_at)throw new Error('登录凭据格式无效，请重试。');
    const revision=this.revision; const previousRecord=this.record; const previous=this.record?.revision??this.legacy?.revision??null;
    const record:CredentialRecord={schema_version:2,session_version:2,access_token:bundle.access_token,refresh_token:bundle.refresh_token,expires_in:bundle.expires_in,expires_at:bundle.expires_at,refresh_expires_at:bundle.refresh_expires_at,refresh_idle_expires_at:bundle.refresh_idle_expires_at,offline_expires_at:bundle.offline_expires_at,session,api_base:apiBase,owner:await credentialOwner(apiBase,session.principal.id!),revision:crypto.randomUUID()};
    return this.enqueue(async()=>{
      if(revision!==this.revision||!current())return false;
      // Do not delete the old durable pending request after a failed rotation write.
      await this.native.set({record:JSON.stringify(record),expectedRevision:previous});
      if(revision!==this.revision||!current()){
        // Opting out while a same-owner school exchange is being persisted must
        // roll back only that exchange. Logout's revision still wins and clears it.
        if(preservePreviousOnCancel && revision===this.revision && previousRecord && this.record===previousRecord && previousRecord.owner===record.owner){
          try{await this.native.set({record:JSON.stringify(previousRecord),expectedRevision:record.revision});}
          catch{await this.native.remove();throw new Error('安全登录状态恢复失败，请重新检查连接。');}
        }else await this.native.remove();
        return false;
      }
      this.value=record.access_token;this.record=record;this.legacy=null;return true;
    });
  }
  async updateSession(session:SessionPayload):Promise<void>{
    const record=this.record;if(!record)return;
    const clean=descriptor(session);if(clean.principal.id!==record.session.principal.id)throw new Error('账号身份不一致。');
    const revision=this.revision;
    await this.enqueue(async()=>{
      if(revision!==this.revision||this.record!==record)return;
      const next={...record,session:clean,revision:crypto.randomUUID()};
      await this.native.set({record:JSON.stringify(next),expectedRevision:record.revision});
      if(revision!==this.revision)return;this.record=next;
    });
  }
  async beginRotation(kind:'refresh'|'upgrade'):Promise<PendingRequest>{
    const revision=this.revision;
    return this.enqueue(async()=>{
      const previous=this.record??this.legacy;
      if(!this.value||revision!==this.revision)throw new Error('登录状态已更新。');
      if(previous?.pending_request?.kind===kind)return previous.pending_request;
      const pending_request={kind,request_id:crypto.randomUUID()};
      const next=previous?{...previous,pending_request,revision:crypto.randomUUID()}:{schema_version:1 as const,access_token:this.value,pending_request,revision:crypto.randomUUID()};
      await this.native.set({record:JSON.stringify(next),expectedRevision:previous?.revision??null});
      if(revision!==this.revision)throw new Error('登录状态已更新。');
      if(next.schema_version===2)this.record=next;else this.legacy=next;
      return pending_request;
    });
  }
  async authenticate(value:string,current:()=>boolean=()=>true):Promise<boolean>{
    if(!TOKEN.test(value))throw new Error('登录凭据格式无效，请重试。');const revision=this.revision;
    return this.enqueue(async()=>{if(revision!==this.revision||!current())return false;
      try{await this.native.set({value});}catch{this.value=null;await this.native.remove();throw new Error('安全凭据保存失败，请重试登录。');}
      if(revision!==this.revision||!current()){await this.native.remove();return false;}
      this.value=value;this.record=null;this.legacy=null;return true;
    });
  }
  async anonymous(value:string,current:()=>boolean=()=>true):Promise<boolean>{if(!TOKEN.test(value))throw new Error('匿名凭据格式无效，请重试。');const clearing=this.clear();const revision=this.revision;await clearing;if(revision!==this.revision||!current())return false;this.value=value;return true;}
  clear():Promise<void>{this.revision++;this.value=null;this.record=null;this.legacy=null;return this.enqueue(()=>this.native.remove());}
}
