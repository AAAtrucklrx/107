"""The migration is explicit, count-only by default and reentrant."""
import sqlite3
from pathlib import Path
import pytest
from database.db_manager import DatabaseManager
from scripts.migrate_personal_data import dry_run, migrate
from deploy.server.backup_personal import backup


def test_wal_snapshot_includes_committed_frames_and_roundtrips_in_memory(tmp_path):
    from scripts.migrate_personal_data import encrypted_backup
    from xiaowo_web.storage.cipher import FieldCipher
    import base64, gzip
    path = tmp_path / 'wal.db'
    with sqlite3.connect(path) as conn:
        conn.execute('PRAGMA journal_mode=WAL')
        conn.execute('PRAGMA wal_autocheckpoint=0')
        conn.execute('CREATE TABLE value(n INTEGER)')
        conn.execute('INSERT INTO value VALUES (37)')
        conn.commit()
        target = encrypted_backup(path, tmp_path / 'backups', 'synthetic-backup-key')
        raw = gzip.decompress(base64.b64decode(FieldCipher('synthetic-backup-key').open(target.read_text())))
        with sqlite3.connect(':memory:') as restored:
            restored.deserialize(raw)
            assert restored.execute('SELECT n FROM value').fetchone()[0] == 37
            assert restored.execute('PRAGMA integrity_check').fetchone()[0] == 'ok'


def test_corrupt_same_day_backup_is_not_reused_as_success(tmp_path):
    path = tmp_path / 'source.db'
    with sqlite3.connect(path) as conn:
        conn.execute('CREATE TABLE value(n INTEGER)')
    directory = tmp_path / 'backups'
    backup(path, directory, 'synthetic-key', now=1700000000)
    daily = next(directory.glob('daily-*'))
    daily.write_text('truncated')
    with pytest.raises(ValueError):
        backup(path, directory, 'synthetic-key', now=1700000010)


def test_backup_retention_expires_old_copies_after_long_downtime(tmp_path):
    path = tmp_path / 'source.db'
    with sqlite3.connect(path) as conn:
        conn.execute('CREATE TABLE value(n INTEGER)')
    directory = tmp_path / 'backups'
    backup(path, directory, 'synthetic-key', now=1700000000)
    result = backup(path, directory, 'synthetic-key', now=1700000000 + 40*86400)
    assert result['daily'] == result['weekly'] == 1


def test_backup_job_rejects_missing_required_database(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from deploy.server import backup_current
    settings = SimpleNamespace(app_db_path=tmp_path/'missing', review_db_path=tmp_path/'review',
        mobile_auth_db_path=tmp_path/'mobile', mobile_auth_enabled=True,
        data_key='data', session_secret='session', mobile_vault_key='mobile', session_vault_key='browser')
    monkeypatch.setattr(backup_current.WebSettings, 'from_env', lambda: settings)
    monkeypatch.setenv('XIAOWO_BACKUP_KEY', 'b'*32)
    with pytest.raises(FileNotFoundError):
        backup_current.main()


def test_busy_cleanup_never_marks_migration_complete_and_can_retry(tmp_path, monkeypatch):
    import scripts.migrate_personal_data as module
    path = tmp_path / 'source.db'
    db = DatabaseManager(path)
    db.init_schema()
    marker = 'MIGRATION-BUSY-PRIVATE-MARKER'
    db.execute('INSERT INTO student_grades(student_id,semester,course_name,credits,score,grade_point) VALUES(?,?,?,?,?,?)',
               ('SYNTH-A', 'old', marker, 2, 90, 4))
    db.close()
    with sqlite3.connect(path) as conn:
        conn.execute('PRAGMA journal_mode=WAL')
    original = module.encrypted_backup
    readers = []
    def snapshot_then_reader(*args, **kwargs):
        target = original(*args, **kwargs)
        reader = sqlite3.connect(path)
        reader.execute('BEGIN')
        reader.execute('SELECT COUNT(*) FROM student_grades').fetchone()
        readers.append(reader)
        return target
    monkeypatch.setattr(module, 'encrypted_backup', snapshot_then_reader)
    try:
        with pytest.raises(ValueError, match='busy'):
            migrate(path, data_key='data-key', backup_key='backup-key', backup_dir=tmp_path / 'backups', expire_legacy=True)
        assert dry_run(path)['version'] == 0
    finally:
        for reader in readers:
            reader.close()
    monkeypatch.setattr(module, 'encrypted_backup', original)
    assert migrate(path, data_key='data-key', backup_key='backup-key', backup_dir=tmp_path / 'backups', expire_legacy=True)['version'] == 1
    for candidate in tmp_path.glob('source.db*'):
        assert marker.encode() not in candidate.read_bytes()


def test_count_only_dryrun_does_not_modify_or_expose_records(tmp_path):
    path = tmp_path / "source.db"
    db = DatabaseManager(path)
    db.init_schema()
    db.execute("INSERT INTO student_grades(student_id,semester,course_name,credits,score,grade_point) VALUES(?,?,?,?,?,?)",
               ("SYNTH-A", "SYNTH-TERM", "MIGRATION-PRIVATE-MARKER", 2, 90, 4))
    db.close()
    before = path.read_bytes()
    result = dry_run(path)
    assert result["tables"]["student_grades"] == 1
    assert "MIGRATION-PRIVATE-MARKER" not in str(result)
    assert path.read_bytes() == before


def test_migration_requires_backup_and_legacy_timestamp_and_is_reentrant(tmp_path):
    path = tmp_path / "source.db"
    db = DatabaseManager(path)
    db.init_schema()
    marker = "MIGRATION-PRIVATE-MARKER"
    db.execute("INSERT INTO student_grades(student_id,semester,course_name,credits,score,grade_point) VALUES(?,?,?,?,?,?)",
               ("SYNTH-A", "SYNTH-TERM", marker, 2, 90, 4))
    db.close()
    with pytest.raises(ValueError, match="timestamp"):
        migrate(path, data_key="data-key", backup_key="backup-key", backup_dir=tmp_path / "backups", now=1000)
    result = migrate(path, data_key="data-key", backup_key="backup-key", backup_dir=tmp_path / "backups", legacy_fetched_at=900, now=1000)
    assert result["version"] == 1
    assert result["tables"]["student_grades"] == 0
    assert migrate(path, data_key="data-key", backup_key="backup-key", backup_dir=tmp_path / "backups", now=1001)["already_applied"]
    assert len(list((tmp_path / "backups").glob("*.gcm"))) == 1
    for candidate in list(tmp_path.glob("source.db*")) + list((tmp_path / "backups").glob("*")):
        assert marker.encode() not in candidate.read_bytes()
    assert (list((tmp_path / "backups").glob("*.gcm"))[0].stat().st_mode & 0o777) == 0o600


def test_encrypted_backups_keep_seven_days_four_weeks(tmp_path):
    path = tmp_path / "source.db"
    with sqlite3.connect(path) as conn:
        conn.execute("CREATE TABLE private(value TEXT)")
        conn.execute("INSERT INTO private VALUES ('PRIVATE-BACKUP-MARKER')")
    directory = tmp_path / "backups"
    for day in range(40):
        result = backup(path, directory, "separate-backup-key", now=1700000000 + day * 86400)
    assert result["daily"] == 7 and result["weekly"] == 4
    for item in directory.iterdir():
        assert b"PRIVATE-BACKUP-MARKER" not in item.read_bytes()
        assert item.stat().st_mode & 0o777 == 0o600


def test_explicit_expiry_of_unknown_age_data_preserves_manual_events(tmp_path):
    path = tmp_path / "source.db"
    db = DatabaseManager(path)
    db.init_schema()
    db.execute("INSERT INTO student_grades(student_id,semester,course_name,credits,score,grade_point) VALUES(?,?,?,?,?,?)", ("SYNTH-A", "old", "PRIVATE-OLD", 2, 90, 4))
    db.execute("INSERT INTO events(student_id,title,event_type,start_time,end_time,source) VALUES(?,?,?,?,?,?)", ("SYNTH-A", "manual", "custom", "2030-01-01", "2030-01-02", "manual"))
    db.close()
    result = migrate(path, data_key="data-key", backup_key="backup-key", backup_dir=tmp_path / "backups", expire_legacy=True, now=1000)
    assert result["tables"]["student_grades"] == 0
    with sqlite3.connect(path) as conn:
        assert conn.execute("SELECT COUNT(*) FROM events").fetchone()[0] == 1
        assert conn.execute("SELECT COUNT(*) FROM personal_resource_cache").fetchone()[0] == 0
