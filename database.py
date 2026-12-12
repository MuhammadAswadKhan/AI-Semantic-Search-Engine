"""SQLite storage: documents, passages and (later) search history."""
import sqlite3
from contextlib import contextmanager
from pathlib import Path

from config import DATA_DIR

DB_PATH = DATA_DIR / "app.db"

SCHEMA = """
CREATE TABLE IF NOT EXISTS documents (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    filename      TEXT NOT NULL,
    stored_path   TEXT NOT NULL,
    file_hash     TEXT NOT NULL UNIQUE,
    file_type     TEXT NOT NULL,
    course        TEXT NOT NULL DEFAULT '',
    uploaded_at   TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    status        TEXT NOT NULL DEFAULT 'processed',
    passage_count INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS passages (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    document_id     INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    passage_index   INTEGER NOT NULL,
    location_type   TEXT,      -- 'page', 'slide' or NULL when unknown
    location_number INTEGER,   -- real page/slide number or NULL
    text            TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_passages_doc ON passages(document_id);
CREATE TABLE IF NOT EXISTS counters (
    name  TEXT PRIMARY KEY,
    value INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS search_history (
    id         INTEGER PRIMARY KEY AUTOINCREMENT,
    query      TEXT NOT NULL,
    mode       TEXT,
    searched_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);
"""


@contextmanager
def connect():
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db():
    with connect() as conn:
        conn.executescript(SCHEMA)
        # "Total searches" must survive clearing the history, so it has its own counter.
        conn.execute("INSERT OR IGNORE INTO counters (name, value) SELECT 'searches', COUNT(*) FROM search_history")


def get_document_by_hash(file_hash):
    with connect() as conn:
        return conn.execute("SELECT * FROM documents WHERE file_hash = ?", (file_hash,)).fetchone()


def add_document(filename, stored_path, file_hash, file_type, course, passages):
    """Insert a document and all its passages in one transaction. Returns the new id."""
    with connect() as conn:
        cur = conn.execute(
            "INSERT INTO documents (filename, stored_path, file_hash, file_type, course, passage_count)"
            " VALUES (?, ?, ?, ?, ?, ?)",
            (filename, str(stored_path), file_hash, file_type, course, len(passages)),
        )
        doc_id = cur.lastrowid
        conn.executemany(
            "INSERT INTO passages (document_id, passage_index, location_type, location_number, text)"
            " VALUES (?, ?, ?, ?, ?)",
            [(doc_id, i, p["location_type"], p["location_number"], p["text"]) for i, p in enumerate(passages)],
        )
        return doc_id


def list_documents(course=None):
    sql, args = "SELECT * FROM documents", ()
    if course:
        sql, args = sql + " WHERE course = ?", (course,)
    with connect() as conn:
        return conn.execute(sql + " ORDER BY uploaded_at DESC, id DESC", args).fetchall()


def get_passages(document_id=None):
    sql, args = "SELECT * FROM passages", ()
    if document_id is not None:
        sql, args = sql + " WHERE document_id = ?", (document_id,)
    with connect() as conn:
        return conn.execute(sql + " ORDER BY document_id, passage_index", args).fetchall()


def delete_document(document_id):
    """Delete the document row (passages cascade) and its stored file."""
    with connect() as conn:
        row = conn.execute("SELECT stored_path FROM documents WHERE id = ?", (document_id,)).fetchone()
        if row is None:
            return False
        conn.execute("DELETE FROM documents WHERE id = ?", (document_id,))
    Path(row["stored_path"]).unlink(missing_ok=True)
    return True


def get_stats():
    with connect() as conn:
        docs = conn.execute("SELECT COUNT(*) FROM documents").fetchone()[0]
        passages = conn.execute("SELECT COUNT(*) FROM passages").fetchone()[0]
        row = conn.execute("SELECT value FROM counters WHERE name = 'searches'").fetchone()
        searches = row[0] if row else 0
    return {"documents": docs, "passages": passages, "searches": searches}


def get_passages_for_search(document_id=None):
    """Passages joined with their document's filename and course (what the search engine needs)."""
    sql = ("SELECT p.id, p.document_id, p.location_type, p.location_number, p.text, d.filename, d.course "
           "FROM passages p JOIN documents d ON d.id = p.document_id")
    args = ()
    if document_id is not None:
        sql, args = sql + " WHERE p.document_id = ?", (document_id,)
    with connect() as conn:
        return conn.execute(sql + " ORDER BY p.document_id, p.passage_index", args).fetchall()


def add_search(query, mode):
    with connect() as conn:
        conn.execute("INSERT INTO search_history (query, mode) VALUES (?, ?)", (query, mode))
        conn.execute("INSERT INTO counters (name, value) VALUES ('searches', 1) "
                     "ON CONFLICT(name) DO UPDATE SET value = value + 1")


def get_search_history(limit=20):
    with connect() as conn:
        return conn.execute("SELECT * FROM search_history ORDER BY id DESC LIMIT ?", (limit,)).fetchall()


def clear_search_history():
    with connect() as conn:
        conn.execute("DELETE FROM search_history")


def list_courses():
    """Distinct non-empty course names, alphabetical."""
    with connect() as conn:
        rows = conn.execute("SELECT DISTINCT course FROM documents WHERE course != '' ORDER BY course COLLATE NOCASE")
        return [r[0] for r in rows]
