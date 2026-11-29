"""Exporters. Everything writes local files only.

- BibTeX / RIS            -> reference managers, LaTeX
- CSV / XLSX table        -> the library as a spreadsheet (metadata, status, tags, lists, notes)
- Review matrix           -> paper x review-fields table (literature review synthesis)
- Markdown folder         -> one .md per paper with summary, notes, highlights (Obsidian/Notion)
- Highlights report       -> one Markdown file with every highlight grouped by paper
- JSON                    -> complete structured dump (papers, tags, lists, links, fields, highlights)
- Full backup (.zip)      -> JSON + database + all PDFs; restorable by unzipping into the data folder
"""
from __future__ import annotations

import csv
import json
import re
import zipfile
from datetime import datetime
from pathlib import Path

from meinkorpus import __version__
from meinkorpus.core import library, paths
from meinkorpus.core.db import STATUS_LABELS, Database, Paper

TABLE_COLUMNS = ["id", "title", "authors", "year", "venue", "entry_type", "doi", "url", "volume", "pages", "publisher",
                 "status", "priority", "rating", "tags", "lists", "keywords", "abstract", "summary", "notes",
                 "page_count", "has_pdf", "file", "added_at", "read_at", "updated_at"]


def _paper_row(db: Database, p: Paper, list_names: dict[int, str]) -> dict:
    lists = "; ".join(list_names.get(l, "") for l in db.lists_of(p.id))
    return {
        "id": p.id, "title": p.title, "authors": p.authors, "year": p.year or "", "venue": p.venue,
        "entry_type": p.entry_type, "doi": p.doi, "url": p.url, "volume": p.volume, "pages": p.pages,
        "publisher": p.publisher, "status": STATUS_LABELS[p.status], "priority": p.priority, "rating": p.rating,
        "tags": "; ".join(p.tags), "lists": lists, "keywords": p.keywords, "abstract": p.abstract,
        "summary": p.summary, "notes": p.notes, "page_count": p.page_count, "has_pdf": "yes" if p.file_path else "no",
        "file": p.file_path, "added_at": p.added_at, "read_at": p.read_at or "", "updated_at": p.updated_at,
    }


def table_rows(db: Database, papers: list[Paper]) -> list[dict]:
    names = {l["id"]: l["name"] for l in db.all_lists()}
    return [_paper_row(db, p, names) for p in papers]


# ---------------------------------------------------------------- CSV/XLSX
def to_csv(path: Path, rows: list[dict], columns: list[str]) -> None:
    with open(path, "w", newline="", encoding="utf-8-sig") as fh:
        w = csv.DictWriter(fh, fieldnames=columns, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)


def to_xlsx(path: Path, sheets: dict[str, tuple[list[str], list[dict]]]) -> None:
    """sheets: name -> (columns, rows). Uses openpyxl when available, else falls back to CSV per sheet."""
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Alignment, Font, PatternFill
        from openpyxl.utils import get_column_letter
    except ImportError:
        for name, (cols, rows) in sheets.items():
            to_csv(path.with_name(f"{path.stem}_{name}.csv"), rows, cols)
        return
    wb = Workbook()
    wb.remove(wb.active)
    for name, (cols, rows) in sheets.items():
        ws = wb.create_sheet(title=name[:31])
        ws.append(cols)
        for c in ws[1]:
            c.font = Font(bold=True, color="FFFFFF")
            c.fill = PatternFill("solid", fgColor="2F6FDB")
            c.alignment = Alignment(vertical="top", wrap_text=True)
        for r in rows:
            ws.append([r.get(c, "") for c in cols])
        long_cols = {"abstract", "summary", "notes", "authors", "title"}
        for i, c in enumerate(cols, 1):
            width = 60 if c in long_cols or c not in TABLE_COLUMNS else 14
            if c == "title":
                width = 50
            ws.column_dimensions[get_column_letter(i)].width = width
        for row in ws.iter_rows(min_row=2):
            for cell in row:
                cell.alignment = Alignment(vertical="top", wrap_text=True)
        ws.freeze_panes = "B2"
        ws.auto_filter.ref = ws.dimensions
    wb.save(path)


def export_table(db: Database, papers: list[Paper], path: Path) -> None:
    rows = table_rows(db, papers)
    if path.suffix.lower() == ".xlsx":
        to_xlsx(path, {"Library": (TABLE_COLUMNS, rows)})
    else:
        to_csv(path, rows, TABLE_COLUMNS)


# ----------------------------------------------------------- review matrix
def review_matrix(db: Database, papers: list[Paper]) -> tuple[list[str], list[dict]]:
    fields = db.review_fields()
    allf = db.all_fields()
    cols = ["citation", "title", "authors", "year", "venue", "tags", "status", "rating"] + fields + ["summary"]
    rows = []
    for p in papers:
        f = allf.get(p.id, {})
        row = {"citation": _short_cite(p), "title": p.title, "authors": p.authors, "year": p.year or "",
               "venue": p.venue, "tags": "; ".join(p.tags), "status": STATUS_LABELS[p.status], "rating": p.rating,
               "summary": p.summary}
        row.update({k: f.get(k, "") for k in fields})
        rows.append(row)
    return cols, rows


def export_review_matrix(db: Database, papers: list[Paper], path: Path) -> None:
    cols, rows = review_matrix(db, papers)
    if path.suffix.lower() == ".xlsx":
        to_xlsx(path, {"Review matrix": (cols, rows)})
    elif path.suffix.lower() == ".md":
        lines = ["| " + " | ".join(cols) + " |", "|" + "---|" * len(cols)]
        for r in rows:
            lines.append("| " + " | ".join(str(r.get(c, "")).replace("|", "\\|").replace("\n", " ") for c in cols) + " |")
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    else:
        to_csv(path, rows, cols)


def _short_cite(p: Paper) -> str:
    authors = [a.strip() for a in p.authors.split(";") if a.strip()]
    last = lambda a: a.split(",")[0].strip() if "," in a else a.split()[-1]
    if not authors:
        who = "n.a."
    elif len(authors) == 1:
        who = last(authors[0])
    elif len(authors) == 2:
        who = f"{last(authors[0])} & {last(authors[1])}"
    else:
        who = f"{last(authors[0])} et al."
    return f"{who} ({p.year or 'n.d.'})"


# -------------------------------------------------------------------- RIS
def to_ris(papers: list[Paper]) -> str:
    types = {"article": "JOUR", "inproceedings": "CONF", "conference": "CONF", "book": "BOOK", "incollection": "CHAP",
             "phdthesis": "THES", "mastersthesis": "THES", "techreport": "RPRT", "misc": "GEN"}
    out = []
    for p in papers:
        lines = [f"TY  - {types.get(p.entry_type, 'JOUR')}", f"TI  - {p.title}"]
        lines += [f"AU  - {a.strip()}" for a in p.authors.split(";") if a.strip()]
        if p.year:
            lines.append(f"PY  - {p.year}")
        if p.venue:
            lines.append(f"T2  - {p.venue}")
        if p.doi:
            lines.append(f"DO  - {p.doi}")
        if p.url:
            lines.append(f"UR  - {p.url}")
        if p.volume:
            lines.append(f"VL  - {p.volume}")
        if p.pages:
            sp = p.pages.split("-")[0].strip()
            lines.append(f"SP  - {sp}")
            if "-" in p.pages:
                lines.append(f"EP  - {p.pages.split('-')[-1].strip()}")
        if p.abstract:
            lines.append(f"AB  - {p.abstract}")
        lines += [f"KW  - {t}" for t in p.tags]
        if p.notes:
            lines.append("N1  - " + p.notes.replace("\n", " "))
        lines.append("ER  - ")
        out.append("\n".join(lines))
    return "\n\n".join(out) + "\n"


# ----------------------------------------------------------------- Markdown
def paper_markdown(db: Database, p: Paper) -> str:
    md = library.to_markdown(p)
    fields = db.fields_of(p.id)
    if fields:
        md += "\n## Review\n\n" + "\n".join(f"**{k}**  \n{v}\n" for k, v in fields.items() if v) + "\n"
    hls = db.highlights_of(p.id)
    if hls:
        md += "\n## Highlights\n\n" + "\n".join(
            f"- (p.{h['page'] + 1}) {'📝 ' if h['kind'] == 'note' else ''}{h['text'].strip()}"
            + (f"  \n  _{h['comment'].strip()}_" if h["comment"] else "") for h in hls) + "\n"
    links = db.links_of(p.id)
    if links:
        from meinkorpus.core.db import RELATIONS
        md += "\n## Related\n\n" + "\n".join(
            f"- {'→' if l['direction'] == 'out' else '←'} {RELATIONS.get(l['relation'], l['relation'])}: [[{_slug(l['other_title'])}]]"
            for l in links) + "\n"
    return md


def _slug(title: str) -> str:
    return re.sub(r"[^\w\- ]+", "", title).strip()[:80] or "paper"


def export_markdown_folder(db: Database, papers: list[Paper], folder: Path) -> int:
    folder.mkdir(parents=True, exist_ok=True)
    for p in papers:
        (folder / f"{_slug(p.title)}.md").write_text(paper_markdown(db, p), encoding="utf-8")
    return len(papers)


def highlights_report(db: Database, papers: list[Paper]) -> str:
    parts = [f"# Highlights report\n\n_{datetime.now():%Y-%m-%d}_ · {len(papers)} papers\n"]
    for p in papers:
        hls = db.highlights_of(p.id)
        if not hls:
            continue
        parts.append(f"\n## {_short_cite(p)} — {p.title}\n")
        for h in hls:
            parts.append(f"- (p.{h['page'] + 1}) {h['text'].strip()}" + (f"  \n  _{h['comment'].strip()}_" if h["comment"] else ""))
    return "\n".join(parts) + "\n"


# ---------------------------------------------------------------- JSON/backup
def to_json(db: Database) -> dict:
    papers = db.list_papers()
    return {
        "app": "MeinKorpus", "version": __version__, "exported_at": datetime.now().isoformat(timespec="seconds"),
        "review_fields": db.review_fields(),
        "tags": db.all_tags(),
        "lists": db.list_tree(),
        "papers": [
            {**{k: getattr(p, k) for k in p.__dataclass_fields__},
             "lists": db.lists_of(p.id), "fields": db.fields_of(p.id), "highlights": db.highlights_of(p.id)}
            for p in papers
        ],
        "links": db.all_links(),
    }


def export_json(db: Database, path: Path) -> None:
    path.write_text(json.dumps(to_json(db), ensure_ascii=False, indent=2), encoding="utf-8")


def export_backup(db: Database, path: Path, progress=None) -> int:
    """Zip: meinkorpus.json + database file + library/*.pdf. Returns number of files."""
    db.conn.execute("PRAGMA wal_checkpoint(FULL)")
    n = 0
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("meinkorpus.json", json.dumps(to_json(db), ensure_ascii=False, indent=2))
        z.write(db.path, db.path.name)
        pdfs = sorted(paths.library_dir().glob("*.pdf"))
        for i, f in enumerate(pdfs):
            if progress:
                progress(i, len(pdfs), f.name)
            z.write(f, f"library/{f.name}")
            n += 1
    return n + 2
