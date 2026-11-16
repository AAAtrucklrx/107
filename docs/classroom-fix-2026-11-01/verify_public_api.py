"""Exercise HTTPS and anonymous auto-mode SSE; token stays in memory and is revoked."""
import json
from pathlib import Path
import httpx

base = 'https://150.158.32.37/api/v1'
report = {'health': {}, 'checks': []}
with httpx.Client(base_url=base, timeout=180, headers={'Origin': 'https://localhost'}) as client:
    for name in ['live', 'ready']:
        response = client.get('/health/' + name)
        report['health'][name] = {'http_status': response.status_code, 'body': response.json()}
    response = client.post('/auth/mobile/bootstrap', json={})
    response.raise_for_status()
    client.headers['Authorization'] = 'Bearer ' + response.json()['access_token']
    try:
        question = '二教、三教、五教2026-11-01全天有哪些空教室？'
        response = client.post('/chat/runs', json={'question': question, 'mode': 'auto', 'conversation_id': None})
        response.raise_for_status()
        run = response.json()
        stages, tables, answer, terminal = [], [], '', None
        with client.stream('GET', run['events_url'], headers={'Accept': 'text/event-stream'}) as events:
            events.raise_for_status()
            for line in events.iter_lines():
                if not line.startswith('data:'):
                    continue
                event = json.loads(line[5:])
                data = event.get('data') or {}
                if event['type'] == 'stage.changed':
                    stages.append(data.get('message', ''))
                if event['type'] == 'data.table':
                    tables.append({'title': data.get('title'), 'rows': len(data.get('rows') or [])})
                if event['type'] == 'answer.delta':
                    answer += data.get('delta', '')
                if event['type'] == 'answer.segment' and data.get('markdown'):
                    answer = data['markdown']
                if event['type'] == 'answer.completed':
                    answer = data.get('markdown') or answer
                    terminal = event['type']
                if event['type'] in {'run.failed', 'run.cancelled'}:
                    terminal = event['type']
        checks = {
            'terminal': terminal, 'stages': stages, 'tables': tables,
            'mentions_all_buildings': all(b in answer for b in ['二教', '三教', '五教']),
            'explains_network_restriction': '校外访问' in answer,
            'provides_official_link': 'https://catalog.ustc.edu.cn/query/classroom' in answer,
            'no_fake_zero_rooms': not any(s in answer for s in ['有 0 间', '未找到该时段整段无占用', '均被占用']),
            'no_search_replacement': not any(s in stage for stage in stages for s in ['联网搜索', '联网核实', 'web_search']),
            'answer': answer,
        }
        report['checks'].append(checks)
    finally:
        report['logout_status'] = client.post('/auth/logout', json={}).status_code
        report['revoked_session_status'] = client.get('/auth/session').status_code
        client.headers.pop('Authorization', None)
Path(__file__).with_name('public-api-verification.json').write_text(json.dumps(report, ensure_ascii=False, indent=2))
print(json.dumps(report, ensure_ascii=False, indent=2))
assert report['health']['live']['http_status'] == 200
assert report['logout_status'] == 200 and report['revoked_session_status'] == 401
assert checks['terminal'] == 'answer.completed'
assert all(checks[key] for key in ['mentions_all_buildings', 'explains_network_restriction', 'provides_official_link', 'no_fake_zero_rooms', 'no_search_replacement'])
