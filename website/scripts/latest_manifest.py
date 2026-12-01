"""Validate the public update manifest shared by the packager and verifier."""
from datetime import datetime
import re

ORIGIN = 'https://xn--fiqy8y78zk5k.com'
LATEST_PATH = 'downloads/latest.json'


def validate_latest(latest):
    if not isinstance(latest, dict):
        raise ValueError('Update manifest must be a JSON object')
    version = latest.get('versionName')
    if not isinstance(version, str) or not re.fullmatch(r'[0-9]+\.[0-9]+\.[0-9]+', version):
        raise ValueError('Invalid update version name')
    file_name = f'xiaowa-{version}-release.apk'
    if latest.get('fileName') != file_name or latest.get('apkUrl') != f'{ORIGIN}/downloads/{file_name}':
        raise ValueError('Invalid official APK address')
    for key in ('versionCode', 'size'):
        if type(latest.get(key)) is not int or latest[key] <= 0:
            raise ValueError(f'Invalid update {key}')
    digest = latest.get('sha256')
    if not isinstance(digest, str) or not re.fullmatch(r'[a-f0-9]{64}', digest):
        raise ValueError('Invalid APK SHA-256')
    timestamp = latest.get('publishedAt')
    if not isinstance(timestamp, str) or not re.fullmatch(
            r'[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]+)?(?:Z|[+-][0-9]{2}:[0-9]{2})', timestamp):
        raise ValueError('Missing ISO 8601 publication timestamp')
    datetime.fromisoformat(timestamp)
    notes = latest.get('releaseNotes')
    if not isinstance(notes, list) or any(not isinstance(note, str) or not note.strip() for note in notes):
        raise ValueError('Invalid update notes')
    return latest


def latest_from_resources(apk):
    return validate_latest({
        'versionName': apk['version'], 'versionCode': apk['versionCode'], 'fileName': apk['fileName'],
        'apkUrl': apk['publicUrl'], 'sha256': apk['sha256'], 'size': apk['bytes'],
        'publishedAt': apk['publishedAt'], 'releaseNotes': apk['releaseNotes'],
    })
