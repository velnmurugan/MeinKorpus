"""OCR for scanned PDFs via the Tesseract command-line program (offline).

Pages are rendered with Qt's PDF module, written as PNG and passed to `tesseract`. The recognised text goes into
the same page-text store as normal PDFs, so search, references and the AI work on scanned material too.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from meinkorpus.core.db import Database

_WIN_CANDIDATES = [
    r"C:\Program Files\Tesseract-OCR\tesseract.exe",
    r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
    os.path.join(os.environ.get("LOCALAPPDATA", ""), "Programs", "Tesseract-OCR", "tesseract.exe"),
]


def binary() -> str | None:
    b = shutil.which("tesseract")
    if b:
        return b
    if sys.platform == "win32":
        for c in _WIN_CANDIDATES:
            if c and Path(c).exists():
                return c
    return None


def languages() -> list[str]:
    b = binary()
    if not b:
        return []
    try:
        out = subprocess.run([b, "--list-langs"], capture_output=True, text=True, timeout=20, **_noconsole()).stdout
    except Exception:  # noqa: BLE001
        return []
    return [l.strip() for l in out.splitlines()[1:] if l.strip() and not l.startswith("List")]


def default_lang() -> str:
    langs = languages()
    want = [l for l in ("deu", "eng") if l in langs]
    return "+".join(want) if want else (langs[0] if langs else "eng")


def install_hint() -> str:
    if sys.platform == "win32":
        return ("Tesseract is not installed. run.bat installs it via winget (UB-Mannheim.TesseractOCR); or download it from "
                "https://github.com/UB-Mannheim/tesseract/wiki and add German + English language data.")
    if sys.platform == "darwin":
        return "Install with: brew install tesseract tesseract-lang"
    return "Install with: sudo apt install tesseract-ocr tesseract-ocr-deu tesseract-ocr-eng"


def _noconsole() -> dict:
    if sys.platform == "win32":
        return {"creationflags": 0x08000000}       # CREATE_NO_WINDOW
    return {}


def looks_scanned(pages: list[str], threshold: int = 60) -> bool:
    """True when the text layer is (almost) empty: fewer than `threshold` characters per page on average."""
    if not pages:
        return True
    return sum(len(t.strip()) for t in pages) / len(pages) < threshold


def render_pages(pdf: Path, out_dir: Path, dpi: int = 220, progress=None) -> list[Path]:
    """Render every page to PNG with QtPdf (needs a QGuiApplication, which the app has)."""
    from PySide6.QtCore import QSize
    from PySide6.QtPdf import QPdfDocument
    doc = QPdfDocument()
    doc.load(str(pdf))
    out = []
    n = doc.pageCount()
    for i in range(n):
        if progress:
            progress(i, n, f"rendering page {i + 1}")
        size = doc.pagePointSize(i)
        w, h = int(size.width() / 72 * dpi), int(size.height() / 72 * dpi)
        img = doc.render(i, QSize(w, h))
        p = out_dir / f"page_{i:04d}.png"
        img.save(str(p), "PNG")
        out.append(p)
    doc.close()
    return out


def ocr_pdf(pdf: Path, lang: str | None = None, progress=None, dpi: int = 220) -> list[str]:
    b = binary()
    if not b:
        raise RuntimeError(install_hint())
    lang = lang or default_lang()
    tmp = Path(tempfile.mkdtemp(prefix="mk_ocr_"))
    try:
        pngs = render_pages(pdf, tmp, dpi, progress)
        texts = []
        for i, png in enumerate(pngs):
            if progress:
                progress(i, len(pngs), f"OCR page {i + 1}/{len(pngs)} ({lang})")
            r = subprocess.run([b, str(png), "stdout", "-l", lang, "--psm", "1"], capture_output=True, text=True,
                               encoding="utf-8", errors="replace", timeout=300, **_noconsole())
            texts.append(r.stdout or "")
        return texts
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def ocr_paper(db: Database, paper_id: int, lang: str | None = None, progress=None) -> int:
    """OCR the paper's PDF and store the page text. Returns number of characters recognised."""
    p = db.get_paper(paper_id)
    if not p or not p.has_pdf:
        return 0
    texts = ocr_pdf(p.abs_path, lang, progress)
    db.store_text(paper_id, texts)
    if not p.page_count:
        db.update_paper(paper_id, page_count=len(texts))
    # re-index for AI on next use
    try:
        db.conn.execute("DELETE FROM ai_chunks WHERE paper_id = ?", (paper_id,))
        db.conn.commit()
    except Exception:  # noqa: BLE001
        pass
    return sum(len(t) for t in texts)


def scanned_papers(db: Database) -> list:
    """Library papers whose PDF has no usable text layer."""
    out = []
    for p in db.list_papers(has_pdf=True):
        pages = db.text_of(p.id) if db.has_text(p.id) else []
        if not pages or looks_scanned(pages):
            out.append(p)
    return out
