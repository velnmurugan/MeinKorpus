"""Chunk index: per-paper text chunks with local embeddings, stored in SQLite, searched with numpy.

Chunks keep their page number, so every retrieved passage can be cited as (paper, page) and
jumped to in the reader.
"""
from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass

import numpy as np

from meinkorpus.ai.ollama import OllamaClient
from meinkorpus.core.db import Database

SCHEMA = """
CREATE TABLE IF NOT EXISTS ai_chunks (
    id        INTEGER PRIMARY KEY,
    paper_id  INTEGER NOT NULL REFERENCES papers(id) ON DELETE CASCADE,
    page      INTEGER NOT NULL,
    idx       INTEGER NOT NULL,
    text      TEXT NOT NULL,
    model     TEXT NOT NULL,
    dim       INTEGER NOT NULL,
    vec       BLOB NOT NULL
);
CREATE INDEX IF NOT EXISTS ai_chunks_paper ON ai_chunks(paper_id);
CREATE VIRTUAL TABLE IF NOT EXISTS ai_chunks_fts USING fts5(text, content='ai_chunks', content_rowid='id', tokenize='unicode61');
CREATE TRIGGER IF NOT EXISTS ai_chunks_ai AFTER INSERT ON ai_chunks BEGIN
    INSERT INTO ai_chunks_fts(rowid, text) VALUES (new.id, new.text);
END;
CREATE TRIGGER IF NOT EXISTS ai_chunks_ad AFTER DELETE ON ai_chunks BEGIN
    INSERT INTO ai_chunks_fts(ai_chunks_fts, rowid, text) VALUES ('delete', old.id, old.text);
END;
"""


@dataclass
class Chunk:
    id: int
    paper_id: int
    page: int
    text: str
    score: float = 0.0


def _ensure(db: Database) -> None:
    db.conn.executescript(SCHEMA)
    db.conn.commit()


# ------------------------------------------------------------------ chunking
def _approx_tokens(s: str) -> int:
    return max(1, len(s) // 4)


def chunk_pages(pages: list[str], target_tokens: int = 350, overlap_sent: int = 1) -> list[tuple[int, str]]:
    """Sentence-packed chunks per page -> [(page, text)]."""
    out: list[tuple[int, str]] = []
    for pno, text in enumerate(pages):
        text = re.sub(r"[ \t]+", " ", text or "").strip()
        if not text:
            continue
        sents = [s.strip() for s in re.split(r"(?<=[.!?])\s+(?=[A-ZÄÖÜ(\[])|\n{2,}", text) if s.strip()]
        cur: list[str] = []
        n = 0
        for s in sents:
            t = _approx_tokens(s)
            if cur and n + t > target_tokens:
                out.append((pno, " ".join(cur)))
                cur = cur[-overlap_sent:] if overlap_sent else []
                n = sum(_approx_tokens(x) for x in cur)
            cur.append(s)
            n += t
        if cur:
            out.append((pno, " ".join(cur)))
    return out


# ------------------------------------------------------------------- indexing
def is_indexed(db: Database, paper_id: int, model: str) -> bool:
    _ensure(db)
    return db.conn.execute("SELECT 1 FROM ai_chunks WHERE paper_id = ? AND model = ? LIMIT 1", (paper_id, model)).fetchone() is not None


def index_paper(db: Database, client: OllamaClient, paper_id: int, model: str, chunk_tokens: int = 350,
                progress=None) -> int:
    """(Re)build the chunk index of one paper. Returns number of chunks."""
    _ensure(db)
    pages = db.text_of(paper_id)
    if not pages:
        return 0
    chunks = chunk_pages(pages, chunk_tokens)
    if not chunks:
        return 0
    texts = [t for _p, t in chunks]
    vecs: list[list[float]] = []
    for i in range(0, len(texts), 16):
        vecs.extend(client.embed(model, texts[i:i + 16]))
        if progress:
            progress(min(i + 16, len(texts)), len(texts))
    db.conn.execute("DELETE FROM ai_chunks WHERE paper_id = ? AND model = ?", (paper_id, model))
    rows = []
    for k, ((page, text), v) in enumerate(zip(chunks, vecs)):
        arr = np.asarray(v, dtype=np.float32)
        arr /= (np.linalg.norm(arr) + 1e-9)
        rows.append((paper_id, page, k, text, model, len(arr), arr.tobytes()))
    db.conn.executemany("INSERT INTO ai_chunks (paper_id, page, idx, text, model, dim, vec) VALUES (?, ?, ?, ?, ?, ?, ?)", rows)
    db.conn.commit()
    return len(rows)


def ensure_indexed(db: Database, client: OllamaClient, paper_ids: list[int], model: str, chunk_tokens: int = 350,
                   progress=None) -> int:
    n = 0
    todo = [p for p in paper_ids if not is_indexed(db, p, model)]
    for i, pid in enumerate(todo):
        if progress:
            progress(i, len(todo), pid)
        n += index_paper(db, client, pid, model, chunk_tokens)
    return n


def drop_index(db: Database, paper_id: int | None = None) -> None:
    _ensure(db)
    if paper_id is None:
        db.conn.execute("DELETE FROM ai_chunks")
    else:
        db.conn.execute("DELETE FROM ai_chunks WHERE paper_id = ?", (paper_id,))
    db.conn.commit()


# -------------------------------------------------------------------- search
_STOP = set("the a an of and or to in on for with by at from as is are was were be been this that these those it its "
            "what which who how why when where does did do can could would should paper papers study authors author".split())


def _fts_terms(query: str) -> str:
    words = [w for w in re.findall(r"[\w%µκχ.\-]+", query.lower()) if len(w) > 1 and w not in _STOP]
    words = [w.strip(".") for w in words if w.strip(".")]
    return " OR ".join(f'"{w}"' for w in words[:12])


def search(db: Database, client: OllamaClient, query: str, model: str, paper_ids: list[int], top_k: int = 6,
           per_paper_cap: int | None = None, anchors: bool = True) -> list[Chunk]:
    """Hybrid retrieval: dense (embeddings) + lexical (FTS5/BM25, catches exact numbers and rare terms),
    fused by reciprocal rank. For single-paper questions the abstract chunk and any limitations chunk are
    added as anchors so hedging/limitations are always visible to the model."""
    _ensure(db)
    if not paper_ids:
        return []
    marks = ",".join("?" for _ in paper_ids)
    rows = db.conn.execute(
        f"SELECT id, paper_id, page, idx, text, dim, vec FROM ai_chunks WHERE model = ? AND paper_id IN ({marks})",
        [model, *paper_ids]).fetchall()
    if not rows:
        return []
    by_id = {r["id"]: r for r in rows}
    # dense ranking
    q = np.asarray(client.embed(model, [query])[0], dtype=np.float32)
    q /= (np.linalg.norm(q) + 1e-9)
    mat = np.vstack([np.frombuffer(r["vec"], dtype=np.float32) for r in rows])
    dense = [rows[int(i)]["id"] for i in np.argsort(-(mat @ q))[:top_k * 4]]
    # lexical ranking
    lex: list[int] = []
    terms = _fts_terms(query)
    if terms:
        try:
            lex = [r["rowid"] for r in db.conn.execute(
                f"SELECT f.rowid FROM ai_chunks_fts f JOIN ai_chunks c ON c.id = f.rowid "
                f"WHERE ai_chunks_fts MATCH ? AND c.model = ? AND c.paper_id IN ({marks}) ORDER BY bm25(ai_chunks_fts) LIMIT ?",
                [terms, model, *paper_ids, top_k * 4])]
        except sqlite3.OperationalError:
            lex = []
    fused: dict[int, float] = {}
    for rank, cid in enumerate(dense):
        fused[cid] = fused.get(cid, 0.0) + 1.0 / (60 + rank)
    for rank, cid in enumerate(lex):
        fused[cid] = fused.get(cid, 0.0) + 1.0 / (60 + rank)
    order = sorted(fused, key=lambda c: -fused[c])
    out: list[Chunk] = []
    per: dict[int, int] = {}
    for cid in order:
        r = by_id[cid]
        if per_paper_cap and per.get(r["paper_id"], 0) >= per_paper_cap:
            continue
        per[r["paper_id"]] = per.get(r["paper_id"], 0) + 1
        out.append(Chunk(cid, r["paper_id"], r["page"], r["text"], fused[cid]))
        if len(out) >= top_k:
            break
    if anchors and len(paper_ids) == 1:
        have = {c.id for c in out}
        first = min(rows, key=lambda r: (r["page"], r["idx"]))
        lim = next((r for r in rows if re.search(r"\blimitation", r["text"], re.I)), None)
        for r in (first, lim):
            if r is not None and r["id"] not in have:
                out.append(Chunk(r["id"], r["paper_id"], r["page"], r["text"], 0.0))
                have.add(r["id"])
    return out


def chunks_of(db: Database, paper_id: int, model: str) -> list[Chunk]:
    _ensure(db)
    return [Chunk(r["id"], r["paper_id"], r["page"], r["text"]) for r in
            db.conn.execute("SELECT id, paper_id, page, text FROM ai_chunks WHERE paper_id = ? AND model = ? ORDER BY idx", (paper_id, model))]


def similarity(client: OllamaClient, model: str, a: str, b: str) -> float:
    va, vb = client.embed(model, [a, b])
    va, vb = np.asarray(va, dtype=np.float32), np.asarray(vb, dtype=np.float32)
    return float(va @ vb / ((np.linalg.norm(va) * np.linalg.norm(vb)) + 1e-9))
