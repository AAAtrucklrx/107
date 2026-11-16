"""Public smoke only. Credentials remain in memory and are revoked in finally."""
import json,time,httpx
API='https://xn--fiqy8y78zk5k.com/api/v1'
with httpx.Client(base_url=API,headers={'Origin':'https://localhost'},timeout=60) as c:
    token=None
    try:
        r=c.post('/auth/mobile/bootstrap',json={});r.raise_for_status()
        token=r.json()['access_token'];c.headers['Authorization']='Bearer '+token
        for question in ['早上好','晚上好','你能帮我做什么']:
            t=time.monotonic();r=c.post('/chat/runs',json={'question':question,'mode':'auto'});r.raise_for_status();run=r.json()
            final=None;stages=[]
            with c.stream('GET','/chat/runs/'+run['run_id']+'/events') as response:
                response.raise_for_status()
                for line in response.iter_lines():
                    if not line.startswith('data:'):continue
                    event=json.loads(line[5:].strip())
                    if event['type']=='stage.changed':stages.append(event['data'].get('stage'))
                    if event['type']=='answer.completed':final=event['data']
                    if event['type']=='run.failed':raise RuntimeError('run failed')
            assert final is not None
            d=final['diagnostics']
            assert d['web_attempted'] is False and d['completion_reason']=='conversation_complete'
            assert d['source_count']==0 and 'web_search' not in stages
            print(json.dumps({'question':question,'run_id':run['run_id'],'wall_ms':round((time.monotonic()-t)*1000,2),'diagnostics':d},ensure_ascii=False),flush=True)
    finally:
        if token:
            c.post('/auth/logout',json={}).raise_for_status()
            assert c.get('/auth/session').status_code==401
            print('temporary token revoked: 401',flush=True)
