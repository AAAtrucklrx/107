#!/usr/bin/env python3
"""Probe standard IDN and raw UTF-8 Host headers against the public website."""
import argparse
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import subprocess
import sys
import tempfile

parser = argparse.ArgumentParser()
parser.add_argument('--manifest', required=True, type=Path)
parser.add_argument('--report', required=True, type=Path)
args = parser.parse_args()
manifest = json.loads(args.manifest.read_text())
expected = manifest['files']['index.html']['sha256']
checks = []
with tempfile.TemporaryDirectory() as scratch:
    body = Path(scratch) / 'body'
    for prefix in ('', 'www.'):
        ascii_host = prefix + 'xn--fiqy8y78zk5k.com'
        for host in (ascii_host, prefix + '中科奶蛙.com'):
            for protocol, port in (('http', 80), ('https', 443)):
                result = subprocess.run([
                    'curl', '--noproxy', '*', '--silent', '--show-error',
                    '--connect-timeout', '5', '--max-time', '15',
                    '--resolve', f'{ascii_host}:{port}:150.158.32.37',
                    '-H', 'Host: ' + host, '-o', str(body),
                    '-w', '%{http_code}\n%{redirect_url}',
                    f'{protocol}://{ascii_host}/',
                ], capture_output=True, text=True)
                output = result.stdout.split('\n', 1)
                status = int(output[0]) if output[0].isdigit() else 0
                digest = hashlib.sha256(body.read_bytes()).hexdigest() if result.returncode == 0 else None
                passed = result.returncode == 0 and (
                    (protocol == 'https' and status == 200 and digest == expected)
                    or (protocol == 'http' and status == 308 and output[1] == 'https://xn--fiqy8y78zk5k.com/')
                )
                checks.append({'protocol': protocol, 'host': host, 'status': status,
                               'sha256': digest, 'passed': passed, 'error': result.stderr.strip()})
report = {'checked_at': datetime.now(timezone.utc).isoformat(),
          'release_id': manifest['release_id'],
          'tls_verification': 'enabled; ASCII SNI and certificate names are unchanged',
          'checks': checks, 'passed': all(item['passed'] for item in checks)}
args.report.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
print(json.dumps(report, ensure_ascii=False, indent=2))
sys.exit(0 if report['passed'] else 1)
