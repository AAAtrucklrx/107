import hashlib, json, os, subprocess, tarfile, time, urllib.request
from pathlib import Path
from datetime import datetime, timezone
stage=Path('/tmp/xiaowo-qa-release-20261117')
root=Path('/opt/xiaowo')
manifest=json.loads((stage/'manifest.json').read_text())
sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
for row in manifest:
    rel=row['path']; src=stage/rel; dst=root/rel
    assert sha(src)==row['sha256'], 'incoming hash mismatch: '+rel
    assert (sha(dst) if dst.exists() else None)==row['previous_sha256'], 'production drift: '+rel
    compile(src.read_bytes(),rel,'exec')
stamp=datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
backup=Path('/var/backups/xiaowa-source')/('qa-unified-'+stamp)
subprocess.run(['sudo','-n','mkdir','-m','700',str(backup)],check=True)
# Parent backup directory is root-only; run backup and rollback under sudo.
(backup/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
with tarfile.open(backup/'previous.tar.gz','w:gz') as archive:
    for row in manifest:
        if row['previous_sha256'] is not None:archive.add(root/row['path'],arcname=row['path'])
rollback='''import json,subprocess,tarfile,hashlib
from pathlib import Path
backup=Path(__file__).resolve().parent
root=Path('/opt/xiaowo')
rows=json.loads((backup/'manifest.json').read_text())
with tarfile.open(backup/'previous.tar.gz','r:gz') as archive:archive.extractall(root,filter='data')
for row in rows:
    p=root/row['path']
    if row['previous_sha256'] is None:p.unlink(missing_ok=True)
    else:assert hashlib.sha256(p.read_bytes()).hexdigest()==row['previous_sha256'],row['path']
subprocess.run(['sudo','-n','systemctl','restart','xiaowo-web'],check=True)
print('Original source restored; verify /api/v1/health/live and ready before closing rollback.')
'''
(backup/'rollback.py').write_text(rollback)
report={'backup':str(backup),'files':manifest,'backup_sha256':sha(backup/'previous.tar.gz'),'started_utc':stamp}
print(json.dumps({'backup':str(backup),'backup_sha256':report['backup_sha256']}),flush=True)
try:
    for row in manifest:
        dest=root/row['path']; temp=dest.with_suffix(dest.suffix+'.qa-release')
        temp.write_bytes((stage/row['path']).read_bytes()); temp.chmod(0o644); os.chown(temp, root.stat().st_uid, root.stat().st_gid); os.replace(temp,dest)
        assert sha(dest)==row['sha256'],row['path']
    subprocess.run(['sudo','-n','-u','ubuntu',str(root/'.venv/bin/python'),'-c','from agents.qa.unified import run_agent; from xiaowo_web.main import app'],cwd=root,check=True,stdout=subprocess.DEVNULL)
    subprocess.run(['sudo','-n','systemctl','restart','xiaowo-web'],check=True)
    for attempt in range(30):
        try:
            health={}
            for name in ('live','ready'):
                with urllib.request.urlopen('http://127.0.0.1:8000/api/v1/health/'+name,timeout=10) as response:
                    assert response.status==200
                    health[name]=json.load(response)
            break
        except Exception:
            if attempt==29:raise
            time.sleep(2)
    report.update(health=health,completed_utc=datetime.now(timezone.utc).isoformat(),status='deployed')
except Exception:
    subprocess.run([str(root/'.venv/bin/python'),str(backup/'rollback.py')],cwd=root,check=True)
    report['status']='rolled_back'
    (stage/'deployment.json').write_text(json.dumps(report,indent=2)+'\n')
    raise
(backup/'deployment.json').write_text(json.dumps(report,indent=2)+'\n')
(stage/'deployment.json').write_text(json.dumps(report,indent=2)+'\n')
print(json.dumps({'status':report['status'],'backup':str(backup),'verified_files':len(manifest),'health':health},ensure_ascii=False),flush=True)
