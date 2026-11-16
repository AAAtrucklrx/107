"""Read-only server verification; only aggregate classroom results leave memory."""
import json
import sqlite3
import sys
import time
from pathlib import Path

ROOT = Path('/opt/xiaowo')
sys.path.insert(0, str(ROOT))
from dotenv import load_dotenv
load_dotenv(ROOT / '.env')
from xiaowo_web.settings import WebSettings
from xiaowo_web.auth.mobile import MobileAuth
from services.jw_session import client_from_verified_payload, set_client, reset_client
from tools.course_tools import find_empty_room

settings = WebSettings.from_env()
auth = MobileAuth(settings)
if len(sys.argv) != 2:
    raise SystemExit('Pass the explicitly authorized diagnostic principal as the only argument')
principal_id = sys.argv[1]
payload = None
with sqlite3.connect(settings.mobile_auth_db_path.as_uri() + '?mode=ro', uri=True) as connection:
    connection.row_factory = sqlite3.Row
    for row in connection.execute(
        'SELECT * FROM mobile_devices WHERE owner_hash=? AND revoked=0 AND absolute_expires_at>? AND idle_expires_at>?',
        (auth._owner_hash(principal_id), time.time(), time.time()),
    ):
        candidate = auth._device_payload(row)
        if candidate and candidate.get('principal_id') == principal_id:
            payload = candidate
            break
if not payload:
    raise SystemExit('AUTHORIZED_DIAGNOSTIC_SESSION_UNAVAILABLE')

token = set_client(client_from_verified_payload(payload))
checks = []
try:
    for building, total, count, full, afternoon in [
        ('二教', 54, 54, 28, 41), ('三教', 72, 72, 55, 63), ('五教', 35, 34, 11, 21),
    ]:
        for time_desc, expected in [
            ('2026-11-01全天', (count, full)),
            ('2026-11-01下午', (afternoon, afternoon)),
        ]:
            result = find_empty_room.invoke({'building': building, 'time_desc': time_desc})
            checks.append({
                'building': building, 'input': time_desc,
                **{key: result.get(key) for key in [
                    'source', 'outcome', 'date', 'mode', 'period_start', 'period_end',
                    'count', 'displayed_count', 'fully_free_count', 'total_rooms',
                    'unknown_count', 'ignored_notice_count', 'error_code',
                ]},
                'matches_official_snapshot': (
                    result.get('source') == 'real' and result.get('total_rooms') == total
                    and (result.get('count'), result.get('fully_free_count')) == expected
                    and result.get('displayed_count') == len(result.get('empty_rooms', []))
                ),
                'all_intervals_present': all(row.get('free_intervals') for row in result.get('empty_rooms', [])),
            })
finally:
    reset_client(token)
print(json.dumps({'authorized_account_only': True, 'checks': checks}, ensure_ascii=False, indent=2))
if not all(check['matches_official_snapshot'] and check['all_intervals_present'] for check in checks):
    raise SystemExit(1)
