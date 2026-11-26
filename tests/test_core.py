"""Core tests. Run: python -m pytest tests/  (or python tests/test_core.py)"""
import os
import tempfile
from pathlib import Path

os.environ["PAPERDESK_HOME"] = tempfile.mkdtemp(prefix="paperdesk_test_")

from paperdesk.core import library, pdfmeta  # noqa: E402
from paperdesk.core.db import Database  # noqa: E402


def _make_pdf(path: Path, title: str, authors: str, year: int = 2024) -> Path:
    from reportlab.lib.pagesizes import A4
    from reportlab.pdfgen import canvas
    c = canvas.Canvas(str(path), pagesize=A4)
    c.setTitle(title)
    c.setFont("Helvetica-Bold", 16)
    c.drawString(60, 780, title)
    c.setFont("Helvetica", 11)
    c.drawString(60, 750, authors)
    c.drawString(60, 735, f"Some University, {year}")
    c.drawString(60, 700, "Abstract")
    c.drawString(60, 685, "We propose a thing that does a thing. " * 6)
    c.drawString(60, 650, "1 Introduction")
    c.drawString(60, 635, "https://doi.org/10.5555/test.123")
    c.showPage()
    c.save()
    return path


def test_roundtrip(tmp_path: Path):
    db = Database(tmp_path / "t.sqlite3")
    pdf = _make_pdf(tmp_path / "a.pdf", "A Great Title About Tutors", "Ada Lovelace, Alan Turing")
    r = library.import_pdf(db, pdf)
    assert r.paper_id and not r.error
    p = db.get_paper(r.paper_id)
    assert p.title == "A Great Title About Tutors"
    assert "Lovelace" in p.authors and "Turing" in p.authors
    assert p.year == 2024
    assert p.doi == "10.5555/test.123"
    assert p.page_count == 1
    assert p.abs_path.exists()

    # duplicate detection by hash
    assert library.import_pdf(db, pdf).skipped

    # tags / lists / status / fts
    db.set_tags(p.id, ["RAG", "tutor"])
    assert db.get_paper(p.id).tags == ["RAG", "tutor"]
    lid = db.create_list("Thesis")
    db.add_to_list(lid, p.id)
    assert [x.id for x in db.list_papers(list_id=lid)] == [p.id]
    db.update_paper(p.id, status="read", notes="hint ladder discussion")
    assert db.get_paper(p.id).read_at
    assert db.list_papers(query="hint ladd")
    assert not db.list_papers(query="nonexistentword")
    assert db.list_papers(tag="rag")  # case-insensitive
    assert db.counts()["read"] == 1

    bib = library.to_bibtex(db.list_papers())
    assert "@article{" in bib and "Lovelace" in bib and "keywords = {RAG, tutor}" in bib

    # highlights with rects + migration-safe columns
    hid = db.add_highlight(p.id, 0, "quote", comment="c", rects=[[1, 2, 3, 4]])
    h = db.highlights_of(p.id)[0]
    assert h["id"] == hid and h["rects"] == [[1, 2, 3, 4]] and h["kind"] == "highlight"

    # removal deletes file
    path = p.abs_path
    library.remove_paper(db, p.id)
    assert not path.exists() and db.get_paper(p.id) is None
    db.close()


def test_no_network_imports():
    """The app must never import networking modules."""
    import ast
    banned = {"socket", "urllib", "http", "requests", "httpx", "aiohttp", "ssl", "ftplib", "smtplib", "websocket"}
    root = Path(__file__).resolve().parents[1] / "paperdesk"
    for f in root.rglob("*.py"):
        tree = ast.parse(f.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            names = []
            if isinstance(node, ast.Import):
                names = [a.name.split(".")[0] for a in node.names]
            elif isinstance(node, ast.ImportFrom) and node.module:
                names = [node.module.split(".")[0]]
            for n in names:
                assert n not in banned, f"{f}: imports {n}"
            if isinstance(node, (ast.Import, ast.ImportFrom)):
                for n in names:
                    assert "QtNetwork" not in n and "QtWebEngine" not in n


if __name__ == "__main__":
    import pytest
    raise SystemExit(pytest.main([__file__, "-q"]))
