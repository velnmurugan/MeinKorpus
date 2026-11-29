"""Formatted citations and bibliographies via CSL (citeproc-py), fully offline.

Styles ship in meinkorpus/resources/csl/*.csl; users can drop more .csl files into
<data_dir>/csl/. Locales en-US and de-DE are bundled.
"""
from __future__ import annotations

import re
from pathlib import Path

from meinkorpus.core import paths
from meinkorpus.core.db import Paper

RES = Path(__file__).resolve().parents[1] / "resources" / "csl"
STYLE_LABELS = {
    "apa": "APA 7th", "apa-6th-edition": "APA 6th", "din-1505-2": "DIN 1505-2", "ieee": "IEEE",
    "chicago-author-date": "Chicago (author-date)", "harvard-cite-them-right": "Harvard (Cite Them Right)",
    "deutsche-gesellschaft-fur-psychologie": "DGPs (deutsch)",
}


def styles() -> list[tuple[str, str]]:
    """[(style id, label)] — bundled + user styles."""
    out = {}
    for d in (RES, paths.data_dir() / "csl"):
        if d.exists():
            for f in sorted(d.glob("*.csl")):
                out[f.stem] = STYLE_LABELS.get(f.stem, f.stem)
    return sorted(out.items(), key=lambda x: x[1])


def _style_path(style: str) -> Path:
    for d in (paths.data_dir() / "csl", RES):
        p = d / f"{style}.csl"
        if p.exists():
            return p
    raise FileNotFoundError(style)


def _csl_item(p: Paper) -> dict:
    authors = []
    for a in p.authors.split(";"):
        a = a.strip()
        if not a:
            continue
        if "," in a:
            fam, giv = [x.strip() for x in a.split(",", 1)]
        else:
            parts = a.split()
            fam, giv = parts[-1], " ".join(parts[:-1])
        authors.append({"family": fam, "given": giv})
    typemap = {"article": "article-journal", "inproceedings": "paper-conference", "conference": "paper-conference",
               "book": "book", "incollection": "chapter", "phdthesis": "thesis", "mastersthesis": "thesis",
               "techreport": "report", "misc": "document"}
    item = {"id": p.bibkey or f"p{p.id}", "type": typemap.get(p.entry_type, "article-journal"), "title": p.title}
    if authors:
        item["author"] = authors
    if p.year:
        item["issued"] = {"date-parts": [[p.year]]}
    if p.venue:
        item["container-title"] = p.venue
    if p.volume:
        item["volume"] = p.volume
    if p.pages:
        item["page"] = p.pages.replace("--", "-")
    if p.publisher:
        item["publisher"] = p.publisher
    if p.doi:
        item["DOI"] = p.doi
    if p.url:
        item["URL"] = p.url
    return item


def _engine(papers: list[Paper], style: str, locale: str):
    from citeproc import Citation, CitationItem, CitationStylesBibliography, CitationStylesStyle, formatter
    from citeproc.source.json import CiteProcJSON
    src = CiteProcJSON([_csl_item(p) for p in papers])
    st = CitationStylesStyle(str(_style_path(style)), locale=locale, validate=False)
    bib = CitationStylesBibliography(st, src, formatter.html)
    return bib, Citation, CitationItem


def format_bibliography(papers: list[Paper], style: str = "apa", locale: str = "en-US") -> list[tuple[Paper, str]]:
    """[(paper, html entry)] in the style's order."""
    if not papers:
        return []
    bib, Citation, CitationItem = _engine(papers, style, locale)
    keyed = {(p.bibkey or f"p{p.id}"): p for p in papers}
    for p in papers:
        bib.register(Citation([CitationItem(p.bibkey or f"p{p.id}")]))
    out = []
    # citeproc-py keeps registration order; sort as the style wants via bib.bibliography()
    entries = bib.bibliography()
    for key, html in zip(bib.keys, entries):
        out.append((keyed[key], _clean(str(html))))
    return out


def format_citation(papers: list[Paper], style: str = "apa", locale: str = "en-US", page: str = "") -> str:
    """In-text citation, e.g. (Doe & Roe, 2024, p. 12) — html."""
    if not papers:
        return ""
    bib, Citation, CitationItem = _engine(papers, style, locale)
    from citeproc.source import Locator
    loc = {"locator": Locator("page", page)} if page else {}
    items = [CitationItem(p.bibkey or f"p{p.id}", **loc) for p in papers]
    cit = Citation(items)
    bib.register(cit)
    return _clean(str(bib.cite(cit, lambda it: None)))


def html_to_text(html: str) -> str:
    t = re.sub(r"<[^>]+>", "", html)
    return t.replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">").replace("&#38;", "&")


def _clean(html: str) -> str:
    html = re.sub(r"\s+", " ", html).strip()
    return re.sub(r"^(\[\d+\])(?=\S)", r"\1 ", html)
