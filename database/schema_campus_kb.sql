PRAGMA journal_mode = WAL;
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS source_registry (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    domain TEXT NOT NULL,
    source_url TEXT NOT NULL UNIQUE,
    category TEXT NOT NULL,
    department TEXT NOT NULL,
    protocol TEXT NOT NULL CHECK (protocol IN ('RSS', 'HTML', 'PDF')),
    default_tier INTEGER NOT NULL CHECK (default_tier BETWEEN 1 AND 4),
    min_interval REAL NOT NULL CHECK (min_interval BETWEEN 1.0 AND 1.5),
    status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'degraded')),
    robots_checked_at TEXT,
    consecutive_failures INTEGER NOT NULL DEFAULT 0
);

CREATE TABLE IF NOT EXISTS raw_snapshots (
    id INTEGER PRIMARY KEY,
    source_id TEXT NOT NULL REFERENCES source_registry(id),
    source_url TEXT NOT NULL,
    source_tier INTEGER NOT NULL CHECK (source_tier BETWEEN 1 AND 4),
    published_at TEXT,
    fetched_at TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    storage_path TEXT NOT NULL,
    is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
    superseded_by INTEGER REFERENCES raw_snapshots(id),
    UNIQUE (source_url, content_hash)
);

CREATE UNIQUE INDEX IF NOT EXISTS raw_snapshots_active
ON raw_snapshots(source_url) WHERE is_active = 1;

CREATE TABLE IF NOT EXISTS org_units (
    id INTEGER PRIMARY KEY,
    canonical_name TEXT NOT NULL UNIQUE,
    aliases_json TEXT NOT NULL DEFAULT '[]',
    unit_type TEXT NOT NULL,
    parent_id INTEGER REFERENCES org_units(id),
    admissions_code TEXT UNIQUE,
    source_id TEXT NOT NULL REFERENCES source_registry(id),
    source_url TEXT NOT NULL,
    source_tier INTEGER NOT NULL CHECK (source_tier BETWEEN 1 AND 4),
    published_at TEXT,
    fetched_at TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
    superseded_by INTEGER REFERENCES org_units(id)
);

CREATE TABLE IF NOT EXISTS scholars (
    id INTEGER PRIMARY KEY,
    name_zh TEXT NOT NULL,
    name_en TEXT,
    email_prefix TEXT,
    org_unit_id INTEGER REFERENCES org_units(id),
    title TEXT,
    research_areas TEXT,
    faculty_url TEXT,
    office_phone TEXT,
    course_db_teacher_name TEXT,
    source_id TEXT NOT NULL REFERENCES source_registry(id),
    source_url TEXT NOT NULL,
    source_tier INTEGER NOT NULL CHECK (source_tier BETWEEN 1 AND 4),
    published_at TEXT,
    fetched_at TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
    superseded_by INTEGER REFERENCES scholars(id)
);

CREATE TABLE IF NOT EXISTS research_labs (
    id INTEGER PRIMARY KEY,
    name TEXT NOT NULL,
    leader_name TEXT,
    scholar_id INTEGER REFERENCES scholars(id),
    org_unit_id INTEGER REFERENCES org_units(id),
    research_areas TEXT,
    summary TEXT,
    lab_url TEXT NOT NULL,
    source_id TEXT NOT NULL REFERENCES source_registry(id),
    source_url TEXT NOT NULL,
    source_tier INTEGER NOT NULL CHECK (source_tier BETWEEN 1 AND 4),
    fetched_at TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
    superseded_by INTEGER REFERENCES research_labs(id)
);

CREATE UNIQUE INDEX IF NOT EXISTS research_labs_active_url
ON research_labs(lab_url) WHERE is_active = 1;
CREATE INDEX IF NOT EXISTS research_labs_active_org
ON research_labs(org_unit_id) WHERE is_active = 1;
CREATE INDEX IF NOT EXISTS research_labs_active_scholar
ON research_labs(scholar_id) WHERE is_active = 1;

CREATE TABLE IF NOT EXISTS campus_notices (
    id INTEGER PRIMARY KEY,
    entity_key TEXT NOT NULL,
    title TEXT NOT NULL,
    department TEXT NOT NULL DEFAULT '',
    category TEXT NOT NULL DEFAULT '',
    summary TEXT NOT NULL DEFAULT '',
    content_text TEXT NOT NULL DEFAULT '',
    deadline_at TEXT,
    attachments_json TEXT NOT NULL DEFAULT '[]',
    source_id TEXT NOT NULL REFERENCES source_registry(id),
    source_url TEXT NOT NULL,
    source_tier INTEGER NOT NULL CHECK (source_tier BETWEEN 1 AND 4),
    published_at TEXT,
    fetched_at TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
    superseded_by INTEGER REFERENCES campus_notices(id),
    UNIQUE (entity_key, content_hash)
);

CREATE UNIQUE INDEX IF NOT EXISTS campus_notices_active
ON campus_notices(entity_key) WHERE is_active = 1;
CREATE INDEX IF NOT EXISTS campus_notices_source_url ON campus_notices(source_url);

CREATE VIRTUAL TABLE IF NOT EXISTS campus_notices_fts USING fts5(
    title, department, category, summary, content_text, tokenize = 'trigram'
);

CREATE TRIGGER IF NOT EXISTS campus_notices_fts_insert AFTER INSERT ON campus_notices
WHEN new.is_active = 1 BEGIN
    INSERT INTO campus_notices_fts(rowid, title, department, category, summary, content_text)
    VALUES (new.id, new.title, new.department, new.category, new.summary, new.content_text);
END;

CREATE TRIGGER IF NOT EXISTS campus_notices_fts_update AFTER UPDATE ON campus_notices BEGIN
    DELETE FROM campus_notices_fts WHERE rowid = old.id;
    INSERT INTO campus_notices_fts(rowid, title, department, category, summary, content_text)
    SELECT new.id, new.title, new.department, new.category, new.summary, new.content_text
    WHERE new.is_active = 1;
END;

CREATE TRIGGER IF NOT EXISTS campus_notices_fts_delete AFTER DELETE ON campus_notices BEGIN
    DELETE FROM campus_notices_fts WHERE rowid = old.id;
END;

CREATE TABLE IF NOT EXISTS policy_docs (
    id INTEGER PRIMARY KEY,
    title TEXT NOT NULL,
    issuing_unit_id INTEGER REFERENCES org_units(id),
    document_number TEXT,
    version_label TEXT,
    effective_at TEXT,
    file_url TEXT,
    content_text TEXT,
    snapshot_id INTEGER REFERENCES raw_snapshots(id),
    source_id TEXT NOT NULL REFERENCES source_registry(id),
    source_url TEXT NOT NULL,
    source_tier INTEGER NOT NULL CHECK (source_tier BETWEEN 1 AND 4),
    published_at TEXT,
    fetched_at TEXT NOT NULL,
    content_hash TEXT NOT NULL,
    is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
    superseded_by INTEGER REFERENCES policy_docs(id)
);
