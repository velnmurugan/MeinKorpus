"""Importers: BibTeX (.bib), RIS (.ris), CSV, Zotero exports. All read local files only.

Each parser returns a list of Entry dicts with normalized keys:
  title, authors ("Last, First; Last, First"), year, venue, doi, abstract, url, keywords,
  entry_type, bibkey, volume, pages, publisher, files (list of local PDF paths), tags (list),
  notes, collections (list of names)
"""
from __future__ import annotations

import csv
import re
from pathlib import Path

from meinkorpus.core import library
from meinkorpus.core.db import Database

Entry = dict


# ----------------------------------------------------------------- BibTeX
_LATEX_MAP = {
    r"\'a": "á", r"\'e": "é", r"\'i": "í", r"\'o": "ó", r"\'u": "ú", r'\"a': "ä", r'\"o': "ö", r'\"u': "ü",
    r'\"A': "Ä", r'\"O': "Ö", r'\"U': "Ü", r"\ss": "ß", r"\`e": "è", r"\^e": "ê", r"\~n": "ñ", r"\c{c}": "ç",
    r"\&": "&", r"\%": "%", r"\_": "_", r"\#": "#", "--": "–", "---": "—", r"\textendash": "–", r"\textemdash": "—",
}


def _delatex(s: str) -> str:
    for k, v in _LATEX_MAP.items():
        s = s.replace(k, v)
    s = re.sub(r"\\[a-zA-Z]+\{([^}]*)\}", r"\1", s)     # \emph{x} -> x
    s = s.replace("{", "").replace("}", "").replace("~", " ")
    return re.sub(r"\s+", " ", s).strip()


def _bib_authors(s: str) -> str:
    parts = [p.strip() for p in re.split(r"\s+and\s+", s) if p.strip()]
    out = []
    for p in parts:
        if "," in p:
            out.append(_delatex(p))
        else:  # "First Last" -> "Last, First"
            w = _delatex(p).split()
            out.append(f"{w[-1]}, {' '.join(w[:-1])}" if len(w) > 1 else _delatex(p))
    return "; ".join(out)


def parse_bibtex(text: str) -> list[Entry]:
    entries: list[Entry] = []
    for m in re.finditer(r"@(\w+)\s*\{\s*([^,\s]*)\s*,", text):
        etype = m.group(1).lower()
        if etype in ("comment", "preamble", "string"):
            continue
        # find the balanced closing brace
        i, depth = m.end(), 1
        while i < len(text) and depth:
            depth += {"{": 1, "}": -1}.get(text[i], 0)
            i += 1
        body = text[m.end():i - 1]
        fields: dict[str, str] = {}
        for fm in re.finditer(r"(\w+)\s*=\s*(\{(?:[^{}]|\{[^{}]*\})*\}|\"[^\"]*\"|[^,\n]+)\s*,?", body):
            k = fm.group(1).lower()
            v = fm.group(2).strip()
            if v[:1] in "{\"":
                v = v[1:-1]
            fields[k] = v
        if not fields.get("title"):
            continue
        year = re.search(r"\d{4}", fields.get("year", "") or fields.get("date", ""))
        files = []
        for f in re.split(r";", fields.get("file", "")):
            # Zotero: "Full Text PDF:C\:\\path\\x.pdf:application/pdf" or just a path
            seg = [p for p in re.split(r"(?<!\\):", f) if p]
            cand = next((p.replace("\\:", ":").replace("\\\\", "\\") for p in seg if p.lower().replace("\\:", ":").endswith(".pdf")), "")
            if cand:
                files.append(cand)
        entries.append(Entry(
            title=_delatex(fields.get("title", "")),
            authors=_bib_authors(fields.get("author", "") or fields.get("editor", "")),
            year=int(year.group()) if year else None,
            venue=_delatex(fields.get("journal") or fields.get("booktitle") or fields.get("publisher", "") or ""),
            doi=fields.get("doi", "").strip(),
            abstract=_delatex(fields.get("abstract", "")),
            url=fields.get("url", "").strip(),
            keywords=_delatex(fields.get("keywords", "")),
            entry_type=etype,
            bibkey=m.group(2),
            volume=fields.get("volume", ""),
            pages=_delatex(fields.get("pages", "")),
            publisher=_delatex(fields.get("publisher", "")),
            files=files,
            tags=[t.strip() for t in re.split(r"[,;]", _delatex(fields.get("keywords", ""))) if t.strip()],
            notes=_delatex(fields.get("note", "") or fields.get("annote", "")),
            collections=[],
        ))
    return entries


# -------------------------------------------------------------------- RIS
def parse_ris(text: str) -> list[Entry]:
    entries: list[Entry] = []
    cur: dict[str, list[str]] = {}
    for line in text.splitlines():
        m = re.match(r"^([A-Z][A-Z0-9])\s{2}-\s?(.*)$", line.strip("\ufeff"))
        if not m:
            continue
        tag, val = m.group(1), m.group(2).strip()
        if tag == "ER":
            if cur:
                entries.append(_ris_entry(cur))
            cur = {}
        else:
            cur.setdefault(tag, []).append(val)
    if cur:
        entries.append(_ris_entry(cur))
    return [e for e in entries if e["title"]]


def _ris_entry(f: dict[str, list[str]]) -> Entry:
    g = lambda *keys: next((f[k][0] for k in keys if f.get(k)), "")
    year = re.search(r"\d{4}", g("PY", "Y1", "DA"))
    authors = "; ".join(a for k in ("AU", "A1", "A2") for a in f.get(k, []))
    kws = [k for k in f.get("KW", []) if k]
    types = {"JOUR": "article", "CONF": "inproceedings", "CPAPER": "inproceedings", "BOOK": "book", "CHAP": "incollection", "THES": "phdthesis", "RPRT": "techreport"}
    files = [p for p in f.get("L1", []) + f.get("L2", []) if p.lower().endswith(".pdf")]
    return Entry(
        title=g("TI", "T1"), authors=authors, year=int(year.group()) if year else None,
        venue=g("JO", "JF", "T2", "BT"), doi=g("DO"), abstract=" ".join(f.get("AB", []) + f.get("N2", [])),
        url=g("UR"), keywords=", ".join(kws), entry_type=types.get(g("TY"), "article"), bibkey=g("ID"),
        volume=g("VL"), pages="-".join(x for x in (g("SP"), g("EP")) if x), publisher=g("PB"),
        files=files, tags=kws, notes=" ".join(f.get("N1", [])), collections=[],
    )


# -------------------------------------------------------------------- CSV
_CSV_ALIASES = {
    "title": ["title", "titel", "name", "paper"],
    "authors": ["authors", "author", "autor", "autoren", "creators"],
    "year": ["year", "jahr", "publication year", "date"],
    "venue": ["venue", "journal", "publication title", "booktitle", "conference", "source"],
    "doi": ["doi"],
    "abstract": ["abstract", "abstract note", "zusammenfassung"],
    "url": ["url", "link"],
    "keywords": ["keywords", "manual tags", "tags", "schlagwörter", "schlagworte"],
    "notes": ["notes", "note", "summary", "notizen", "extra"],
    "status": ["status"],
    "file": ["file", "file attachments", "pdf", "path"],
    "collections": ["collections", "list", "lists", "folder"],
    "entry_type": ["item type", "type"],
    "volume": ["volume"],
    "pages": ["pages"],
    "publisher": ["publisher"],
}


def csv_headers(path: Path) -> list[str]:
    with open(path, newline="", encoding="utf-8-sig") as fh:
        return next(csv.reader(fh), [])


def guess_mapping(headers: list[str]) -> dict[str, str]:
    """Our field -> CSV column header."""
    low = {h.lower().strip(): h for h in headers}
    out = {}
    for field, aliases in _CSV_ALIASES.items():
        for a in aliases:
            if a in low:
                out[field] = low[a]
                break
    return out


def parse_csv(path: Path, mapping: dict[str, str] | None = None) -> list[Entry]:
    with open(path, newline="", encoding="utf-8-sig") as fh:
        rows = list(csv.DictReader(fh))
    if not rows:
        return []
    mapping = mapping or guess_mapping(list(rows[0].keys()))
    out: list[Entry] = []
    for r in rows:
        get = lambda k: (r.get(mapping[k], "") or "").strip() if k in mapping else ""
        if not get("title"):
            continue
        year = re.search(r"\d{4}", get("year"))
        kws = [t.strip() for t in re.split(r"[;,]", get("keywords")) if t.strip()]
        status = get("status").lower().replace(" ", "_")
        status = {"to_read": "to_read", "toread": "to_read", "unread": "to_read", "reading": "reading", "read": "read", "done": "read", "gelesen": "read"}.get(status, "")
        out.append(Entry(
            title=get("title"), authors=get("authors").replace(" and ", "; "), year=int(year.group()) if year else None,
            venue=get("venue"), doi=get("doi"), abstract=get("abstract"), url=get("url"), keywords=get("keywords"),
            entry_type=(get("entry_type") or "article").lower().replace(" ", ""), bibkey="", volume=get("volume"),
            pages=get("pages"), publisher=get("publisher"),
            files=[f.strip() for f in get("file").split(";") if f.strip().lower().endswith(".pdf")],
            tags=kws, notes=get("notes"), collections=[c.strip() for c in get("collections").split(";") if c.strip()],
            status=status,
        ))
    return out


def parse_any(path: Path) -> list[Entry]:
    ext = path.suffix.lower()
    if ext == ".bib":
        return parse_bibtex(path.read_text(encoding="utf-8", errors="replace"))
    if ext == ".ris":
        return parse_ris(path.read_text(encoding="utf-8", errors="replace"))
    if ext in (".csv", ".txt"):
        return parse_csv(path)
    raise ValueError(f"unsupported file type: {ext}")


# ---------------------------------------------------------------- import
def _resolve_pdf(fname: str, bases: list[Path]) -> Path | None:
    p = Path(fname)
    if p.is_absolute() and p.exists():
        return p
    for b in bases:
        for cand in (b / fname, b / p.name, b / "files" / fname):
            if cand.exists():
                return cand
        hits = list(b.rglob(p.name)) if p.name else []
        if hits:
            return hits[0]
    return None


def import_entries(db: Database, entries: list[Entry], pdf_bases: list[Path] | None = None,
                   list_id: int | None = None, progress=None) -> dict:
    """Create records; attach PDFs when found; return summary counts."""
    stats = {"added": 0, "updated": 0, "attached": 0, "skipped": 0}
    bases = pdf_bases or []
    for i, e in enumerate(entries):
        if progress:
            progress(i, len(entries), e["title"])
        existing = (db.paper_by_doi(e["doi"]) if e.get("doi") else None) or db.paper_by_title(e["title"])
        meta = dict(title=e["title"], authors=e["authors"], year=e["year"], venue=e["venue"], doi=e["doi"],
                    abstract=e["abstract"], url=e.get("url", ""), keywords=e.get("keywords", ""),
                    entry_type=e.get("entry_type", "article"), bibkey=e.get("bibkey", ""), volume=e.get("volume", ""),
                    pages=e.get("pages", ""), publisher=e.get("publisher", ""))
        if existing:
            # fill only empty fields; never overwrite user edits
            fill = {k: v for k, v in meta.items() if v and not getattr(existing, k, "")}
            if fill:
                db.update_paper(existing.id, **fill)
                stats["updated"] += 1
            else:
                stats["skipped"] += 1
            pid = existing.id
            if e.get("notes") and not existing.notes:
                db.update_paper(pid, notes=e["notes"])
            if e.get("tags"):
                db.set_tags(pid, sorted(set(existing.tags) | set(e["tags"])))
        else:
            pid = library.add_reference(db, **meta, notes=e.get("notes", ""))
            if e.get("status"):
                db.update_paper(pid, status=e["status"])
            if e.get("tags"):
                db.set_tags(pid, e["tags"])
            stats["added"] += 1
        p = db.get_paper(pid)
        if not p.file_path:
            for f in e.get("files", []):
                src = _resolve_pdf(f, bases)
                if src and not library.attach_pdf(db, pid, src):
                    stats["attached"] += 1
                    break
        for name in e.get("collections", []):
            lid = next((l["id"] for l in db.all_lists() if l["name"].lower() == name.lower()), None) or db.create_list(name)
            db.add_to_list(lid, pid)
        if list_id is not None:
            db.add_to_list(list_id, pid)
    return stats


def match_pdfs_to_references(db: Database, folder: Path) -> int:
    """Attach PDFs in a folder to metadata-only records by DOI/title found inside the PDF."""
    from meinkorpus.core import pdfmeta
    n = 0
    refs = [p for p in db.list_papers() if not p.file_path]
    if not refs:
        return 0
    for pdf in sorted(Path(folder).rglob("*.pdf")):
        info = pdfmeta.extract(pdf)
        target = None
        if info.doi:
            target = next((r for r in refs if r.doi and r.doi.lower() == info.doi.lower()), None)
        if not target and info.title:
            from meinkorpus.core.db import _title_key
            k = _title_key(info.title)
            target = next((r for r in refs if _title_key(r.title) == k), None)
        if not target:
            # fallback: title words appear in first page text
            txt = info.first_page_text.lower()
            target = next((r for r in refs if len(r.title) > 20 and r.title.lower()[:60] in txt), None)
        if target and not library.attach_pdf(db, target.id, pdf):
            refs.remove(target)
            n += 1
    return n
