"""Conversations with the local model: storage + follow-up handling.

A chat belongs to a scope (one paper, a selection, a collection, tags or the whole library). The last few turns are
sent along with each new question so that follow-ups ("and the effect size?", "why?") are understood; short or
pronoun-heavy questions are first rewritten into a standalone question for retrieval.
"""
from __future__ import annotations

import datetime as _dt
import json
import re

from meinkorpus.core.db import Database

SCHEMA = """
CREATE TABLE IF NOT EXISTS ai_chats (
    id         INTEGER PRIMARY KEY,
    scope_key  TEXT NOT NULL,
    scope_label TEXT NOT NULL DEFAULT '',
    title      TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ai_chats_scope ON ai_chats(scope_key, updated_at);
CREATE TABLE IF NOT EXISTS ai_messages (
    id         INTEGER PRIMARY KEY,
    chat_id    INTEGER NOT NULL REFERENCES ai_chats(id) ON DELETE CASCADE,
    role       TEXT NOT NULL,              -- user | assistant
    task       TEXT NOT NULL DEFAULT '',   -- ask | claim_check | structured_summary | questions
    content    TEXT NOT NULL,
    html       TEXT NOT NULL DEFAULT '',
    evidence   TEXT NOT NULL DEFAULT '[]', -- json [(paper_id, page, text)]
    verdict    TEXT NOT NULL DEFAULT '',
    created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ai_messages_chat ON ai_messages(chat_id);
"""

HISTORY_TURNS = 3           # question+answer pairs sent as context
ANSWER_CHARS = 1200         # answers in the history are trimmed to this


def ensure(db: Database) -> None:
    db.conn.executescript(SCHEMA)


def _now() -> str:
    return _dt.datetime.now().isoformat(timespec="seconds")


# ------------------------------------------------------------------- storage
def latest_chat(db: Database, scope_key: str) -> int | None:
    ensure(db)
    r = db.conn.execute("SELECT id FROM ai_chats WHERE scope_key = ? ORDER BY updated_at DESC LIMIT 1", (scope_key,)).fetchone()
    return r["id"] if r else None


def new_chat(db: Database, scope_key: str, scope_label: str) -> int:
    ensure(db)
    cur = db.conn.execute("INSERT INTO ai_chats (scope_key, scope_label, created_at, updated_at) VALUES (?,?,?,?)",
                          (scope_key, scope_label, _now(), _now()))
    db.conn.commit()
    return cur.lastrowid


def chats_for_scope(db: Database, scope_key: str) -> list[dict]:
    ensure(db)
    return [dict(r) for r in db.conn.execute(
        "SELECT c.*, (SELECT COUNT(*) FROM ai_messages m WHERE m.chat_id = c.id) n FROM ai_chats c "
        "WHERE scope_key = ? ORDER BY updated_at DESC LIMIT 30", (scope_key,))]


def all_chats(db: Database) -> list[dict]:
    ensure(db)
    return [dict(r) for r in db.conn.execute(
        "SELECT c.*, (SELECT COUNT(*) FROM ai_messages m WHERE m.chat_id = c.id) n FROM ai_chats c ORDER BY updated_at DESC LIMIT 100")]


def add_message(db: Database, chat_id: int, role: str, content: str, task: str = "", html: str = "",
                evidence: list | None = None, verdict: str = "") -> int:
    ev = [(c.paper_id, c.page, c.text[:400]) for c in (evidence or [])]
    cur = db.conn.execute(
        "INSERT INTO ai_messages (chat_id, role, task, content, html, evidence, verdict, created_at) VALUES (?,?,?,?,?,?,?,?)",
        (chat_id, role, task, content, html, json.dumps(ev), verdict, _now()))
    db.conn.execute("UPDATE ai_chats SET updated_at = ? WHERE id = ?", (_now(), chat_id))
    if role == "user":
        r = db.conn.execute("SELECT title FROM ai_chats WHERE id = ?", (chat_id,)).fetchone()
        if r and not r["title"]:
            db.conn.execute("UPDATE ai_chats SET title = ? WHERE id = ?", (content[:80], chat_id))
    db.conn.commit()
    return cur.lastrowid


def messages(db: Database, chat_id: int) -> list[dict]:
    ensure(db)
    out = []
    for r in db.conn.execute("SELECT * FROM ai_messages WHERE chat_id = ? ORDER BY id", (chat_id,)):
        d = dict(r)
        d["evidence"] = json.loads(d["evidence"] or "[]")
        out.append(d)
    return out


def delete_chat(db: Database, chat_id: int) -> None:
    db.conn.execute("DELETE FROM ai_messages WHERE chat_id = ?", (chat_id,))
    db.conn.execute("DELETE FROM ai_chats WHERE id = ?", (chat_id,))
    db.conn.commit()


def history_pairs(db: Database, chat_id: int, turns: int = HISTORY_TURNS) -> list[tuple[str, str]]:
    """Last `turns` (question, answer) pairs of a chat, oldest first, answers trimmed."""
    msgs = [m for m in messages(db, chat_id) if m["task"] in ("ask", "claim_check", "")]
    pairs: list[tuple[str, str]] = []
    q = None
    for m in msgs:
        if m["role"] == "user":
            q = m["content"]
        elif m["role"] == "assistant" and q is not None:
            pairs.append((q, m["content"][:ANSWER_CHARS]))
            q = None
    return pairs[-turns:]


def chat_markdown(db: Database, chat_id: int) -> str:
    """The conversation as Markdown (for inserting into notes)."""
    out = []
    for m in messages(db, chat_id):
        if m["role"] == "user":
            out.append(f"**Q ({m['created_at'][:16].replace('T', ' ')}):** {m['content']}\n")
        else:
            out.append(m["content"].strip() + "\n")
    return "\n".join(out)


# ------------------------------------------------------------ follow-ups
_FOLLOWUP = re.compile(
    r"^\s*(and|also|what about|how about|why|so|then|but|ok|okay|more|again|elaborate|explain|really|it|its|that|this|"
    r"these|those|they|them|he|she|the (same|other|first|second|last|paper|study|authors?|method|result)s?)\b", re.I)
_PRONOUN = re.compile(r"\b(it|its|that|this|these|those|they|them|their|he|she|his|her|the same|the other|the former|the latter)\b", re.I)


def looks_like_followup(question: str, history: list[tuple[str, str]]) -> bool:
    if not history:
        return False
    q = question.strip()
    if len(q.split()) <= 6:
        return True
    if _FOLLOWUP.match(q):
        return True
    return bool(_PRONOUN.search(q)) and len(q.split()) <= 18


def rewrite_question(client, model: str, question: str, history: list[tuple[str, str]], num_ctx: int = 4096) -> str:
    """Turn a follow-up into a standalone question using the conversation; returns the original if unsure."""
    hist = "\n".join(f"Q: {q}\nA: {a[:500]}" for q, a in history)
    prompt = (
        "Rewrite the LAST question so that it is understandable on its own, resolving pronouns and references "
        "('it', 'that study', 'the second one') using the conversation. Keep the user's intent and wording; do not answer; "
        "do not add new topics. Output ONLY the rewritten question, one line, no quotes.\n\n"
        f"Conversation:\n{hist}\n\nLAST question: {question}"
    )
    try:
        out = client.chat(model, [{"role": "system", "content": "You rewrite questions. Output one line."},
                                 {"role": "user", "content": prompt}], num_ctx=num_ctx, temperature=0.0)
    except Exception:
        return question
    out = re.sub(r"<think>.*?</think>", "", out, flags=re.S).strip().strip('"').splitlines()
    out = out[0].strip() if out else ""
    if not out or len(out) > 400 or out.lower().startswith(("i ", "the answer", "sorry")):
        return question
    return out


def history_block(history: list[tuple[str, str]]) -> str:
    if not history:
        return ""
    lines = []
    for q, a in history:
        lines.append(f"Earlier question: {q}\nEarlier answer (may be imperfect): {a}")
    return ("Previous conversation — context only, do not cite it and do not repeat it; answer the CURRENT question:\n"
            + "\n\n".join(lines) + "\n\n")
