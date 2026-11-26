# PaperDesk

Offline desktop library for research papers. PDFs, tags, reading lists, status tracking,
per-paper summaries and notes, a built-in PDF reader with page-anchored highlights,
full-text search, and BibTeX export.

**No network access.** The app contains no networking code (enforced by a test), talks to no
server, and phones nothing home. Everything is stored in one folder you own.

## Features (v0.2)

- Import PDFs (file dialog, folder import, or drag & drop onto the window). Duplicates are
  detected by file hash.
- Automatic metadata extraction (title, authors, year, DOI, abstract) from the PDF — editable.
- Status: **To read → Reading → Read** (opening the reader moves a paper to *Reading*).
- Priority (Low/Medium/High) and 0–5 star rating.
- Tags with color chips; click a tag in the sidebar to filter. Importing while a tag is
  selected auto-applies that tag.
- Reading lists (collections). Right-click a paper → *Add to reading list*. Importing while a
  list is selected adds the papers to that list.
- Summary and Notes tabs (Markdown text, auto-saved).
- Built-in PDF reader (own renderer): page navigation, zoom (Ctrl+wheel), find-in-PDF with hit
  count, remembers your last page.
- **Select** text by dragging (double-click = word), Ctrl+C copies.
- **Highlighter** tool (H): drag over text → colored highlight stored with its exact position and
  drawn back on the page. Five colors. Click a highlight to select it, double-click in the list
  to add a comment.
- **Sticky notes** (N): click anywhere on a page to leave a note.
- Split reader: PDF on the left, *Highlights & notes* list and a live *Reading notes* editor on
  the right (same text as the Notes tab — edits sync both ways). "Insert selection" drops the
  selected passage into the notes as a quote with page number.
- Tag picker: chips with ×, autocomplete per token, and a ▾ dropdown listing all existing tags.
- Full-text search across title, authors, venue, abstract, summary, notes (SQLite FTS5).
- Export: BibTeX (selection or current view), Markdown notes per paper (incl. highlights).

## Run from source

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate     Linux/macOS: source .venv/bin/activate
pip install -e .
python -m paperdesk
```

Requires Python 3.10+. Dependencies: PySide6, pypdf (both installed by `pip install -e .`).

## Where data lives

| OS      | Folder                                      |
|---------|---------------------------------------------|
| Windows | `%APPDATA%\PaperDesk`                       |
| macOS   | `~/Library/Application Support/PaperDesk`   |
| Linux   | `~/.local/share/PaperDesk`                  |

Inside: `paperdesk.sqlite3` (database) and `library/` (your PDF copies). Back up that folder
and you have everything. Set the `PAPERDESK_HOME` environment variable to use another
location (e.g. a USB drive for a portable install).

## Build a standalone app (for sharing with others)

```bash
pip install pyinstaller
pyinstaller paperdesk.spec
```

Result: `dist/PaperDesk/` (Windows: `PaperDesk.exe` inside). Zip that folder and share it —
no Python needed on the target machine. Build on the OS you target (build on Windows for
Windows users).

## Tests

```bash
pip install pytest reportlab
python -m pytest tests -q
```

## Keyboard shortcuts

| Action                 | Shortcut       |
|------------------------|----------------|
| Import PDFs            | Ctrl+I         |
| Import folder          | Ctrl+Shift+I   |
| New reading list       | Ctrl+L         |
| Search                 | Ctrl+F         |
| Open reader            | Ctrl+R / double-click |
| Open in system viewer  | Ctrl+Shift+R   |
| Export BibTeX          | Ctrl+E         |
| Remove                 | Delete         |
| Reader: prev/next page | PgUp / PgDown  |
| Reader: select / highlighter / note tool | V / H / N |
| Reader: highlight current selection | Ctrl+H |
| Reader: insert selection into notes | Ctrl+Shift+Q |
| Reader: zoom | Ctrl+wheel, Ctrl+/- |

## Roadmap

- Local LLM (Ollama / Qwen) for summaries and Q&A over a paper — strictly `localhost`, opt-in.
- Citation graph between papers in the library.
- Import from Zotero/BibTeX files.

## Project layout

```
paperdesk/
  app.py            entry point
  core/paths.py     data folder resolution
  core/schema.sql   SQLite schema (+ FTS5 triggers)
  core/db.py        database access layer
  core/pdfmeta.py   offline metadata extraction
  core/library.py   import / remove / BibTeX / Markdown export
  ui/main_window.py window, toolbar, menus, drag & drop
  ui/sidebar.py     Library / Tags / Reading lists tree
  ui/paper_table.py paper table model + view
  ui/detail_pane.py metadata / summary / notes editor
  ui/pdf_view.py    annotatable page renderer (selection, highlights, notes)
  ui/pdf_viewer.py  reader toolbar + split side panel
  ui/tag_editor.py  tag chips / completer / dropdown
  ui/widgets.py     tag editor, star rating, tag chips
tests/test_core.py
paperdesk.spec      PyInstaller build spec
```
