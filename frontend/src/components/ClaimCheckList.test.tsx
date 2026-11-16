import {render,screen} from '@testing-library/react';
import {expect,test} from 'vitest';
import {ClaimCheckList} from './ClaimCheckList';

test('single source attribution is a reference, not independently confirmed',()=>{
 render(<ClaimCheckList claims={[{claim_id:'c1',kind:'factual',text:'公开参考说明',status:'attributed',verification_scope:'claim',evidence:[]}]} />);
 expect(screen.getByText('单一来源参考')).toBeInTheDocument();
 expect(screen.queryByText('已核实')).not.toBeInTheDocument();
});

test('unknown answer status does not masquerade as confirmed or repeat the answer',()=>{
 render(<ClaimCheckList claims={[{claim_id:'c1',kind:'factual',text:'生成的完整答案',status:'generated',evidence:[]}]} />);
 expect(screen.getByText(/未提供可逐项核验的原文依据/)).toBeInTheDocument();
 expect(screen.queryByText('生成的完整答案')).not.toBeInTheDocument();
 expect(screen.queryByText('已核实')).not.toBeInTheDocument();
});
