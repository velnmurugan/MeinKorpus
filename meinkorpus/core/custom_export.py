"""Customisable export: choose the papers, the content and the format.

`build_records` collects exactly the selected content per paper; the writers render those records as Markdown,
plain text, HTML, Word, a table (xlsx / csv), JSON, BibTeX or RIS.
"""
from __future__ import annotations

import csv
import html as _html
import json
import re
from datetime import datetime
from pathlib import Path

from meinkorpus.core import cite, exporters, library, metafix
from meinkorpus.core.db import FACETS, RELATIONS, STATUS_LABELS, Database, Paper

# key, label, default
CONTENT = [
    ("biblio", "Bibliographic details (authors, year, venue, DOI)", True),
    ("reference", "Formatted reference (citation style below)", False),
    ("bibkey", "Citation key (@key)", False),
    ("status", "Status, rating, priority", False),
    ("tags", "Tags", True),
    ("collections", "Collections", False),
    ("abstract", "Abstract", False),
    ("summary", "Summary", True),
    ("notes", "Notes", True),
    ("highlights", "Highlights (with page and facet)", True),
    ("comments", "Sticky notes and comments on highlights", True),
    ("review", "Key points (research question, method, findings …)", False),
    ("tasks", "Tasks", False),
    ("related", "Related papers (links)", False),
]
FORMATS = [
    ("md", "Markdown, one file (.md)", "Markdown (*.md)"),
    ("md_folder", "Markdown, one file per paper (folder — Obsidian / Notion)", ""),
    ("docx", "Word document (.docx)", "Word (*.docx)"),
    ("html", "HTML page (.html — opens in browser / Word)", "HTML (*.html)"),
    ("txt", "Plain text (.txt)", "Text (*.txt)"),
    ("xlsx", "Excel table, one row per paper (.xlsx)", "Excel (*.xlsx)"),
    ("csv", "CSV table (.csv)", "CSV (*.csv)"),
    ("json", "JSON (.json)", "JSON (*.json)"),
    ("bib", "BibTeX (.bib) — references only", "BibTeX (*.bib)"),
    ("ris", "RIS (.ris) — references only", "RIS (*.ris)"),
]
GROUPS = [("none", "No grouping (alphabetical by first author)"), ("collection", "By collection"), ("tag", "By tag"),
          ("year", "By year"), ("status", "By status")]

_TABLE_HINT = re.compile(r"\n?<!-- mk:tables [^>]*-->\s*$")


def clean_notes(md: str) -> str:
    """Notes without MeinKorpus' internal layout comment."""
    return _TABLE_HINT.sub("", md or "").rstrip() + ("\n" if (md or "").strip() else "")


def build_records(db: Database, papers: list[Paper], content: set[str], style: str = "apa") -> list[dict]:
    list_names = {l["id"]: l["name"] for l in db.list_tree()}
    refs: dict[int, str] = {}
    if "reference" in content and papers:
        try:
            refs = {p.id: cite.html_to_text(h) for p, h in cite.format_bibliography(papers, style)}
        except Exception:  # noqa: BLE001
            refs = {}
    out = []
    for p in papers:
        r: dict = {"id": p.id, "title": p.title, "first_author": metafix.last_name(p.first_author), "year": p.year,
                   "tags_list": list(p.tags), "collections_list": [list_names[i] for i in db.lists_of(p.id) if i in list_names],
                   "status_key": p.status, "sections": []}
        sec = r["sections"]            # (heading, kind, payload)   kind: kv | text | list
        if "biblio" in content:
            kv = [("Authors", p.authors), ("Year", str(p.year or "")), ("Venue", p.venue), ("DOI", p.doi), ("URL", getattr(p, "url", ""))]
            sec.append(("Details", "kv", [(k, v) for k, v in kv if v]))
        if "reference" in content:
            sec.append(("Reference", "text", refs.get(p.id) or f"{p.authors} ({p.year or 'n.d.'}). {p.title}. {p.venue}".strip()))
        if "bibkey" in content and p.bibkey:
            sec.append(("Citation key", "text", f"@{p.bibkey}"))
        if "status" in content:
            sec.append(("Status", "kv", [("Status", STATUS_LABELS.get(p.status, p.status)), ("Rating", "★" * p.rating if p.rating else "—"),
                                         ("Priority", ["—", "low", "medium", "high"][min(3, p.priority or 0)])]))
        if "tags" in content and p.tags:
            sec.append(("Tags", "text", ", ".join(p.tags)))
        if "collections" in content and r["collections_list"]:
            sec.append(("Collections", "text", ", ".join(r["collections_list"])))
        if "abstract" in content and p.abstract:
            sec.append(("Abstract", "text", p.abstract))
        if "summary" in content and p.summary.strip():
            sec.append(("Summary", "md", p.summary.strip()))
        if "notes" in content and p.notes.strip():
            sec.append(("Notes", "md", clean_notes(p.notes).strip()))
        if "highlights" in content or "comments" in content:
            items = []
            for h in db.highlights_of(p.id):
                is_note = h["kind"] in ("note", "text")
                has_comment = bool((h.get("comment") or "").strip())
                if is_note and "comments" not in content:
                    continue
                if not is_note and "highlights" not in content and not has_comment:
                    continue
                facet = FACETS[h["facet"]][0].split(" /")[0] if h.get("facet") in FACETS else ""
                text = " ".join((h["text"] or "").split())
                line = f"p. {h['page'] + 1}" + (f" [{facet}]" if facet else "") + (" [note]" if is_note else "")
                if text and ("highlights" in content or is_note):
                    line += f": {text}"
                if has_comment and "comments" in content:
                    line += f" — Comment: {h['comment'].strip()}"
                items.append(line)
            if items:
                sec.append(("Highlights and comments" if "highlights" in content else "Comments", "list", items))
        if "review" in content:
            fields = [(k, v) for k, v in db.fields_of(p.id).items() if v and v.strip()]
            if fields:
                sec.append(("Key points", "kv", fields))
        if "tasks" in content:
            tasks = [("☑ " if t["done"] else "☐ ") + t["text"] + (f" (due {t['due']})" if t.get("due") else "") for t in db.tasks_of(p.id)]
            if tasks:
                sec.append(("Tasks", "list", tasks))
        if "related" in content:
            links = [f"{'→' if l['direction'] == 'out' else '←'} {RELATIONS.get(l['relation'], l['relation'])}: {l['other_title']}" for l in db.links_of(p.id)]
            if links:
                sec.append(("Related papers", "list", links))
        out.append(r)
    out.sort(key=lambda r: (r["first_author"].lower() or "~", r["year"] or 0, r["title"].lower()))
    return out


def grouped(records: list[dict], group: str) -> list[tuple[str, list[dict]]]:
    if group == "none":
        return [("", records)]
    buckets: dict[str, list[dict]] = {}

    def add(k, r):
        buckets.setdefault(k, []).append(r)
    for r in records:
        if group == "year":
            add(str(r["year"] or "No year"), r)
        elif group == "status":
            add(STATUS_LABELS.get(r["status_key"], r["status_key"]), r)
        elif group == "tag":
            for t in (r["tags_list"] or ["(no tag)"]):
                add(t, r)
        elif group == "collection":
            for c in (r["collections_list"] or ["(no collection)"]):
                add(c, r)
    keys = sorted(buckets, key=lambda k: (k.startswith("("), k.lower()), reverse=(group == "year"))
    return [(k, buckets[k]) for k in keys]


def _head(r: dict) -> str:
    who = r["first_author"] or "Unknown"
    return f"{who} ({r['year'] or 'n.d.'}) — {r['title']}"


# ------------------------------------------------------------------ writers
def to_markdown(records: list[dict], group: str = "none", title: str = "Export") -> str:
    out = [f"# {title}", "", f"_{datetime.now():%Y-%m-%d %H:%M} · {len(records)} papers_", ""]
    for gname, recs in grouped(records, group):
        lvl = "##"
        if gname:
            out += [f"## {gname}", ""]
            lvl = "###"
        for r in recs:
            out += [f"{lvl} {_head(r)}", ""]
            out += _md_sections(r, lvl + "#")
    return "\n".join(out).rstrip() + "\n"


def _md_sections(r: dict, lvl: str) -> list[str]:
    out: list[str] = []
    for heading, kind, payload in r["sections"]:
        if kind == "kv":
            if heading == "Details":
                out += [f"**{k}:** {v}  " for k, v in payload] + [""]
            else:
                out += [f"{lvl} {heading}", ""] + [f"**{k}:** {v}  " for k, v in payload] + [""]
        elif kind == "list":
            out += [f"{lvl} {heading}", ""] + [f"- {x}" for x in payload] + [""]
        elif kind == "md":
            out += [f"{lvl} {heading}", "", payload, ""]
        else:
            out += [f"**{heading}:** {payload}", ""] if len(str(payload)) < 200 and heading != "Abstract" else [f"{lvl} {heading}", "", str(payload), ""]
    return out


def paper_markdown(r: dict) -> str:
    return "\n".join([f"# {r['title']}", ""] + _md_sections(r, "##")).rstrip() + "\n"


def to_text(records: list[dict], group: str = "none", title: str = "Export") -> str:
    out = [title.upper(), f"{datetime.now():%Y-%m-%d %H:%M} · {len(records)} papers", ""]
    for gname, recs in grouped(records, group):
        if gname:
            out += ["=" * 78, gname.upper(), "=" * 78, ""]
        for r in recs:
            out += [_head(r), "-" * min(78, len(_head(r)))]
            for heading, kind, payload in r["sections"]:
                if kind == "kv":
                    out += [f"{k}: {v}" for k, v in payload]
                elif kind == "list":
                    out += [f"{heading}:"] + [f"  - {x}" for x in payload]
                else:
                    out += [f"{heading}:", str(payload)]
                out.append("")
            out.append("")
    return "\n".join(out).rstrip() + "\n"


def _md_to_html(md: str) -> str:
    try:
        from PySide6.QtGui import QTextDocument
        d = QTextDocument()
        d.setMarkdown(md)
        h = d.toHtml()
        m = re.search(r"<body[^>]*>(.*)</body>", h, re.S)
        return m.group(1) if m else h
    except Exception:  # noqa: BLE001
        return "<p>" + _html.escape(md).replace("\n", "<br>") + "</p>"


def to_html(records: list[dict], group: str = "none", title: str = "Export") -> str:
    e = _html.escape
    out = ["<!DOCTYPE html><html><head><meta charset='utf-8'>", f"<title>{e(title)}</title>",
           "<style>body{font-family:Calibri,Arial,sans-serif;max-width:900px;margin:2em auto;line-height:1.45;color:#222}"
           "h2{border-bottom:1px solid #bbb;padding-bottom:3px;margin-top:2em}h3{margin-top:1.6em}h4{margin-bottom:.2em;color:#444}"
           "table{border-collapse:collapse}td,th{border:1px solid #444;padding:3px 8px}.meta{color:#666}</style></head><body>",
           f"<h1>{e(title)}</h1><p class='meta'>{datetime.now():%Y-%m-%d %H:%M} · {len(records)} papers</p>"]
    for gname, recs in grouped(records, group):
        h = "h2"
        if gname:
            out.append(f"<h2>{e(gname)}</h2>")
            h = "h3"
        for r in recs:
            out.append(f"<{h}>{e(_head(r))}</{h}>")
            for heading, kind, payload in r["sections"]:
                if kind == "kv":
                    out.append("<p>" + "<br>".join(f"<b>{e(k)}:</b> {e(str(v))}" for k, v in payload) + "</p>")
                elif kind == "list":
                    out.append(f"<h4>{e(heading)}</h4><ul>" + "".join(f"<li>{e(x)}</li>" for x in payload) + "</ul>")
                elif kind == "md":
                    out.append(f"<h4>{e(heading)}</h4>" + _md_to_html(payload))
                else:
                    out.append(f"<h4>{e(heading)}</h4><p>{e(str(payload))}</p>")
    out.append("</body></html>")
    return "\n".join(out)


def to_docx(records: list[dict], path: Path, group: str = "none", title: str = "Export") -> None:
    import docx
    d = docx.Document()
    d.add_heading(title, 0)
    d.add_paragraph(f"{datetime.now():%Y-%m-%d %H:%M} · {len(records)} papers")
    for gname, recs in grouped(records, group):
        lvl = 1
        if gname:
            d.add_heading(gname, 1)
            lvl = 2
        for r in recs:
            d.add_heading(_head(r), lvl)
            for heading, kind, payload in r["sections"]:
                if kind == "kv":
                    if heading != "Details":
                        d.add_heading(heading, lvl + 1)
                    for k, v in payload:
                        par = d.add_paragraph()
                        par.add_run(f"{k}: ").bold = True
                        par.add_run(str(v))
                elif kind == "list":
                    d.add_heading(heading, lvl + 1)
                    for x in payload:
                        d.add_paragraph(x, style="List Bullet")
                elif kind == "md":
                    d.add_heading(heading, lvl + 1)
                    markdown_into_docx(d, payload)
                else:
                    d.add_heading(heading, lvl + 1)
                    d.add_paragraph(str(payload))
    d.save(str(path))


def markdown_into_docx(d, md: str, base: Path | None = None) -> None:
    """Small Markdown → Word converter: headings, lists, check boxes, quotes, tables, images, bold/italic/code."""
    lines = clean_notes(md).splitlines()
    i = 0

    def runs(par, text):
        for part in re.split(r"(\*\*[^*]+\*\*|\*[^*]+\*|`[^`]+`|~~[^~]+~~)", text):
            if not part:
                continue
            if part.startswith("**"):
                par.add_run(part[2:-2]).bold = True
            elif part.startswith("~~"):
                par.add_run(part[2:-2]).font.strike = True
            elif part.startswith("*"):
                par.add_run(part[1:-1]).italic = True
            elif part.startswith("`"):
                par.add_run(part[1:-1]).font.name = "Consolas"
            else:
                par.add_run(part.replace("\\[", "[").replace("\\]", "]"))
    while i < len(lines):
        l = lines[i]
        s = l.strip()
        if not s:
            i += 1
            continue
        if s.startswith("|") and i + 1 < len(lines) and re.match(r"^\s*\|?[\s:\-|]+\|?\s*$", lines[i + 1]):
            rows = []
            while i < len(lines) and lines[i].strip().startswith("|"):
                if not re.match(r"^\s*\|?[\s:\-|]+\|?\s*$", lines[i]):
                    rows.append([c.strip() for c in lines[i].strip().strip("|").split("|")])
                i += 1
            if rows:
                t = d.add_table(rows=len(rows), cols=max(len(r) for r in rows))
                t.style = "Table Grid"
                for ri, row in enumerate(rows):
                    for ci, cell in enumerate(row):
                        t.cell(ri, ci).text = cell
                        if ri == 0:
                            for rr in t.cell(ri, ci).paragraphs[0].runs:
                                rr.bold = True
            continue
        m = re.match(r"^(#{1,6})\s+(.*)$", s)
        if m:
            d.add_heading(m.group(2), min(4, len(m.group(1)) + 1))
        elif (m := re.match(r"^!\[[^\]]*\]\(([^)]+)\)", s)):
            p = Path(m.group(1).replace("file:///", ""))
            if not p.is_absolute() and base:
                p = base / p
            try:
                from docx.shared import Cm
                d.add_picture(str(p), width=Cm(15))
            except Exception:  # noqa: BLE001
                d.add_paragraph(f"[image: {m.group(1)}]")
        elif (m := re.match(r"^[-*+]\s+\[( |x|X)\]\s+(.*)$", s)):
            runs(d.add_paragraph(style="List Bullet"), ("☑ " if m.group(1).lower() == "x" else "☐ ") + m.group(2))
        elif (m := re.match(r"^[-*+]\s+(.*)$", s)):
            runs(d.add_paragraph(style="List Bullet"), m.group(1))
        elif (m := re.match(r"^\d+[.)]\s+(.*)$", s)):
            runs(d.add_paragraph(style="List Number"), m.group(1))
        elif s.startswith(">"):
            par = d.add_paragraph()
            try:
                par.style = "Intense Quote"
            except Exception:  # noqa: BLE001
                pass
            runs(par, s.lstrip("> ").strip())
        else:
            buf = [s]
            while i + 1 < len(lines) and lines[i + 1].strip() and not re.match(r"^(#{1,6}\s|[-*+]\s|\d+[.)]\s|>|\||!\[)", lines[i + 1].strip()):
                i += 1
                buf.append(lines[i].strip())
            runs(d.add_paragraph(), " ".join(buf))
        i += 1


def to_rows(records: list[dict]) -> tuple[list[str], list[dict]]:
    cols = ["First author", "Year", "Title"]
    rows = []
    for r in records:
        row = {"First author": r["first_author"], "Year": r["year"] or "", "Title": r["title"]}
        for heading, kind, payload in r["sections"]:
            if kind == "kv":
                for k, v in payload:
                    if k in ("Year",):
                        continue
                    row[k] = v
            elif kind == "list":
                row[heading] = "\n".join(f"• {x}" for x in payload)
            else:
                row[heading] = str(payload)
        for k in row:
            if k not in cols:
                cols.append(k)
        rows.append(row)
    return cols, rows


def export(db: Database, papers: list[Paper], content: set[str], fmt: str, path: Path, group: str = "none",
           style: str = "apa", title: str = "MeinKorpus export") -> int:
    """Write the export; returns the number of files written."""
    path = Path(path)
    if fmt == "bib":
        path.write_text(library.to_bibtex(papers), encoding="utf-8")
        return 1
    if fmt == "ris":
        path.write_text(exporters.to_ris(papers), encoding="utf-8")
        return 1
    recs = build_records(db, papers, content, style)
    if fmt == "md":
        path.write_text(to_markdown(recs, group, title), encoding="utf-8")
    elif fmt == "txt":
        path.write_text(to_text(recs, group, title), encoding="utf-8")
    elif fmt == "html":
        path.write_text(to_html(recs, group, title), encoding="utf-8")
    elif fmt == "docx":
        to_docx(recs, path, group, title)
    elif fmt == "json":
        path.write_text(json.dumps([{"title": r["title"], "first_author": r["first_author"], "year": r["year"],
                                     **{h: (dict(p) if k == "kv" else p) for h, k, p in r["sections"]}} for r in recs],
                                   ensure_ascii=False, indent=2), encoding="utf-8")
    elif fmt in ("xlsx", "csv"):
        cols, rows = to_rows(recs)
        if fmt == "csv":
            with open(path, "w", newline="", encoding="utf-8-sig") as fh:
                w = csv.DictWriter(fh, fieldnames=cols, extrasaction="ignore")
                w.writeheader()
                w.writerows(rows)
        else:
            exporters.to_xlsx(path, {"Export": (cols, rows)})
    elif fmt == "md_folder":
        path.mkdir(parents=True, exist_ok=True)
        n = 0
        for r in recs:
            name = re.sub(r"[^\w\- ]+", "", f"{r['first_author'] or 'Unknown'} {r['year'] or 'nd'} {r['title']}")[:90].strip() or f"paper_{r['id']}"
            (path / f"{name}.md").write_text(paper_markdown(r), encoding="utf-8")
            n += 1
        return n
    else:
        raise ValueError(fmt)
    return 1
