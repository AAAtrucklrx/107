#!/usr/bin/env python3
"""Verify public website assets, real APK bytes, and one anonymous API/SSE request."""
import argparse
import hashlib
import json
from pathlib import Path
import time
import httpx
from latest_manifest import LATEST_PATH, ORIGIN, validate_latest

parser=argparse.ArgumentParser()
parser.add_argument('--manifest',required=True,type=Path)
parser.add_argument('--report',required=True,type=Path)
parser.add_argument('--static-only',action='store_true',help='Verify files and API health without creating an API session')
args=parser.parse_args()
manifest=json.loads(args.manifest.read_text())
root=Path(__file__).resolve().parents[1]
catalog=json.loads((root / 'content/screenshots.json').read_text())
first_image=catalog['items'][0]['image']
assert first_image.startswith('demo-v2/'),'Expected the current synthetic screenshot catalog'
origin=ORIGIN
expected_latest=validate_latest(manifest['latest'])
apk='/downloads/'+expected_latest['fileName']
report={'site':origin,'release_id':manifest['release_id'],'checks':[]}
with httpx.Client(base_url=origin,trust_env=False,timeout=httpx.Timeout(60,connect=15)) as client:
    check_names=['index.html','privacy.html','assets/'+first_image,'assets/fonts/misans.css']
    check_names += [name for name in manifest['files'] if name.startswith('assets/index-')]
    check_names += [LATEST_PATH, apk[1:]]
    for name in check_names:
        path='/' if name=='index.html' else '/'+name
        response=client.get(path)
        assert response.status_code == 200,(path,response.status_code)
        actual={'bytes':len(response.content),'sha256':hashlib.sha256(response.content).hexdigest()}
        assert actual==manifest['files'][name],name
        if name == LATEST_PATH:
            assert response.headers['content-type'].split(';', 1)[0] == 'application/json'
            assert 'no-store' in response.headers.get('cache-control', '').lower()
            latest=validate_latest(response.json())
            assert latest == expected_latest, 'Public version metadata differs from the release'
            report['latest']=latest
        if name == apk[1:]:
            assert actual == {'bytes':latest['size'],'sha256':latest['sha256']}, 'Public APK differs from latest.json'
        report['checks'].append({'path':path,'status':response.status_code,**actual})
    response=client.get('http://xn--fiqy8y78zk5k.com/')
    assert response.status_code==308 and response.headers['location']==origin+'/'
    report['http_redirect']=dict(status=response.status_code,location=response.headers['location'])
    response=client.get('https://www.xn--fiqy8y78zk5k.com/')
    assert response.status_code==200 and hashlib.sha256(response.content).hexdigest()==manifest['files']['index.html']['sha256']
    report['www_https']='passed'
    response=client.head(apk)
    assert response.status_code==200 and response.headers['content-type']=='application/vnd.android.package-archive'
    assert int(response.headers['content-length'])==manifest['files'][apk[1:]]['bytes']
    assert 'attachment' in response.headers['content-disposition']
    response=client.get(apk,headers={'Range':'bytes=0-31'})
    assert response.status_code==206 and len(response.content)==32
    report['apk_headers_and_range']='passed'
    withdrawn_paths=['/assets/phone/','/assets/phone/not-present.webp']
    withdrawn_paths += ['/assets/phone/'+item['id']+'.webp' for item in catalog['items']]
    for path in withdrawn_paths:
        response=client.get(path)
        assert response.status_code==410,(path,response.status_code)
        report['checks'].append({'path':path,'status':410})
    for path in ('/__local-downloads/status','/assets/not-present.webp','/downloads/not-present.apk','/api/v1/__website_probe_not_found__'):
        response=client.get(path)
        assert response.status_code==404,(path,response.status_code)
        report['checks'].append({'path':path,'status':404})
    for endpoint in ('live','ready'):
        response=client.get('/api/v1/health/'+endpoint);response.raise_for_status()
        report[endpoint]=response.json()
    if not args.static_only:
        client.headers['Origin']='https://localhost'
        response=client.post('/api/v1/auth/mobile/bootstrap',json={});response.raise_for_status()
        client.headers['Authorization']='Bearer '+response.json()['access_token']
        try:
            started=time.monotonic()
            response=client.post('/api/v1/chat/runs',json={'question':'你好，请用一句话打个招呼。','mode':'auto'});response.raise_for_status()
            run=response.json();url=run['events_url']
            if not url.startswith('/api/v1/'):url='/api/v1'+url
            terminal=None
            with client.stream('GET',url) as stream:
                stream.raise_for_status()
                for line in stream.iter_lines():
                    if not line.startswith('data: '):continue
                    event=json.loads(line[6:])
                    if event['type'] in {'answer.completed','run.failed','run.cancelled'}:
                        terminal=event;break
            assert terminal and terminal['type']=='answer.completed'
            report['api_chat']={'run_id':run['run_id'],'terminal':terminal['type'],'seconds':round(time.monotonic()-started,2),'answer':terminal.get('data',{}).get('markdown','')}
        finally:
            report['logout_status']=client.post('/api/v1/auth/logout',json={}).status_code
            report['revoked_status']=client.get('/api/v1/auth/session').status_code
            assert report['logout_status']==200 and report['revoked_status']==401
args.report.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n')
summary={'public_checks':len(report['checks']),'apk_sha256':manifest['files'][apk[1:]]['sha256']}
summary.update({key:report[key] for key in ('api_chat','logout_status','revoked_status') if key in report})
print(json.dumps(summary,ensure_ascii=False))
