"""Split a proceedings / journal-issue PDF into one PDF per paper.

Detection uses (1) the PDF outline (bookmarks) when it has one entry per paper, otherwise (2) page heuristics:
a paper usually starts on a page that has an "Abstract" block, author e-mails or affiliations near the top, and
follows a page that contained the previous paper's reference list.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from pypdf import PdfReader, PdfWriter

from meinkorpus.core import pdfmeta

_ABSTRACT = re.compile(r"\babstract\b|\bzusammenfassung\b|\bsummary\b", re.I)
_EMAIL = re.compile(r"[\w.\-]+@[\w.\-]+\.\w+")
_AFFIL = re.compile(r"\b(universit|institute|department|faculty|college|laborator|school of|research cent)", re.I)
_REFS = re.compile(r"^\s*(references|bibliography|literatur(verzeichnis)?|works cited)\s*$", re.I | re.M)
_KEYWORDS = re.compile(r"\b(keywords|index terms|ccs concepts)\b", re.I)
_FRONT = re.compile(r"\b(table of contents|contents|preface|foreword|committee|organizing|program committee|sponsors|author index|keyword index)\b", re.I)


@dataclass
class Part:
    start: int                 # 0-based first page
    end: int                   # 0-based last page (inclusive)
    title: str = ""
    authors: str = ""
    score: int = 0
    keep: bool = True
    source: str = "heuristic"  # outline | heuristic
    pages: int = field(init=False)

    def __post_init__(self):
        self.pages = self.end - self.start + 1


def _page_texts(reader: PdfReader) -> list[str]:
    out = []
    for p in reader.pages:
        try:
            out.append(p.extract_text() or "")
        except Exception:  # noqa: BLE001
            out.append("")
    return out


def _outline_starts(reader: PdfReader) -> list[tuple[int, str]]:
    """(page, title) for top-level outline entries, if the outline looks like one entry per paper."""
    try:
        outline = reader.outline
    except Exception:  # noqa: BLE001
        return []
    starts = []
    for item in outline:
        if isinstance(item, list):
            continue
        try:
            page = reader.get_destination_page_number(item)
            title = str(item.title or "").strip()
        except Exception:  # noqa: BLE001
            continue
        if page is not None:
            starts.append((page, title))
    starts = sorted(set(starts))
    n = len(reader.pages)
    if len(starts) < 3 or len(starts) > n:
        return []
    # one entry per paper means several pages between entries on average
    if n / len(starts) < 1.5:
        return []
    return starts


def _page_score(texts: list[str], i: int) -> int:
    t = texts[i]
    head = t[:1800]
    s = 0
    if _ABSTRACT.search(t[:max(1800, len(t) // 2)]):
        s += 2
    if _EMAIL.search(head):
        s += 1
    if _AFFIL.search(head):
        s += 1
    if _KEYWORDS.search(t[:max(3000, int(len(t) * 0.6))]):
        s += 1
    if i > 0 and _REFS.search(texts[i - 1][-4000:] if len(texts[i - 1]) > 4000 else texts[i - 1]):
        s += 1
    if i > 0 and len(texts[i - 1].strip()) < 200:        # blank separator page before
        s += 1
    if len(t.strip()) < 150:
        s = 0
    return s


def detect(path: Path, min_pages: int = 2) -> list[Part]:
    reader = PdfReader(str(path))
    texts = _page_texts(reader)
    n = len(texts)
    starts: list[tuple[int, str, int, str]] = []        # page, title, score, source
    outline = _outline_starts(reader)
    if outline:
        for pg, title in outline:
            if pg < n and not _FRONT.search(title or ""):
                starts.append((pg, title, 9, "outline"))
    else:
        for i in range(n):
            sc = _page_score(texts, i)
            if sc >= 3:
                starts.append((i, "", sc, "heuristic"))
    # drop starts that would create tiny parts (continuation pages with a second abstract, e.g. German + English)
    cleaned: list[tuple[int, str, int, str]] = []
    for st in starts:
        if cleaned and st[0] - cleaned[-1][0] < min_pages and st[2] <= cleaned[-1][2]:
            continue
        if cleaned and st[0] - cleaned[-1][0] < min_pages and st[2] > cleaned[-1][2]:
            cleaned[-1] = st
            continue
        cleaned.append(st)
    if not cleaned or cleaned[0][0] != 0:
        cleaned.insert(0, (0, "", 0, "front"))
    parts: list[Part] = []
    for k, (pg, title, sc, src) in enumerate(cleaned):
        end = (cleaned[k + 1][0] - 1) if k + 1 < len(cleaned) else n - 1
        part = Part(pg, end, title=title, score=sc, source=src)
        if not part.title:
            lines = [pdfmeta._clean(l) for l in texts[pg].splitlines()]
            lines = [l for l in lines if l]
            part.title = pdfmeta._guess_title(lines)
            part.authors = pdfmeta._guess_authors(lines, part.title)
        if src == "front" or _FRONT.search(part.title or "") or part.pages < 1:
            part.keep = False
            part.source = "front matter"
        parts.append(part)
    return parts


def split(path: Path, parts: list[Part], out_dir: Path) -> list[tuple[Part, Path]]:
    reader = PdfReader(str(path))
    out_dir.mkdir(parents=True, exist_ok=True)
    out = []
    for k, part in enumerate(parts, 1):
        if not part.keep:
            continue
        w = PdfWriter()
        for i in range(part.start, part.end + 1):
            w.add_page(reader.pages[i])
        safe = re.sub(r"[^\w\- ]+", "", part.title or "")[:50].strip() or f"part{k:02d}"
        dest = out_dir / f"{path.stem[:40]}_{k:02d}_{safe}.pdf"
        with open(dest, "wb") as fh:
            w.write(fh)
        out.append((part, dest))
    return out
