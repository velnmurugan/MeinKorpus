"""Provenance check for generated text (Traceable Text / PaperTrail style).

Each sentence of the output is matched to the evidence passage it cites (by page / bibkey).
A sentence is 'supported' if it cites a passage AND its content overlaps that passage enough
(lexical overlap of content words, plus an optional embedding similarity). Unsupported sentences are
flagged so the reader checks them before using the draft.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from paperdesk.ai.index import Chunk

CITE = re.compile(r"\[(?:@([\w:.\-]+),\s*)?p\.\s*(\d+)\]")
_STOP = set("the a an of and or to in on for with by at from as is are was were be been this that these those it its "
            "we they their our which who whom than then there here not no into over under between such also".split())


@dataclass
class Sentence:
    text: str
    cites: list[tuple[str | None, int]]   # (bibkey or None, page 1-based)
    supported: bool
    score: float
    chunk: Chunk | None


def _words(s: str) -> set[str]:
    return {w for w in re.findall(r"[a-zäöüß0-9%]{3,}", s.lower()) if w not in _STOP}


def split_sentences(text: str) -> list[str]:
    parts = []
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#") or line.startswith("###"):
            parts.append(line)
            continue
        parts.extend(s for s in re.split(r"(?<=[.!?\]])\s+(?=[A-ZÄÖÜ\"“(])", line) if s.strip())
    return parts


def check(text: str, evidence: list[Chunk], bibkeys: dict[int, str], threshold: float = 0.18) -> list[Sentence]:
    """bibkeys: paper_id -> bibkey. Returns sentences with support flags."""
    by_key: dict[tuple[str | None, int], list[Chunk]] = {}
    for c in evidence:
        k = bibkeys.get(c.paper_id)
        by_key.setdefault((k, c.page + 1), []).append(c)
        by_key.setdefault((None, c.page + 1), []).append(c)
    out: list[Sentence] = []
    for s in split_sentences(text):
        cites = [(m.group(1), int(m.group(2))) for m in CITE.finditer(s)]
        body = CITE.sub("", s).strip()
        is_prose = bool(_words(body)) and not body.startswith("#") and len(_words(body)) >= 4
        if not cites:
            out.append(Sentence(s, [], not is_prose, 0.0, None))
            continue
        best, best_chunk = 0.0, None
        sw = _words(body)
        for key in cites:
            for c in by_key.get(key, []):
                cw = _words(c.text)
                if not sw or not cw:
                    continue
                score = len(sw & cw) / len(sw)
                if score > best:
                    best, best_chunk = score, c
        out.append(Sentence(s, cites, best >= threshold, best, best_chunk))
    return out


def summary(sentences: list[Sentence]) -> tuple[int, int]:
    prose = [x for x in sentences if _words(CITE.sub("", x.text)) and len(_words(CITE.sub("", x.text))) >= 4 and not x.text.startswith("#")]
    return sum(1 for x in prose if x.supported), len(prose)


def to_html(sentences: list[Sentence]) -> str:
    html = []
    for x in sentences:
        t = x.text
        if not t:
            html.append("<br>")
            continue
        if t.startswith("###"):
            html.append(f"<h4>{_esc(t.lstrip('# '))}</h4>")
            continue
        if t.startswith("#"):
            html.append(f"<h3>{_esc(t.lstrip('# '))}</h3>")
            continue
        esc = _esc(t)
        esc = CITE.sub(lambda m: f'<span style="color:#2f6fdb">{m.group(0)}</span>', esc)
        if x.cites and not x.supported:
            html.append(f'<span style="background:#ffd6d6" title="Cited passage does not clearly support this sentence (overlap {x.score:.2f}) — verify">{esc}</span> ')
        elif not x.cites and not x.supported:
            html.append(f'<span style="background:#fff3cd" title="No source cited — verify">{esc}</span> ')
        else:
            html.append(esc + " ")
    return "".join(html)


def _esc(s: str) -> str:
    return s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
