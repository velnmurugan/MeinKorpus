"""Duplicate finder and merge."""
from __future__ import annotations

import re
from difflib import SequenceMatcher

from meinkorpus.core.db import Database, Paper, _title_key


def _norm_title(t: str) -> str:
    return re.sub(r"[^a-z0-9 ]+", " ", t.lower()).strip()


def _first_last(p: Paper) -> str:
    a = p.first_author
    return (a.split(",")[0] if "," in a else (a.split()[-1] if a else "")).lower()


def find_duplicates(db: Database, threshold: float = 0.9) -> list[list[Paper]]:
    """Groups of probable duplicates: same DOI, same normalized title, or title similarity >= threshold
    with same first author's last name or same year."""
    papers = db.list_papers()
    parent: dict[int, int] = {p.id: p.id for p in papers}

    def find(x):
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a, b):
        parent[find(a)] = find(b)

    by_doi: dict[str, int] = {}
    by_key: dict[str, int] = {}
    for p in papers:
        if p.doi:
            d = p.doi.lower().strip()
            if d in by_doi:
                union(p.id, by_doi[d])
            by_doi.setdefault(d, p.id)
        k = _title_key(p.title)
        if len(k) >= 12:
            if k in by_key:
                union(p.id, by_key[k])
            by_key.setdefault(k, p.id)
    norms = {p.id: _norm_title(p.title) for p in papers}
    for i, a in enumerate(papers):
        for b in papers[i + 1:]:
            if find(a.id) == find(b.id):
                continue
            if abs(len(norms[a.id]) - len(norms[b.id])) > 40:
                continue
            r = SequenceMatcher(None, norms[a.id], norms[b.id]).ratio()
            if r >= threshold and (_first_last(a) == _first_last(b) or (a.year and a.year == b.year)):
                union(a.id, b.id)
    groups: dict[int, list[Paper]] = {}
    for p in papers:
        groups.setdefault(find(p.id), []).append(p)
    return [sorted(g, key=lambda p: (not p.file_path, p.added_at)) for g in groups.values() if len(g) > 1]


def merge(db: Database, keep_id: int, drop_ids: list[int]) -> None:
    """Move everything from drop papers into keep, fill empty metadata, delete drops."""
    from meinkorpus.core import library
    keep = db.get_paper(keep_id)
    for did in drop_ids:
        d = db.get_paper(did)
        if not d or did == keep_id:
            continue
        fill = {}
        for f in ("authors", "year", "venue", "doi", "abstract", "url", "keywords", "volume", "pages", "publisher"):
            if not getattr(keep, f) and getattr(d, f):
                fill[f] = getattr(d, f)
        for f in ("summary", "notes"):
            if getattr(d, f).strip():
                fill[f] = (getattr(keep, f).rstrip() + "\n\n" + getattr(d, f)).strip() if getattr(keep, f).strip() else getattr(d, f)
        if d.rating > keep.rating:
            fill["rating"] = d.rating
        if fill:
            db.update_paper(keep_id, **fill)
        db.set_tags(keep_id, sorted(set(keep.tags) | set(d.tags)))
        for lid in db.lists_of(did):
            db.add_to_list(lid, keep_id)
        c = db.conn
        same_pdf = bool(keep.file_path and d.file_path and keep.file_sha256 == d.file_sha256)
        if keep.file_path or same_pdf or not d.file_path:
            # highlights only transfer when they refer to the same file; otherwise keep them as text notes
            if same_pdf:
                c.execute("UPDATE highlights SET paper_id = ? WHERE paper_id = ?", (keep_id, did))
            else:
                c.execute("UPDATE highlights SET paper_id = ?, rects = '[]', kind = 'note' WHERE paper_id = ?", (keep_id, did))
        c.execute("UPDATE OR IGNORE paper_fields SET paper_id = ? WHERE paper_id = ?", (keep_id, did))
        c.execute("UPDATE OR IGNORE paper_links SET from_id = ? WHERE from_id = ?", (keep_id, did))
        c.execute("UPDATE OR IGNORE paper_links SET to_id = ? WHERE to_id = ?", (keep_id, did))
        c.execute("DELETE FROM paper_links WHERE from_id = to_id")
        c.execute("UPDATE OR IGNORE claim_papers SET paper_id = ? WHERE paper_id = ?", (keep_id, did))
        c.execute("UPDATE questions SET paper_id = ? WHERE paper_id = ?", (keep_id, did))
        c.execute("UPDATE sessions SET paper_id = ? WHERE paper_id = ?", (keep_id, did))
        c.execute("UPDATE tasks SET paper_id = ? WHERE paper_id = ?", (keep_id, did))
        c.commit()
        if not keep.file_path and d.file_path:
            # adopt the PDF of the dropped record
            c.execute("UPDATE papers SET file_path = '', file_sha256 = ? WHERE id = ?", (f"ref:moved{did}", did))
            c.execute("UPDATE papers SET file_path = ?, file_sha256 = ?, page_count = ? WHERE id = ?", (d.file_path, d.file_sha256, d.page_count, keep_id))
            c.execute("UPDATE paper_text SET paper_id = ? WHERE paper_id = ?", (keep_id, did))
            c.commit()
            keep = db.get_paper(keep_id)
            library.remove_paper(db, did, delete_file=False)
        else:
            library.remove_paper(db, did, delete_file=not same_pdf or True)
        keep = db.get_paper(keep_id)
