"""Optional online metadata lookup (Crossref by DOI, OpenAlex by title).

OFF by default. MeinKorpus is an offline tool; this module is the only code besides the loopback-only Ollama client
that opens a network connection, and it refuses to run unless the setting `online_lookup` is "1" (Paper → "Online
metadata lookup" switch). Only the DOI or the title of the one paper you ask about is sent; nothing else.
"""
from __future__ import annotations

import json
import re
import urllib.parse
import urllib.request

from meinkorpus.core.db import Database, Paper

SETTING = "online_lookup"
HOSTS = ("api.crossref.org", "api.openalex.org")
UA = "MeinKorpus/0.9 (offline reference manager; opt-in lookup)"


def enabled(db: Database) -> bool:
    return db.get_setting(SETTING, "0") == "1"


def set_enabled(db: Database, on: bool) -> None:
    db.set_setting(SETTING, "1" if on else "0")


def _get(url: str, timeout: int = 12) -> dict:
    host = urllib.parse.urlparse(url).hostname or ""
    if host not in HOSTS:
        raise RuntimeError(f"refused: {host} is not an allowed lookup host")
    req = urllib.request.Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
    with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310 (hosts whitelisted above)
        return json.loads(r.read().decode("utf-8", "replace"))


def _authors_crossref(items: list[dict]) -> str:
    out = []
    for a in items or []:
        fam, giv = a.get("family", ""), a.get("given", "")
        if fam:
            out.append(f"{fam}, {giv}".strip(", "))
        elif a.get("name"):
            out.append(a["name"])
    return "; ".join(out)


def by_doi(db: Database, doi: str) -> dict | None:
    if not enabled(db):
        raise RuntimeError("Online lookup is switched off (Paper → Online metadata lookup).")
    doi = doi.strip().lower().replace("https://doi.org/", "")
    data = _get(f"https://api.crossref.org/works/{urllib.parse.quote(doi)}")
    m = data.get("message", {})
    year = None
    for k in ("published-print", "published-online", "issued", "created"):
        parts = (m.get(k) or {}).get("date-parts") or [[None]]
        if parts and parts[0] and parts[0][0]:
            year = int(parts[0][0])
            break
    return {
        "title": " ".join(m.get("title") or [])[:400],
        "authors": _authors_crossref(m.get("author")),
        "year": year,
        "venue": " ".join(m.get("container-title") or [])[:200],
        "doi": m.get("DOI", doi),
        "volume": m.get("volume", ""),
        "pages": m.get("page", ""),
        "publisher": m.get("publisher", ""),
        "entry_type": {"journal-article": "article", "proceedings-article": "inproceedings", "book": "book",
                       "book-chapter": "incollection", "dissertation": "phdthesis"}.get(m.get("type", ""), ""),
        "abstract": re.sub(r"<[^>]+>", "", m.get("abstract", "") or "")[:4000],
        "source": "Crossref",
    }


def by_title(db: Database, title: str) -> dict | None:
    if not enabled(db):
        raise RuntimeError("Online lookup is switched off (Paper → Online metadata lookup).")
    q = urllib.parse.quote(title.strip()[:300])
    data = _get(f"https://api.openalex.org/works?search={q}&per-page=3")
    best = None
    for w in data.get("results", []):
        t = (w.get("title") or "").lower()
        if _sim(t, title.lower()) >= 0.75:
            best = w
            break
    if not best:
        return None
    auths = "; ".join(f"{a['author']['display_name']}" for a in best.get("authorships", []) if a.get("author", {}).get("display_name"))
    src = (best.get("primary_location") or {}).get("source") or {}
    doi = (best.get("doi") or "").replace("https://doi.org/", "")
    return {
        "title": best.get("title") or title,
        "authors": auths,
        "year": best.get("publication_year"),
        "venue": src.get("display_name", ""),
        "doi": doi,
        "entry_type": {"article": "article", "book": "book", "book-chapter": "incollection", "dissertation": "phdthesis"}.get(best.get("type", ""), ""),
        "abstract": _inverted(best.get("abstract_inverted_index")),
        "cited_by_count": best.get("cited_by_count"),
        "source": "OpenAlex",
    }


def _inverted(idx: dict | None) -> str:
    if not idx:
        return ""
    pos = {}
    for w, ps in idx.items():
        for p in ps:
            pos[p] = w
    return " ".join(pos[i] for i in sorted(pos))[:4000]


def _sim(a: str, b: str) -> float:
    import difflib
    return difflib.SequenceMatcher(None, re.sub(r"\W+", " ", a), re.sub(r"\W+", " ", b)).ratio()


def lookup(db: Database, p: Paper) -> dict | None:
    """Best available record for a paper: Crossref if it has a DOI, else OpenAlex by title."""
    if p.doi:
        try:
            r = by_doi(db, p.doi)
            if r and r.get("title"):
                return r
        except Exception:  # noqa: BLE001
            pass
    return by_title(db, p.title)


def diff(p: Paper, rec: dict) -> dict:
    """Fields that would change (new value differs and is non-empty)."""
    out = {}
    for k in ("title", "authors", "year", "venue", "doi", "volume", "pages", "publisher", "entry_type", "abstract"):
        new = rec.get(k)
        if new in (None, ""):
            continue
        old = getattr(p, k, None)
        if (old or "") != new and not (k == "abstract" and old):
            out[k] = (old, new)
    return out
