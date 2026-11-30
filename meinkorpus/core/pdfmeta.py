"""Extract title / authors / year / DOI / abstract from a PDF, fully offline.

Strategy (best effort, user can always edit afterwards):
1. PDF metadata fields (/Title, /Author) if they look real.
2. Fallback heuristics on first-page text: the longest early line block is
   usually the title; a line with several comma-separated proper names is
   the author line; a DOI regex; an "Abstract" paragraph.
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from pathlib import Path

from pypdf import PdfReader

DOI_RE = re.compile(r"\b(10\.\d{4,9}/[-._;()/:A-Za-z0-9]+)", re.I)
YEAR_RE = re.compile(r"\b(19[5-9]\d|20[0-4]\d)\b")
ARXIV_RE = re.compile(r"arXiv:(\d{4}\.\d{4,5})", re.I)

_BAD_TITLES = {"untitled", "microsoft word", "pdf", "title", "paper", "document"}


@dataclass
class PdfInfo:
    title: str = ""
    authors: str = ""
    year: int | None = None
    doi: str = ""
    abstract: str = ""
    page_count: int = 0
    first_page_text: str = ""


def sha256_of(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def extract(path: Path) -> PdfInfo:
    info = PdfInfo()
    try:
        reader = PdfReader(str(path))
    except Exception:
        info.title = path.stem
        return info
    info.page_count = len(reader.pages)

    # --- 1. metadata
    meta = reader.metadata or {}
    title = _clean(str(meta.get("/Title", "") or ""))
    author = _clean(str(meta.get("/Author", "") or ""))
    if _looks_like_title(title, path):
        info.title = title
    if (author and len(author) > 3 and not re.search(r"\.(doc|tex|pdf)$", author, re.I)
            and author.lower() not in {"anonymous", "unknown", "user", "admin", "author", "administrator"}):
        info.authors = _normalize_authors(author)

    # --- 2. first-page text heuristics
    text = ""
    try:
        for i in range(min(2, info.page_count)):
            text += (reader.pages[i].extract_text() or "") + "\n"
    except Exception:
        pass
    info.first_page_text = text
    lines = [_clean(l) for l in text.splitlines()]
    lines = [l for l in lines if l]

    if not info.title:
        info.title = _guess_title(lines) or path.stem
    if not info.authors:
        info.authors = _guess_authors(lines, info.title)

    m = DOI_RE.search(text)
    if m:
        info.doi = m.group(1).rstrip(".,;)")
    ym = YEAR_RE.findall(text[:3000])
    if ym:
        # most frequent plausible year in the header region
        info.year = int(max(set(ym), key=ym.count))
    elif (am := ARXIV_RE.search(text)):
        info.year = 2000 + int(am.group(1)[:2])

    # second opinion from the first-page layout heuristics (title block / author lines / date stamps)
    from meinkorpus.core import metafix
    t, a = metafix.guess_title_authors(text)
    if t and not metafix.title_problem(t):
        cur = info.title or ""
        if not cur or cur == path.stem or metafix.title_problem(cur) or (t.lower().startswith(cur.lower().rstrip("*∗ ")) and len(t) > len(cur) + 3):
            info.title = t
    if a and metafix.plausible_authors(a):
        same_first = metafix.last_name(info.authors.split(";")[0]).lower() == metafix.last_name(a.split(";")[0]).lower() if info.authors else False
        if not metafix.plausible_authors(info.authors) or (same_first and len(metafix.split_authors(a)) > len(metafix.split_authors(info.authors))):
            info.authors = a
    if info.authors and not metafix.plausible_authors(info.authors):
        info.authors = ""
    y, strong = metafix.year_with_confidence(text)
    if y and (strong or not info.year):
        info.year = y
    if info.year and metafix.year_problem(info.year):
        info.year = None
    if not text.strip():
        fn = metafix.from_filename(path.stem)
        if fn:
            info.title, info.authors, info.year = fn["title"], fn["authors"], fn["year"]
    info.abstract = _guess_abstract(text)
    return info


def page_texts(path: Path) -> list[str]:
    """Plain text per page (for offline full-text search and citation detection)."""
    try:
        reader = PdfReader(str(path))
        return [(pg.extract_text() or "") for pg in reader.pages]
    except Exception:
        return []


# ----------------------------------------------------------------- helpers
def _clean(s: str) -> str:
    return re.sub(r"\s+", " ", s).strip()


def _looks_like_title(t: str, path: Path) -> bool:
    if not t or len(t) < 8 or len(t) > 300:
        return False
    low = t.lower()
    if low in _BAD_TITLES or low.startswith(("microsoft word", "untitled")):
        return False
    if low == path.stem.lower() or re.search(r"\.(tex|docx?|pdf|dvi|vp|ps|indd|qxd|fm|odt|rtf|pptx?)$", low):
        return False
    if re.fullmatch(r"[\d\W_]+", t):
        return False
    if " " not in t.strip():                         # 'JLS1303', 'inr-019', 'manuscript_final'
        return False
    if re.match(r"^(proceedings|untitled|slide|draft|final|manuscript|paper\s*\d*|arxiv|doi)\b", low):
        return False
    if re.match(r"^[a-z]{1,6}[\-_ ]?\d{2,}", low) or re.search(r"\b(template|camera[- ]ready|copyright form)\b", low):
        return False
    return True


def looks_like_title(t: str, path: Path | None = None) -> bool:
    """Public: does this stored title look like a real title (not PDF metadata junk)?"""
    return _looks_like_title(t, path or Path("x.pdf"))


def _guess_title(lines: list[str]) -> str:
    """Pick the first substantial line(s) before the author line as title."""
    cand: list[str] = []
    for l in lines[:15]:
        low = l.lower()
        if any(k in low for k in ("abstract", "arxiv", "doi", "@", "university", "copyright", "©", "proceedings", "journal of")):
            if cand:
                break
            continue
        if len(l) < 6 or re.fullmatch(r"[\d\W_]+", l):
            continue
        if _is_author_line(l):
            if cand:
                break
            continue
        cand.append(l)
        if sum(len(c) for c in cand) > 120:
            break
    title = " ".join(cand).strip()
    return title[:300]


def _is_author_line(l: str) -> bool:
    if "@" in l or len(l) > 200:
        return False
    parts = [p.strip() for p in re.split(r",|\band\b|&|;", l) if p.strip()]
    if len(parts) < 1:
        return False
    names = 0
    for p in parts:
        p = re.sub(r"[\d\*†‡§¶]+", "", p).strip()
        words = p.split()
        if 2 <= len(words) <= 4 and all(w[:1].isupper() or w in ("van", "von", "de", "der", "da", "di") for w in words):
            names += 1
    return names >= 1 and names >= len(parts) * 0.6 and (names >= 2 or len(parts) == 1 and len(l.split()) <= 4)


def _guess_authors(lines: list[str], title: str) -> str:
    started = not title
    for l in lines[:25]:
        if not started:
            if l and l in title:
                started = True
            continue
        if _is_author_line(l):
            return _normalize_authors(l)
        if "abstract" in l.lower():
            break
    return ""


def _normalize_authors(s: str) -> str:
    s = re.sub(r"[\d\*†‡§¶]+", "", s)
    from meinkorpus.core import metafix
    parts = [metafix.clean_name(p) for p in re.split(r",|\band\b|&|;", s) if p.strip(" ,")]
    return "; ".join(p for p in parts if p)


def _guess_abstract(text: str) -> str:
    m = re.search(r"abstract[\s:.\-—]*\n?(.{200,2500}?)(?:\n\s*\n|\b(?:1\.?\s+)?introduction\b|\bkeywords?\b|\bindex terms\b)", text, re.I | re.S)
    if not m:
        return ""
    return _clean(m.group(1))[:2500]
