"""Offline in-library citation detection.

For every paper with cached text, look at its reference section and check whether other
papers in the library are cited there (title match, or first-author + year + title words).
Creates 'cites' links flagged auto=1. Never deletes links the user made by hand.
"""
from __future__ import annotations

import re

from meinkorpus.core.db import Database, Paper

_REF_HEADS = re.compile(r"\n\s*(references|bibliography|literatur(?:verzeichnis)?|works cited|reference list)\s*\n", re.I)
_STOP = {"the", "a", "an", "of", "for", "in", "on", "and", "with", "to", "from", "by", "at", "via", "using", "towards",
         "toward", "into", "based", "approach", "study", "analysis", "learning", "model", "models", "large", "language"}


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9 ]+", " ", s.lower())


def _squash(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", "", s.lower())


def reference_text(pages: list[str]) -> str:
    full = "\n".join(pages)
    m = list(_REF_HEADS.finditer(full))
    if m:
        return full[m[-1].end():]
    # fallback: last 30 % of the text
    return full[int(len(full) * 0.7):]


def _last_name(authors: str) -> str:
    first = authors.split(";")[0].strip()
    if not first:
        return ""
    return (first.split(",")[0] if "," in first else first.split()[-1]).strip().lower()


def cites(ref_text: str, target: Paper) -> bool:
    key = _squash(target.title)
    sq = _squash(ref_text)
    if len(key) >= 25 and key in sq:
        return True
    # looser: first author's last name + year + >=3 distinctive title words within a window
    ln = _last_name(target.authors)
    if not ln or not target.year:
        return False
    words = [w for w in _norm(target.title).split() if len(w) > 3 and w not in _STOP]
    if len(words) < 3:
        return False
    norm = _norm(ref_text)
    for m in re.finditer(re.escape(ln), norm):
        window = norm[max(0, m.start() - 100): m.start() + 500]
        if str(target.year) in window and sum(w in window for w in words) >= max(3, len(words) // 2):
            return True
    return False


def citation_context(pages: list[str], target: Paper, max_len: int = 320) -> str:
    """Sentence in the body text (before the reference list) where the target is cited, e.g. '... (Doe et al., 2024)'."""
    full = "\n".join(pages)
    m = list(_REF_HEADS.finditer(full))
    body = full[:m[-1].start()] if m else full
    ln = _last_name(target.authors)
    if not ln or not target.year:
        return ""
    pat = re.compile(rf"{re.escape(ln)}[^.\n]{{0,60}}?{target.year}", re.I)
    hit = pat.search(body)
    if not hit:
        return ""
    start = max(body.rfind(". ", 0, hit.start()), body.rfind("\n", 0, hit.start()), 0)
    end = body.find(". ", hit.end())
    end = len(body) if end < 0 else end + 1
    sent = re.sub(r"\s+", " ", body[start:end]).strip(" .\n") 
    return sent[:max_len]


def detect(db: Database, paper_ids: list[int] | None = None, progress=None) -> int:
    """Scan papers (all or given ids) for citations of other library papers. Returns new links count."""
    papers = db.list_papers()
    targets = [p for p in papers if len(p.title) > 10]
    sources = [p for p in papers if (paper_ids is None or p.id in paper_ids) and p.file_path]
    existing = {(l["from_id"], l["to_id"]) for l in db.all_links() if l["relation"] == "cites"}
    new = 0
    for i, src in enumerate(sources):
        if progress:
            progress(i, len(sources), src.title)
        pages = db.text_of(src.id)
        if not pages:
            continue
        ref = reference_text(pages)
        if len(ref) < 20:
            continue
        for t in targets:
            if t.id == src.id or (src.id, t.id) in existing:
                continue
            if cites(ref, t):
                db.add_link(src.id, t.id, "cites", auto=True, context=citation_context(pages, t))
                existing.add((src.id, t.id))
                new += 1
    return new
