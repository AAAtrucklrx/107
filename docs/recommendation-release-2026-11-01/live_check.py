"""Exercise production public chat with an ephemeral anonymous mobile token."""
import hashlib
import json
from pathlib import Path
import time
import httpx

base = 'https://150.158.32.37'
report = {}
with httpx.Client(base_url=base, timeout=httpx.Timeout(180, connect=15), headers={'Origin':'https://localhost'}) as client:
    for endpoint in ['live','ready']:
        response = client.get('/api/v1/health/' + endpoint)
        response.raise_for_status()
        report[endpoint] = response.json()
    response = client.post('/api/v1/auth/mobile/bootstrap', json={})
    response.raise_for_status()
    client.headers['Authorization'] = 'Bearer ' + response.json()['access_token']
    report['cases'] = []
    try:
        for case, question in [('clarify','推荐几门课'), ('arts','推荐轻松的艺术类课程'),
                               ('negative_general','不要通识课，推荐几门轻松课'),
                               ('attendance','推荐通识课，必须不点名')]:
            started = time.monotonic()
            response = client.post('/api/v1/chat/runs', json={'question':question,'mode':'auto'})
            response.raise_for_status()
            run = response.json()
            url = run['events_url']
            if not url.startswith('/api/v1/'): url = '/api/v1' + url
            events = []
            with client.stream('GET', url) as stream:
                stream.raise_for_status()
                for line in stream.iter_lines():
                    if line.startswith('data: '): events.append(json.loads(line[6:]))
            terminal = next((event for event in reversed(events) if event['type'] in ['answer.completed','run.failed']), {})
            data = terminal.get('data', {})
            answer = data.get('markdown','')
            tables = data.get('structured') or [e['data'] for e in events if e['type']=='data.table']
            entry = {'case':case, 'run_id':run['run_id'], 'question':question, 'terminal':terminal.get('type'),
                     'took_seconds':round(time.monotonic()-started,2), 'answer':answer,
                     'markdown_table':'| ---' in answer, 'terminal_reason':data.get('terminal_reason'),
                     'tables':[{'title':t.get('title'),'source_tool':t.get('source_tool'),'columns':t.get('columns'),
                                'rows':t.get('rows')} for t in tables],
                     'stages':[e['data'] for e in events if e['type']=='stage.changed']}
            report['cases'].append(entry)
            print(json.dumps({key:entry[key] for key in ['case','terminal','took_seconds','markdown_table']},ensure_ascii=False),flush=True)
            assert terminal.get('type') == 'answer.completed', case
            if case == 'clarify':
                assert not tables and ('？' in answer or '?' in answer) and len(answer)<200, answer
            else:
                assert any(t.get('source_tool')=='recommend_courses' and len(t.get('rows',[]))>0 for t in tables), case
                assert not entry['markdown_table'], case
                assert len(answer) <= 500, 'DISCOVERY_TOO_LONG: ' + case
                assert all(noise not in answer for noise in ['艺术实践','必修模块','32 学时','门数限制']), 'UNRELATED_POLICY: ' + case
    finally:
        report['ready_after_questions'] = client.get('/api/v1/health/ready').json()
        response = client.post('/api/v1/auth/logout', json={})
        report['logout_status'] = response.status_code
        report['revoked_status'] = client.get('/api/v1/auth/session').status_code
        web = client.get('/')
        report['web_index_matches'] = hashlib.sha256(web.content).hexdigest() == hashlib.sha256(Path('frontend/dist/index.html').read_bytes()).hexdigest()
        Path('docs/recommendation-release-2026-11-01/live-public.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
