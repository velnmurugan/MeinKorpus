-- MeinKorpus schema. SQLite only; no external services.
PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS papers (
    id          INTEGER PRIMARY KEY,
    title       TEXT NOT NULL,
    authors     TEXT NOT NULL DEFAULT '',      -- "Last, First; Last, First"
    year        INTEGER,
    venue       TEXT NOT NULL DEFAULT '',
    doi         TEXT NOT NULL DEFAULT '',
    abstract    TEXT NOT NULL DEFAULT '',
    file_path   TEXT NOT NULL,                 -- relative to library dir
    file_sha256 TEXT NOT NULL UNIQUE,
    page_count  INTEGER NOT NULL DEFAULT 0,
    status      TEXT NOT NULL DEFAULT 'to_read'  CHECK (status IN ('to_read','reading','read')),
    priority    INTEGER NOT NULL DEFAULT 0 CHECK (priority BETWEEN 0 AND 3),
    rating      INTEGER NOT NULL DEFAULT 0 CHECK (rating BETWEEN 0 AND 5),
    summary     TEXT NOT NULL DEFAULT '',      -- markdown, user-written summary
    notes       TEXT NOT NULL DEFAULT '',      -- markdown, free notes
    last_page   INTEGER NOT NULL DEFAULT 0,    -- resume reading position
    added_at    TEXT NOT NULL DEFAULT (datetime('now')),
    read_at     TEXT,
    updated_at  TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS tags (
    id    INTEGER PRIMARY KEY,
    name  TEXT NOT NULL UNIQUE COLLATE NOCASE,
    color TEXT NOT NULL DEFAULT '#8884d8'
);

CREATE TABLE IF NOT EXISTS paper_tags (
    paper_id INTEGER NOT NULL REFERENCES papers(id) ON DELETE CASCADE,
    tag_id   INTEGER NOT NULL REFERENCES tags(id)   ON DELETE CASCADE,
    PRIMARY KEY (paper_id, tag_id)
);

-- Reading lists (collections). A paper can be in many lists.
CREATE TABLE IF NOT EXISTS lists (
    id         INTEGER PRIMARY KEY,
    name       TEXT NOT NULL UNIQUE,
    description TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS list_papers (
    list_id  INTEGER NOT NULL REFERENCES lists(id)  ON DELETE CASCADE,
    paper_id INTEGER NOT NULL REFERENCES papers(id) ON DELETE CASCADE,
    position INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (list_id, paper_id)
);

-- Highlights / annotations inside the PDF (page-anchored).
CREATE TABLE IF NOT EXISTS highlights (
    id         INTEGER PRIMARY KEY,
    paper_id   INTEGER NOT NULL REFERENCES papers(id) ON DELETE CASCADE,
    page       INTEGER NOT NULL,
    text       TEXT NOT NULL,
    comment    TEXT NOT NULL DEFAULT '',
    color      TEXT NOT NULL DEFAULT '#ffe066',
    kind       TEXT NOT NULL DEFAULT 'highlight',   -- 'highlight' | 'note'
    rects      TEXT NOT NULL DEFAULT '[]',          -- JSON [[x,y,w,h], ...] in PDF points (origin top-left)
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- Full-text search over metadata + notes.
CREATE VIRTUAL TABLE IF NOT EXISTS papers_fts USING fts5(
    title, authors, venue, abstract, summary, notes,
    content='papers', content_rowid='id', tokenize='unicode61'
);

CREATE TRIGGER IF NOT EXISTS papers_ai AFTER INSERT ON papers BEGIN
    INSERT INTO papers_fts(rowid, title, authors, venue, abstract, summary, notes)
    VALUES (new.id, new.title, new.authors, new.venue, new.abstract, new.summary, new.notes);
END;
CREATE TRIGGER IF NOT EXISTS papers_ad AFTER DELETE ON papers BEGIN
    INSERT INTO papers_fts(papers_fts, rowid, title, authors, venue, abstract, summary, notes)
    VALUES ('delete', old.id, old.title, old.authors, old.venue, old.abstract, old.summary, old.notes);
END;
CREATE TRIGGER IF NOT EXISTS papers_au AFTER UPDATE ON papers BEGIN
    INSERT INTO papers_fts(papers_fts, rowid, title, authors, venue, abstract, summary, notes)
    VALUES ('delete', old.id, old.title, old.authors, old.venue, old.abstract, old.summary, old.notes);
    INSERT INTO papers_fts(rowid, title, authors, venue, abstract, summary, notes)
    VALUES (new.id, new.title, new.authors, new.venue, new.abstract, new.summary, new.notes);
END;

-- Directed links between papers in the library.
CREATE TABLE IF NOT EXISTS paper_links (
    id        INTEGER PRIMARY KEY,
    from_id   INTEGER NOT NULL REFERENCES papers(id) ON DELETE CASCADE,
    to_id     INTEGER NOT NULL REFERENCES papers(id) ON DELETE CASCADE,
    relation  TEXT NOT NULL DEFAULT 'related',  -- cites | related | extends | contradicts | same_topic
    note      TEXT NOT NULL DEFAULT '',
    auto      INTEGER NOT NULL DEFAULT 0,       -- 1 = detected automatically from reference list
    UNIQUE (from_id, to_id, relation)
);

-- User-defined review fields (literature-review matrix). Field names live in settings
-- as JSON list under key 'review_fields'.
CREATE TABLE IF NOT EXISTS paper_fields (
    paper_id INTEGER NOT NULL REFERENCES papers(id) ON DELETE CASCADE,
    field    TEXT NOT NULL,
    value    TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (paper_id, field)
);

-- Cached extracted text per page (offline full-text search + citation detection).
CREATE TABLE IF NOT EXISTS paper_text (
    paper_id INTEGER NOT NULL REFERENCES papers(id) ON DELETE CASCADE,
    page     INTEGER NOT NULL,
    text     TEXT NOT NULL,
    PRIMARY KEY (paper_id, page)
);

CREATE VIRTUAL TABLE IF NOT EXISTS paper_text_fts USING fts5(
    text, content='paper_text', content_rowid='rowid', tokenize='unicode61'
);
CREATE TRIGGER IF NOT EXISTS paper_text_ai AFTER INSERT ON paper_text BEGIN
    INSERT INTO paper_text_fts(rowid, text) VALUES (new.rowid, new.text);
END;
CREATE TRIGGER IF NOT EXISTS paper_text_ad AFTER DELETE ON paper_text BEGIN
    INSERT INTO paper_text_fts(paper_text_fts, rowid, text) VALUES ('delete', old.rowid, old.text);
END;

-- Claims (arguments) per collection with supporting / contradicting papers.
CREATE TABLE IF NOT EXISTS claims (
    id         INTEGER PRIMARY KEY,
    list_id    INTEGER NOT NULL REFERENCES lists(id) ON DELETE CASCADE,
    text       TEXT NOT NULL,
    note       TEXT NOT NULL DEFAULT '',
    position   INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE TABLE IF NOT EXISTS claim_papers (
    claim_id INTEGER NOT NULL REFERENCES claims(id)  ON DELETE CASCADE,
    paper_id INTEGER NOT NULL REFERENCES papers(id) ON DELETE CASCADE,
    stance   TEXT NOT NULL DEFAULT 'supports',    -- supports | contradicts | mixed
    note     TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (claim_id, paper_id)
);

-- Dated memos per collection (literature-review diary).
CREATE TABLE IF NOT EXISTS memos (
    id         INTEGER PRIMARY KEY,
    list_id    INTEGER NOT NULL REFERENCES lists(id) ON DELETE CASCADE,
    text       TEXT NOT NULL,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- Self-test questions per paper with spaced-repetition scheduling (SM-2 light).
CREATE TABLE IF NOT EXISTS questions (
    id         INTEGER PRIMARY KEY,
    paper_id   INTEGER NOT NULL REFERENCES papers(id) ON DELETE CASCADE,
    question   TEXT NOT NULL,
    answer     TEXT NOT NULL DEFAULT '',
    source_hl  INTEGER,                              -- highlight id the answer came from (optional)
    interval   REAL NOT NULL DEFAULT 1,              -- days
    ease       REAL NOT NULL DEFAULT 2.5,
    reps       INTEGER NOT NULL DEFAULT 0,
    due        TEXT NOT NULL DEFAULT (date('now')),
    last_review TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

-- Reading sessions (reading log).
CREATE TABLE IF NOT EXISTS sessions (
    id         INTEGER PRIMARY KEY,
    paper_id   INTEGER NOT NULL REFERENCES papers(id) ON DELETE CASCADE,
    started    TEXT NOT NULL,
    ended      TEXT,
    from_page  INTEGER NOT NULL DEFAULT 0,
    to_page    INTEGER NOT NULL DEFAULT 0,
    highlights INTEGER NOT NULL DEFAULT 0
);

-- Per-paper tasks (Citavi-style task planner).
CREATE TABLE IF NOT EXISTS tasks (
    id         INTEGER PRIMARY KEY,
    paper_id   INTEGER NOT NULL REFERENCES papers(id) ON DELETE CASCADE,
    text       TEXT NOT NULL,
    due        TEXT,
    done       INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
