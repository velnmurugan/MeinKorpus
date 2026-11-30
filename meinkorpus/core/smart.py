"""Smart collections: saved, rule-based searches that update themselves (Zotero's "saved search")."""
from __future__ import annotations

import json

from meinkorpus.core.db import Database, Paper

SCHEMA = """
CREATE TABLE IF NOT EXISTS smart_lists (
    id       INTEGER PRIMARY KEY,
    name     TEXT NOT NULL,
    rules    TEXT NOT NULL DEFAULT '{}',
    position INTEGER NOT NULL DEFAULT 0
);
"""

RULE_KEYS = ("query", "fulltext", "status", "tags_all", "tags_any", "tags_none", "year_from", "year_to",
             "has_pdf", "min_rating", "max_rating", "min_depth", "list_id", "added_days", "unread_only")


def ensure(db: Database) -> None:
    db.conn.executescript(SCHEMA)


def all_lists(db: Database) -> list[dict]:
    ensure(db)
    out = []
    for r in db.conn.execute("SELECT * FROM smart_lists ORDER BY position, name COLLATE NOCASE"):
        d = dict(r)
        d["rules"] = json.loads(d["rules"] or "{}")
        out.append(d)
    return out


def get(db: Database, sid: int) -> dict | None:
    ensure(db)
    r = db.conn.execute("SELECT * FROM smart_lists WHERE id = ?", (sid,)).fetchone()
    if not r:
        return None
    d = dict(r)
    d["rules"] = json.loads(d["rules"] or "{}")
    return d


def add(db: Database, name: str, rules: dict) -> int:
    ensure(db)
    cur = db.conn.execute("INSERT INTO smart_lists (name, rules) VALUES (?, ?)", (name, json.dumps(clean(rules))))
    db.conn.commit()
    return cur.lastrowid


def update(db: Database, sid: int, name: str, rules: dict) -> None:
    db.conn.execute("UPDATE smart_lists SET name = ?, rules = ? WHERE id = ?", (name, json.dumps(clean(rules)), sid))
    db.conn.commit()


def delete(db: Database, sid: int) -> None:
    db.conn.execute("DELETE FROM smart_lists WHERE id = ?", (sid,))
    db.conn.commit()


def clean(rules: dict) -> dict:
    out = {}
    for k in RULE_KEYS:
        v = rules.get(k)
        if v in (None, "", [], 0, False):
            continue
        out[k] = v
    return out


def describe(rules: dict) -> str:
    from meinkorpus.core.i18n import tr
    parts = []
    if rules.get("query"):
        parts.append(tr("text contains" if rules.get("fulltext") else "title/abstract/notes contain") + " " + repr(rules["query"]))
    if rules.get("status"):
        parts.append(f"Status = {rules['status']}")
    if rules.get("tags_all"):
        parts.append(tr("tags: all of") + " " + ", ".join(rules["tags_all"]))
    if rules.get("tags_any"):
        parts.append(tr("tags: any of") + " " + ", ".join(rules["tags_any"]))
    if rules.get("tags_none"):
        parts.append(tr("without tags") + " " + ", ".join(rules["tags_none"]))
    if rules.get("year_from") or rules.get("year_to"):
        parts.append(f"{tr('year')} {rules.get('year_from') or '…'}–{rules.get('year_to') or '…'}")
    if rules.get("has_pdf") is not None and "has_pdf" in rules:
        parts.append(tr("with PDF") if rules["has_pdf"] else tr("without PDF"))
    if rules.get("min_rating"):
        parts.append(f"{tr('rating')} ≥ {rules['min_rating']}")
    if rules.get("min_depth"):
        parts.append(f"{tr('reading depth')} ≥ {rules['min_depth']}")
    if rules.get("list_id"):
        parts.append(f"{tr('in collection')} #{rules['list_id']}")
    if rules.get("added_days"):
        parts.append(tr("added in the last {} days").format(rules["added_days"]))
    return "; ".join(parts) or tr("all papers")


def evaluate(db: Database, rules: dict) -> list[Paper]:
    """Papers matching the rules (AND of all rules)."""
    r = clean(rules)
    kw = {
        "query": r.get("query"),
        "fulltext": bool(r.get("fulltext")),
        "status": r.get("status"),
        "year_from": r.get("year_from"),
        "year_to": r.get("year_to"),
        "list_id": r.get("list_id"),
    }
    if "has_pdf" in r:
        kw["has_pdf"] = bool(r["has_pdf"])
    tags_all = [t.lower() for t in r.get("tags_all", [])]
    if len(tags_all) == 1:
        kw["tag"] = tags_all[0]
    papers = db.list_papers(**{k: v for k, v in kw.items() if v is not None and v is not False})
    tags_any = {t.lower() for t in r.get("tags_any", [])}
    tags_none = {t.lower() for t in r.get("tags_none", [])}
    out = []
    import datetime as _dt
    facets = db.facet_counts_all() if r.get("min_depth") else {}
    cutoff = None
    if r.get("added_days"):
        cutoff = (_dt.datetime.now() - _dt.timedelta(days=int(r["added_days"]))).isoformat()
    for p in papers:
        pt = {t.lower() for t in p.tags}
        if len(tags_all) > 1 and not set(tags_all) <= pt:
            continue
        if tags_any and not (tags_any & pt):
            continue
        if tags_none and (tags_none & pt):
            continue
        if r.get("min_rating") and p.rating < int(r["min_rating"]):
            continue
        if r.get("max_rating") and p.rating > int(r["max_rating"]):
            continue
        if r.get("min_depth") and sum(1 for v in facets.get(p.id, {}).values() if v) < int(r["min_depth"]):
            continue
        if cutoff and p.added_at < cutoff:
            continue
        out.append(p)
    return out


def count(db: Database, rules: dict) -> int:
    return len(evaluate(db, rules))
