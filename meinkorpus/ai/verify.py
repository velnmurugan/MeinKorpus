"""Provenance check for generated text (Traceable Text / PaperTrail style).

Each sentence of the output is matched to the evidence passage it cites (by page / bibkey).
A sentence is 'supported' if it cites a passage AND its content overlaps that passage enough
(lexical overlap of content words, plus an optional embedding similarity). Unsupported sentences are
flagged so the reader checks them before using the draft.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from meinkorpus.ai.index import Chunk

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


_NUM = re.compile(r"\d+(?:[.,]\d+)?%?")
_QUOTE = re.compile(r"[\"“]([^\"”]{30,})[\"”]")


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]+", " ", s.lower()).strip()


def repair_citations(text: str, evidence: list[Chunk], bibkeys: dict[int, str]) -> str:
    """If a sentence's numbers all occur in a different evidence passage than the one cited, fix the page.
    Also flag quotations that are not verbatim in any passage by appending [not verbatim]."""
    def fix_sentence(sent: str) -> str:
        cites = list(CITE.finditer(sent))
        nums = [n for n in _NUM.findall(CITE.sub("", sent)) if len(n.strip("%")) >= 2 or "." in n]
        if cites and nums:
            m = cites[-1]
            key, page = m.group(1), int(m.group(2))
            cands = [c for c in evidence if (key is None or bibkeys.get(c.paper_id) == key)]
            cited = [c for c in cands if c.page + 1 == page]
            def has_all(c):
                return all(n in c.text.replace(",", ".") or n in c.text for n in nums)
            if not any(has_all(c) for c in cited):
                better = next((c for c in cands if has_all(c)), None)
                if better is not None and better.page + 1 != page:
                    sent = sent[:m.start()] + (f"[@{key}, p. {better.page + 1}]" if key else f"[p. {better.page + 1}]") + sent[m.end():]
        for q in _QUOTE.finditer(sent):
            nq = _norm(q.group(1))
            if not any(nq in _norm(c.text) for c in evidence):
                sent = sent.replace(q.group(0), q.group(0) + " [not verbatim]", 1)
        return sent
    return "\n".join(" ".join(fix_sentence(x) for x in split_sentences(line)) if line.strip() and not line.startswith("#") else line
                     for line in text.splitlines())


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
        supported = best >= threshold and "[not verbatim]" not in s
        out.append(Sentence(s, cites, supported, best, best_chunk))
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
