"""Public questions only; never persist credentials or fetched source content."""
import json, time, httpx
API='https://xn--fiqy8y78zk5k.com/api/v1'
with httpx.Client(base_url=API, headers={'Origin':'https://localhost'}, timeout=90) as c:
    token=None
    try:
        r=c.post('/auth/mobile/bootstrap',json={});r.raise_for_status()
        token=r.json()['access_token'];c.headers['Authorization']='Bearer '+token
        for question,mode in [('早上好','auto'),('中国科学技术大学图书馆的官方网站是什么？','local'),('中国科学技术大学图书馆的官方网站是什么？','web')]:
            started=time.monotonic();r=c.post('/chat/runs',json={'question':question,'mode':mode});r.raise_for_status();run=r.json()
            final=None;found=[];stages=[]
            with c.stream('GET','/chat/runs/'+run['run_id']+'/events') as response:
                response.raise_for_status()
                for line in response.iter_lines():
                    if not line.startswith('data:'):continue
                    event=json.loads(line[5:].strip())
                    if event['type']=='stage.changed':stages.append(event['data'].get('stage'))
                    if event['type']=='source.found':found.append(event['data'])
                    if event['type']=='answer.completed':final=event['data']
                    if event['type']=='run.failed':raise RuntimeError('run failed')
            assert final is not None
            sources=final.get('sources',[])
            excerpts=[s for s in sources if s.get('excerpt')]
            assert all(isinstance(s['excerpt'],str) and len(s['excerpt'])<=800 for s in excerpts)
            if question=='早上好':
                assert final['diagnostics']['completion_reason']=='conversation_complete'
                assert final['diagnostics']['web_attempted'] is False
                assert not sources
            print(json.dumps({'question':question,'mode':mode,'run_id':run['run_id'],'elapsed_ms':round((time.monotonic()-started)*1000,2),'stages':stages,'source_count':len(sources),'readable_source_count':len(excerpts),'excerpt_kinds':sorted({s.get('excerpt_kind','') for s in excerpts}),'stream_readable_count':sum(bool(s.get('excerpt')) for s in found),'claim_scopes':sorted({v.get('verification_scope','legacy') for v in final.get('claims',[])}),'terminal_reason':final.get('terminal_reason')},ensure_ascii=False),flush=True)
    finally:
        if token:
            c.post('/auth/logout',json={}).raise_for_status()
            assert c.get('/auth/session').status_code==401
            print('temporary token revoked: 401',flush=True)
