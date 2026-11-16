"""Run as root after deploy.py: redirect legacy web pages, preserve APK API.

The original IP vhost is already in domain-20261105T144732Z.tar.gcm.
No certificate or API upstream setting changes.
"""
from pathlib import Path
import subprocess

path = Path('/etc/nginx/sites-available/xiaowo-https')
old = path.read_text()
assert old.count('location / {') == 1 and 'location /api/' not in old
assert 'server_name 150.158.32.37;' in old
new = old.replace('location / {', '''location / {
        return 307 https://xn--fiqy8y78zk5k.com$request_uri;
    }

    location /api/ {''', 1)
try:
    path.write_text(new)
    subprocess.run(['nginx', '-t'], check=True, timeout=15)
    subprocess.run(['systemctl', 'reload', 'nginx'], check=True, timeout=30)
except BaseException:
    path.write_text(old)
    subprocess.run(['nginx', '-t'], check=True, timeout=15)
    subprocess.run(['systemctl', 'reload', 'nginx'], check=True, timeout=30)
    raise
print('legacy_web_redirect_enabled_api_unchanged')
