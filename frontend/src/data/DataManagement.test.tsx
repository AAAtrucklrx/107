import {render,screen,waitFor} from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import {beforeEach,expect,test,vi} from 'vitest';
const model=vi.hoisted(()=>({offline:false,clear:vi.fn(async()=>{}),logout:vi.fn(async()=>{}),mutation:vi.fn(async()=>({deleted:1}))}));
vi.mock('../session/SessionProvider',()=>({useSession:()=>({session:{principal:{authenticated:true,auth_mode:'cas'},session_version:2,csrf_token:'csrf'},mobile:true,offline:model.offline,logout:model.logout})}));
vi.mock('./PersonalDataProvider',()=>({usePersonalData:()=>({state:{resources:{}},store:{clearLocal:model.clear}})}));
vi.mock('../lib/api',()=>({apiMutation:model.mutation}));
import {DataManagement} from './DataManagement';
beforeEach(()=>{model.offline=false;model.clear.mockClear();model.logout.mockClear();model.mutation.mockClear();});
test('local removal needs deliberate confirmation and keeps login without calling server',async()=>{
 render(<DataManagement/>);await userEvent.click(screen.getByRole('button',{name:'清除本机个人缓存'}));expect(model.clear).not.toHaveBeenCalled();
 await userEvent.click(screen.getByRole('button',{name:'确认操作'}));await waitFor(()=>expect(model.clear).toHaveBeenCalledOnce());expect(model.mutation).not.toHaveBeenCalled();expect(model.logout).not.toHaveBeenCalled();
});
test('server resource deletion clears the device copy and calls only scoped cache API',async()=>{
 render(<DataManagement/>);await userEvent.click(screen.getByRole('button',{name:'删除服务器个人缓存'}));await userEvent.click(screen.getByRole('button',{name:'确认操作'}));
 await waitFor(()=>expect(model.mutation).toHaveBeenCalledWith('/data/cache','csrf',{method:'DELETE'}));expect(model.clear).toHaveBeenCalledOnce();expect(model.logout).not.toHaveBeenCalled();
});
test('offline deletion remains available locally but remote actions are disabled',()=>{
 model.offline=true;render(<DataManagement/>);expect(screen.getByRole('button',{name:'清除本机个人缓存'})).toBeEnabled();expect(screen.getByRole('button',{name:'删除服务器个人缓存'})).toBeDisabled();expect(screen.getByRole('button',{name:'退出所有设备'})).toBeDisabled();
});
