// Keep the actual Young UI intact. Its CAS gate receives a fixture identity only
// inside this isolated preview; no production cache, credential or request is used.
import { PersonalDataProvider } from '/src/data/PersonalDataProvider.tsx';
import { YoungCard as OriginalYoungCard, YoungActivityNotes as OriginalNotes } from 'demo-original-young';
import { identity, young } from './fixtures.mjs';
const snapshot={account:'local-synthetic-preview',studentId:identity.id,resources:{young:{data:young,fetchedAt:young.fetched_at,loading:false,stale:false}},refreshAllowed:false,youngRefreshAllowed:true};
const store={getSnapshot:()=>snapshot,subscribe:()=>()=>{},refresh:async()=>{}};
const demoSession=(session:any)=>({...session,jw_session:true,principal:{...session.principal,auth_mode:'cas'}});
export const canShowYoung=(session:any)=>session.principal.auth_mode==='demo';
export function YoungCard({session}:any){return <PersonalDataProvider store={store as any}><OriginalYoungCard session={demoSession(session)} /></PersonalDataProvider>;}
export function YoungActivityNotes({session}:any){return <PersonalDataProvider store={store as any}><OriginalNotes session={demoSession(session)} /></PersonalDataProvider>;}
