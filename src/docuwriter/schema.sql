-- DocuWriter session store. Executed at boot; every statement is idempotent.
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS sessions (
    session_id  TEXT PRIMARY KEY,
    created_at  TEXT NOT NULL,
    updated_at  TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS context_docs (
    doc_id           TEXT PRIMARY KEY,
    session_id       TEXT NOT NULL REFERENCES sessions(session_id) ON DELETE CASCADE,
    position         INTEGER NOT NULL,
    filename         TEXT NOT NULL,
    file_type        TEXT NOT NULL,
    chunk_count      INTEGER NOT NULL DEFAULT 0,
    preview_excerpt  TEXT NOT NULL DEFAULT '',
    blocks_json      TEXT NOT NULL DEFAULT '[]',
    source_path      TEXT NOT NULL DEFAULT ''
);

CREATE TABLE IF NOT EXISTS target_docs (
    doc_id                     TEXT PRIMARY KEY,
    session_id                 TEXT NOT NULL REFERENCES sessions(session_id) ON DELETE CASCADE,
    position                   INTEGER NOT NULL,
    filename                   TEXT NOT NULL,
    file_type                  TEXT NOT NULL,
    status                     TEXT NOT NULL DEFAULT 'to_fill',
    generated_context_summary  TEXT NOT NULL DEFAULT '',
    blocks_json                TEXT NOT NULL DEFAULT '[]',
    iteration_count            INTEGER NOT NULL DEFAULT 0,
    source_path                TEXT NOT NULL DEFAULT '',
    output_path                TEXT NOT NULL DEFAULT ''
);

-- One row per completion zone. Location fields live in marker_json.
CREATE TABLE IF NOT EXISTS markers (
    doc_id            TEXT NOT NULL REFERENCES target_docs(doc_id) ON DELETE CASCADE,
    marker_id         TEXT NOT NULL,
    position          INTEGER NOT NULL,
    section_path      TEXT NOT NULL DEFAULT '',
    user_instruction  TEXT NOT NULL DEFAULT '',
    marker_json       TEXT NOT NULL,
    PRIMARY KEY (doc_id, marker_id)
);

-- Latest proposal for a marker (no history: versioning is out of scope).
CREATE TABLE IF NOT EXISTS replacements (
    doc_id                TEXT NOT NULL,
    marker_id             TEXT NOT NULL,
    proposed_replacement  TEXT NOT NULL,
    rag_score             REAL,
    updated_at            TEXT NOT NULL,
    PRIMARY KEY (doc_id, marker_id),
    FOREIGN KEY (doc_id, marker_id) REFERENCES markers(doc_id, marker_id) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_sessions_updated_at ON sessions(updated_at);
