"""High-level library operations: import, remove, export. Pure local file I/O."""
from __future__ import annotations

import re
import shutil
from dataclasses import dataclass
from pathlib import Path

from meinkorpus.core import paths, pdfmeta
from meinkorpus.core.db import Database, Paper


@dataclass
class ImportResult:
    path: Path
    paper_id: int | None
    skipped: bool = False
    error: str = ""


def _safe_name(s: str, limit: int = 80) -> str:
    s = re.sub(r"[^\w\- ]+", "", s).strip().replace(" ", "_")
    return s[:limit] or "paper"


def import_pdf(db: Database, src: Path, *, copy: bool = True, tags: list[str] | None = None) -> ImportResult:
    src = Path(src)
    if src.suffix.lower() != ".pdf" or not src.is_file():
        return ImportResult(src, None, error="not a PDF file")
    try:
        sha = pdfmeta.sha256_of(src)
    except OSError as e:
        return ImportResult(src, None, error=str(e))
    if (existing := db.paper_by_sha(sha)):
        return ImportResult(src, existing.id, skipped=True)

    info = pdfmeta.extract(src)
    first = info.authors.split(";")[0].strip().split()[-1] if info.authors else "Unknown"
    base = f"{_safe_name(first, 30)}_{info.year or 'nd'}_{_safe_name(info.title, 60)}"
    dest = paths.library_dir() / f"{base}.pdf"
    i = 1
    while dest.exists():
        dest = paths.library_dir() / f"{base}_{i}.pdf"
        i += 1
    try:
        if copy:
            shutil.copy2(src, dest)
        else:
            shutil.move(str(src), dest)
    except OSError as e:
        return ImportResult(src, None, error=str(e))

    # A reference imported earlier (BibTeX/RIS) without PDF? Attach instead of duplicating.
    existing = (db.paper_by_doi(info.doi) if info.doi else None) or db.paper_by_title(info.title)
    if existing and not existing.file_path:
        db.update_paper(existing.id, file_path=dest.name, file_sha256=sha, page_count=info.page_count,
                        abstract=existing.abstract or info.abstract)
        db.store_text(existing.id, pdfmeta.page_texts(dest))
        if tags:
            db.set_tags(existing.id, list(set(existing.tags) | set(tags)))
        try:
            from meinkorpus.core import pdfannots
            pdfannots.import_into(db, existing.id, dest)
        except Exception:
            pass
        return ImportResult(src, existing.id)

    pid = db.add_paper(
        title=info.title or src.stem,
        authors=info.authors,
        year=info.year,
        doi=info.doi,
        abstract=info.abstract,
        file_path=dest.name,
        file_sha256=sha,
        page_count=info.page_count,
    )
    db.store_text(pid, pdfmeta.page_texts(dest))
    if tags:
        db.set_tags(pid, tags)
    try:  # existing Acrobat/Zotero highlights become MeinKorpus highlights
        from meinkorpus.core import pdfannots
        pdfannots.import_into(db, pid, dest)
    except Exception:
        pass
    return ImportResult(src, pid)


def papers_missing_text(db: Database) -> list[Paper]:
    return [p for p in db.list_papers(has_pdf=True) if p.abs_path.exists() and not db.has_text(p.id)]


def ensure_text(db: Database, paper_id: int) -> bool:
    """Extract and cache page text if missing (papers imported before v0.3). Returns True if text exists."""
    if db.has_text(paper_id):
        return True
    p = db.get_paper(paper_id)
    if not p or not p.has_pdf:
        return False
    pages = pdfmeta.page_texts(p.abs_path)
    if not any(t.strip() for t in pages):
        return False
    db.store_text(paper_id, pages)
    if not p.page_count:
        db.update_paper(paper_id, page_count=len(pages))
    return True


def ensure_texts(db: Database, progress=None) -> int:
    todo = papers_missing_text(db)
    n = 0
    for i, p in enumerate(todo):
        if progress:
            progress(i, len(todo), p.title)
        n += int(ensure_text(db, p.id))
    return n


def attach_pdf(db: Database, paper_id: int, src: Path) -> str:
    """Attach a PDF to a metadata-only record. Returns '' or an error message."""
    p = db.get_paper(paper_id)
    if not p:
        return "paper not found"
    src = Path(src)
    if src.suffix.lower() != ".pdf" or not src.is_file():
        return "not a PDF file"
    sha = pdfmeta.sha256_of(src)
    dup = db.paper_by_sha(sha)
    if dup and dup.id != paper_id:
        return f"this PDF is already attached to '{dup.title[:50]}'"
    info = pdfmeta.extract(src)
    base = f"{_safe_name(p.first_author.split()[-1] if p.first_author else 'Unknown', 30)}_{p.year or 'nd'}_{_safe_name(p.title, 60)}"
    dest = paths.library_dir() / f"{base}.pdf"
    i = 1
    while dest.exists():
        dest = paths.library_dir() / f"{base}_{i}.pdf"
        i += 1
    shutil.copy2(src, dest)
    if p.file_path and p.abs_path.exists():
        p.abs_path.unlink(missing_ok=True)
    db.update_paper(paper_id, file_path=dest.name, file_sha256=sha, page_count=info.page_count,
                    abstract=p.abstract or info.abstract, doi=p.doi or info.doi)
    db.store_text(paper_id, pdfmeta.page_texts(dest))
    return ""


def add_reference(db: Database, **meta) -> int:
    """Create a metadata-only record (no PDF yet)."""
    import uuid
    meta.setdefault("file_path", "")
    meta["file_sha256"] = f"ref:{uuid.uuid4().hex}"
    return db.add_paper(**meta)


def import_folder(db: Database, folder: Path, recursive: bool = True) -> list[ImportResult]:
    pattern = "**/*.pdf" if recursive else "*.pdf"
    return [import_pdf(db, p) for p in sorted(Path(folder).glob(pattern))]


def remove_paper(db: Database, paper_id: int, delete_file: bool = True) -> None:
    path = db.delete_paper(paper_id)
    if delete_file and path and path.exists():
        try:
            path.unlink()
        except OSError:
            pass


# ------------------------------------------------------------------ BibTeX
def _bib_key(p: Paper) -> str:
    if p.bibkey:
        return p.bibkey
    last = p.first_author.split()[-1] if p.first_author else "unknown"
    word = next((w for w in re.findall(r"[A-Za-z]{4,}", p.title) if w.lower() not in {"with", "from", "that", "this", "using", "towards", "toward"}), "paper")
    return _safe_name(f"{last}{p.year or ''}{word.lower()}", 60)


def _bib_escape(s: str) -> str:
    return s.replace("&", r"\&").replace("%", r"\%").replace("_", r"\_").replace("#", r"\#")


def to_bibtex(papers: list[Paper]) -> str:
    out = []
    for p in papers:
        authors = " and ".join(a.strip() for a in p.authors.split(";") if a.strip())
        lines = [f"@article{{{_bib_key(p)},", f"  title = {{{_bib_escape(p.title)}}},"]
        if authors:
            lines.append(f"  author = {{{_bib_escape(authors)}}},")
        if p.year:
            lines.append(f"  year = {{{p.year}}},")
        if p.venue:
            lines.append(f"  journal = {{{_bib_escape(p.venue)}}},")
        if p.doi:
            lines.append(f"  doi = {{{p.doi}}},")
        if p.tags:
            lines.append(f"  keywords = {{{_bib_escape(', '.join(p.tags))}}},")
        lines.append("}")
        out.append("\n".join(lines))
    return "\n\n".join(out) + "\n"


def to_markdown(p: Paper) -> str:
    """Export one paper's notes as a Markdown file (e.g. for Obsidian/Notion)."""
    meta = [f"# {p.title}", ""]
    if p.authors:
        meta.append(f"**Authors:** {p.authors}  ")
    if p.year:
        meta.append(f"**Year:** {p.year}  ")
    if p.venue:
        meta.append(f"**Venue:** {p.venue}  ")
    if p.doi:
        meta.append(f"**DOI:** {p.doi}  ")
    if p.tags:
        meta.append("**Tags:** " + ", ".join(f"#{t.replace(' ', '_')}" for t in p.tags) + "  ")
    meta.append(f"**Status:** {p.status}  ")
    parts = ["\n".join(meta)]
    if p.abstract:
        parts.append("## Abstract\n\n" + p.abstract)
    if p.summary:
        parts.append("## Summary\n\n" + p.summary)
    if p.notes:
        import re as _re
        parts.append("## Notes\n\n" + _re.sub(r"\n?<!-- mk:tables [^>]*-->\s*$", "", p.notes).rstrip())
    return "\n\n".join(parts) + "\n"


def redetect_metadata(db: Database, paper_id: int, force: bool = False) -> bool:
    """Re-run title/author/year/DOI detection from the PDF (first-page text preferred over PDF metadata).
    With force=False only replaces fields that are empty or look like junk."""
    p = db.get_paper(paper_id)
    if not p or not p.file_path or not p.abs_path.exists():
        return False
    info = pdfmeta.extract(p.abs_path)
    if (not pdfmeta.looks_like_title(info.title, p.abs_path) or not info.authors) and db.has_text(paper_id):
        # scanned PDF: the text layer came from OCR, use it for the guesses
        pages = db.text_of(paper_id)
        lines = [pdfmeta._clean(l) for l in (pages[0] if pages else "").splitlines()]
        lines = [l for l in lines if l]
        t = pdfmeta._guess_title(lines)
        if t and pdfmeta.looks_like_title(t, p.abs_path):
            info.title = t
            info.authors = info.authors or pdfmeta._guess_authors(lines, t)
        if not info.year:
            m = re.search(r"\b(19|20)\d{2}\b", "\n".join(pages[:2]))
            info.year = int(m.group(0)) if m else None
        if not info.doi:
            m = pdfmeta.DOI_RE.search("\n".join(pages[:2]))
            info.doi = m.group(0) if m else ""
    fields = {}
    if info.title and (force or not pdfmeta.looks_like_title(p.title, p.abs_path)) and pdfmeta.looks_like_title(info.title, p.abs_path):
        fields["title"] = info.title
    if info.authors and (force or not p.authors):
        fields["authors"] = info.authors
    if info.year and (force or not p.year):
        fields["year"] = info.year
    if info.doi and not p.doi:
        fields["doi"] = info.doi
    if info.abstract and (force or not p.abstract):
        fields["abstract"] = info.abstract
    if fields:
        db.update_paper(paper_id, **fields)
        db.ensure_bibkeys()
    return bool(fields)


def papers_with_bad_titles(db: Database) -> list:
    return [p for p in db.list_papers(has_pdf=True) if not pdfmeta.looks_like_title(p.title, p.abs_path)]
