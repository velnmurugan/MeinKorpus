"""Note-making helpers: @-citations, templates, chapter bundle export."""
from __future__ import annotations

import re
from pathlib import Path

from meinkorpus.core import library
from meinkorpus.core.db import Database, Paper

CITE_RE = re.compile(r"\[(-?@[\w:.\-]+(?:\s*[;,]\s*-?@[\w:.\-]+)*)(?:,\s*([^\]]+))?\]|(?<![\w\[])@([\w:.\-]+)")

SUMMARY_TEMPLATE = """## Contribution
What is new? One or two sentences.

## Research question / aim


## Method & data
Design, sample, instruments, analysis.

## Key findings
-

## Critique
Strengths / weaknesses, validity threats.

## Relevance to my work
How does it support, contradict or extend my argument? Which claim does it feed?
"""

COLLECTION_TEMPLATE = """# {name}

## Scope of this theme
Which question does this group of papers answer?

## State of research
Synthesize: what do the papers agree on? Cite with @ (type @ to pick a paper).

## Tensions and contradictions
Where do findings diverge? Why (method, context, population)?

## Gap
What is missing — and how does my study fill it?

## Working conclusions
"""


def facet_draft(db: Database, paper_id: int, facet: str) -> str:
    """Bullet draft from highlights of one facet, with page refs. Raw material to be rewritten in own words."""
    hls = db.highlights_by_facet(paper_id, facet)
    if not hls:
        return ""
    lines = []
    for h in hls:
        t = " ".join(h["text"].split())
        lines.append(f"- {t} (p. {h['page'] + 1})" + (f" — {h['comment'].strip()}" if h["comment"] else ""))
    return "\n".join(lines) + "\n"


def summary_draft(db: Database, paper_id: int) -> str:
    """Structured draft grouped by facet — a starting point, not a summary."""
    from meinkorpus.core.db import FACETS
    parts = []
    for k, (label, _c, _f) in FACETS.items():
        d = facet_draft(db, paper_id, k)
        if d:
            from meinkorpus.core.i18n import tr
            parts.append(f"## {tr(label)}\n{d}")
    if not parts:
        return ""
    return "_Draft from highlights — rewrite in your own words._\n\n" + "\n".join(parts)


def short_cite(p: Paper, year_only: bool = False) -> str:
    from meinkorpus.core.exporters import _short_cite
    s = _short_cite(p)
    if year_only:
        return s.split("(")[-1].rstrip(")")
    return s


def cited_keys(text: str) -> list[str]:
    keys = []
    for m in CITE_RE.finditer(text):
        group = m.group(1) or ("@" + m.group(3) if m.group(3) else "")
        for k in re.split(r"[;,]", group):
            k = k.strip().lstrip("-@")
            if k and k not in keys:
                keys.append(k)
    return keys


def resolve_citations(db: Database, text: str) -> str:
    """Replace [@key] / @key with (Author, Year) for previews. Unknown keys stay marked."""
    cache: dict[str, Paper | None] = {}

    def paper(k: str) -> Paper | None:
        if k not in cache:
            cache[k] = db.paper_by_bibkey(k)
        return cache[k]

    def rep(m: re.Match) -> str:
        if m.group(3):  # bare @key -> Author (Year)
            p = paper(m.group(3))
            if not p:
                return f"**[?{m.group(3)}]**"
            c = short_cite(p)
            return c.replace(" (", " (")  # Doe et al. (2024)
        parts = []
        for k in re.split(r"[;,]", m.group(1)):
            k = k.strip()
            suppress = k.startswith("-")
            p = paper(k.lstrip("-@"))
            if not p:
                parts.append(f"?{k}")
            elif suppress:
                parts.append(short_cite(p, year_only=True))
            else:
                c = short_cite(p)
                parts.append(c.replace(" (", ", ").rstrip(")"))
        loc = f", {m.group(2).strip()}" if m.group(2) else ""
        return "(" + "; ".join(parts) + loc + ")"

    return CITE_RE.sub(rep, text)


def cited_papers(db: Database, text: str) -> list[Paper]:
    out = []
    for k in cited_keys(text):
        p = db.paper_by_bibkey(k)
        if p:
            out.append(p)
    return out


def quote_block(h: dict) -> str:
    """Markdown block quote for a highlight dict that carries bibkey/page."""
    body = " ".join(h["text"].split())
    return f'> "{body}" [@{h["bibkey"]}, p. {h["page"] + 1}]\n'


def claims_markdown(db: Database, list_id: int) -> str:
    claims = db.claims_of(list_id)
    if not claims:
        return ""
    lines = ["## Claims and evidence", "", "Entries: [@key] (warrant)", "", "| # | Claim | Supports | Contradicts | Mixed |", "|---|---|---|---|---|"]
    for i, c in enumerate(claims, 1):
        by = {"supports": [], "contradicts": [], "mixed": []}
        for pp in c["papers"]:
            by.setdefault(pp["stance"], []).append(f"[@{pp['bibkey']}]" + (f" ({pp['note']})" if pp["note"] else ""))
        lines.append(f"| {i} | {c['text'].replace('|', '/')}" + (f" — _{c['note']}_" if c["note"] else "") +
                     f" | {', '.join(by['supports'])} | {', '.join(by['contradicts'])} | {', '.join(by['mixed'])} |")
    return "\n".join(lines) + "\n"


def export_chapter_bundle(db: Database, list_id: int, folder: Path, resolved: bool = False) -> list[Path]:
    """Write <name>.md (synthesis + claims + matrix), <name>.bib (cited + collection papers), evidence.md."""
    from meinkorpus.core import exporters
    info = db.list_info(list_id)
    name = re.sub(r"[^\w\- ]+", "", info["name"]).strip().replace(" ", "_") or "chapter"
    folder.mkdir(parents=True, exist_ok=True)
    papers = db.list_papers(list_id=list_id)
    notes = db.list_notes(list_id)
    md = notes.rstrip() + "\n\n" + claims_markdown(db, list_id)
    cols, rows = exporters.review_matrix(db, papers)
    if rows:
        md += "\n## Synthesis matrix\n\n| " + " | ".join(cols) + " |\n|" + "---|" * len(cols) + "\n"
        for r in rows:
            md += "| " + " | ".join(str(r.get(c, "")).replace("|", "/").replace("\n", " ") for c in cols) + " |\n"
    if resolved:
        md = resolve_citations(db, md)
    out = [folder / f"{name}.md"]
    out[0].write_text(md, encoding="utf-8")
    cited = {p.id: p for p in cited_papers(db, md)}
    for p in papers:
        cited.setdefault(p.id, p)
    out.append(folder / f"{name}.bib")
    out[1].write_text(library.to_bibtex(list(cited.values())), encoding="utf-8")
    hls = db.highlights_for_papers([p.id for p in papers])
    if hls:
        ev = [f"# Evidence — {info['name']}", ""]
        cur = None
        for h in hls:
            if h["paper_id"] != cur:
                cur = h["paper_id"]
                ev.append(f"\n## {h['title']}\n")
            ev.append(quote_block(h) + (f"\n_{h['comment']}_\n" if h["comment"] else ""))
        out.append(folder / f"{name}_evidence.md")
        out[2].write_text("\n".join(ev), encoding="utf-8")
    exporters.export_review_matrix(db, papers, folder / f"{name}_matrix.xlsx")
    out.append(folder / f"{name}_matrix.xlsx")
    return out
