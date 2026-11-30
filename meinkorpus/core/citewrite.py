"""Cite while you write, offline.

Write `[@key]`, `[@key, p. 12]`, `[@a; @b]` or `@key` into any document (Word, Markdown, LaTeX, plain text).
`build()` then replaces those markers with formatted in-text citations in a CSL style and appends a reference list —
the same job Zotero's / Citavi's Word add-in does, without an add-in. For LaTeX, `bib_subset()` writes the .bib.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from meinkorpus.core import cite, library, notes
from meinkorpus.core.db import Database, Paper

NUMERIC_STYLES = ("ieee", "vancouver", "nature", "acm", "din-1505-2-numeric")


@dataclass
class Scan:
    path: Path
    keys: list[str]                            # in order of first appearance
    resolved: dict[str, Paper] = field(default_factory=dict)
    unresolved: list[str] = field(default_factory=list)
    n_citations: int = 0


def keys_in(text: str) -> list[str]:
    seen: list[str] = []
    for m in notes.CITE_RE.finditer(text):
        ks = [m.group(3)] if m.group(3) else [k.strip().lstrip("-@") for k in re.split(r"[;,]", m.group(1))]
        for k in ks:
            k = k.strip()
            if k and k not in seen:
                seen.append(k)
    return seen


def read_text(path: Path) -> str:
    if path.suffix.lower() == ".docx":
        import docx
        d = docx.Document(str(path))
        parts = [p.text for p in d.paragraphs]
        for t in d.tables:
            for row in t.rows:
                for c in row.cells:
                    parts.append(c.text)
        return "\n".join(parts)
    return path.read_text(encoding="utf-8", errors="replace")


def scan(db: Database, path: Path) -> Scan:
    text = read_text(path)
    keys = keys_in(text)
    sc = Scan(path, keys, n_citations=len(list(notes.CITE_RE.finditer(text))))
    for k in keys:
        p = db.paper_by_bibkey(k)
        if p:
            sc.resolved[k] = p
        else:
            sc.unresolved.append(k)
    return sc


# ------------------------------------------------------------------ rendering
def _in_text(db: Database, m: re.Match, style: str, locale: str, numbers: dict[str, int] | None) -> str:
    """Formatted replacement for one citation marker."""
    if m.group(3):                                  # bare @key → narrative: Doe et al. (2024)
        p = db.paper_by_bibkey(m.group(3))
        if not p:
            return m.group(0)
        if numbers is not None:
            return f"{notes.short_cite(p, year_only=False).split(' (')[0]} [{numbers[p.bibkey]}]"
        return notes.short_cite(p)
    papers, suppress = [], False
    for k in re.split(r"[;,]", m.group(1)):
        k = k.strip()
        suppress = suppress or k.startswith("-")
        p = db.paper_by_bibkey(k.lstrip("-@"))
        if p:
            papers.append(p)
    if not papers:
        return m.group(0)
    loc = (m.group(2) or "").strip()
    if numbers is not None:
        nums = sorted(numbers[p.bibkey] for p in papers)
        s = "[" + ", ".join(str(n) for n in nums) + (f", {loc}" if loc else "") + "]"
        return s
    page = re.sub(r"^(p+\.?|pp\.?|s\.|seite)\s*", "", loc, flags=re.I) if loc else ""
    try:
        html = cite.format_citation(papers, style, locale, page=page)
        txt = cite.html_to_text(html)
        if suppress and txt.startswith("("):
            # author-suppressed: (2024) — keep only year part of the first author
            txt = "(" + txt.split(", ", 1)[-1] if ", " in txt else txt
        return txt
    except Exception:  # noqa: BLE001
        return notes.resolve_citations(db, m.group(0))


def render_text(db: Database, text: str, style: str = "apa", locale: str = "en-US") -> tuple[str, list[tuple[Paper, str]]]:
    """Replace markers in plain text/Markdown; returns (new text, [(paper, reference entry text)])."""
    keys = keys_in(text)
    papers = [db.paper_by_bibkey(k) for k in keys]
    papers = [p for p in papers if p]
    numeric = style in NUMERIC_STYLES
    numbers = {p.bibkey: i + 1 for i, p in enumerate(papers)} if numeric else None
    new = notes.CITE_RE.sub(lambda m: _in_text(db, m, style, locale, numbers), text)
    entries: list[tuple[Paper, str]] = []
    if papers:
        try:
            if numeric:
                for p in papers:
                    e = cite.format_bibliography([p], style, locale)[0][1]
                    e = re.sub(r"^\[\d+\]\s*", "", cite.html_to_text(e))
                    entries.append((p, f"[{numbers[p.bibkey]}] {e}"))
            else:
                entries = [(p, cite.html_to_text(h)) for p, h in cite.format_bibliography(papers, style, locale)]
        except Exception:  # noqa: BLE001
            entries = [(p, library.to_markdown(p).strip()) for p in papers]
    return new, entries


def build(db: Database, src: Path, style: str = "apa", locale: str = "en-US", heading: str = "References",
          out: Path | None = None) -> tuple[Path, Scan]:
    """Write <name>_cited.<ext> with formatted citations and a reference list."""
    sc = scan(db, src)
    out = out or src.with_name(f"{src.stem}_cited{src.suffix}")
    if src.suffix.lower() == ".docx":
        _build_docx(db, src, out, style, locale, heading)
    else:
        text = read_text(src)
        new, entries = render_text(db, text, style, locale)
        if entries:
            sep = "\n\n" if not new.endswith("\n") else "\n"
            md = src.suffix.lower() in (".md", ".markdown", ".txt", "")
            new += sep + (f"## {heading}\n\n" if md else f"{heading}\n\n") + "\n\n".join(e for _, e in entries) + "\n"
        out.write_text(new, encoding="utf-8")
    return out, sc


def _build_docx(db: Database, src: Path, out: Path, style: str, locale: str, heading: str) -> None:
    import docx
    d = docx.Document(str(src))
    full = read_text(src)
    keys = keys_in(full)
    papers = [p for p in (db.paper_by_bibkey(k) for k in keys) if p]
    numeric = style in NUMERIC_STYLES
    numbers = {p.bibkey: i + 1 for i, p in enumerate(papers)} if numeric else None

    def fix_paragraph(par):
        if not notes.CITE_RE.search(par.text):
            return
        # try run-by-run first (keeps formatting); fall back to rewriting the paragraph text
        done = False
        for r in par.runs:
            if notes.CITE_RE.search(r.text):
                r.text = notes.CITE_RE.sub(lambda m: _in_text(db, m, style, locale, numbers), r.text)
                done = True
        if notes.CITE_RE.search(par.text):      # marker split across runs
            txt = notes.CITE_RE.sub(lambda m: _in_text(db, m, style, locale, numbers), par.text)
            for r in par.runs[1:]:
                r.text = ""
            if par.runs:
                par.runs[0].text = txt
            else:
                par.add_run(txt)
            done = True
        return done

    for par in d.paragraphs:
        fix_paragraph(par)
    for t in d.tables:
        for row in t.rows:
            for c in row.cells:
                for par in c.paragraphs:
                    fix_paragraph(par)
    if papers:
        _, entries = render_text(db, " ".join(f"[@{p.bibkey}]" for p in papers), style, locale)
        try:
            d.add_heading(heading, level=1)
        except Exception:  # noqa: BLE001
            d.add_paragraph(heading)
        for _, e in entries:
            d.add_paragraph(e)
    d.save(str(out))


def bib_subset(db: Database, keys: list[str]) -> str:
    papers = [p for p in (db.paper_by_bibkey(k) for k in keys) if p]
    return library.to_bibtex(papers)
