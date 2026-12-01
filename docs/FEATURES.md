# MeinKorpus — features and usage

Offline desktop library for research papers. PDFs, tags, reading lists, status tracking,
per-paper summaries and notes, a built-in PDF reader with page-anchored highlights,
full-text search, and BibTeX export.

**No network access.** The app talks to no server and phones nothing home (enforced by a test: the only
networking code is the Ollama client, hard-wired to 127.0.0.1/localhost). Everything is stored in one folder
you own. The optional AI features run a local model on your own GPU through Ollama.

## New in v0.13 — the local model in more places

| Where | What |
|---|---|
| Reader: select text → right-click (or the ✨ Explain button) | ✨ Explain, say it in plain language, translate to German / English. The result can be copied, stored as the comment of a new highlight, or inserted into the notes. |
| Search bar: ✨ button, or Tools → ✨ Search by meaning (Ctrl+Shift+M) | Describe what you look for in your own words (English or German). Ranks papers by title + abstract and lists matching passages. "Index all papers" makes passages of every PDF searchable (one time). |
| Collection → Evidence: ✨ Draft paragraph from selected evidence | Select 2–12 entries; the model writes one paragraph that uses only these quotes, each statement with `[@key, p. N]`. Citations outside the selection are removed. Appended to the synthesis as a marked draft. |
| Details → Related: ✨ Find similar papers | Papers in the library that are close in content, independent of citations. |
| Details → Info, next to the tags (✨), Tools → ✨ Suggest tags, and after an import | Proposes tags only from the tags that already exist; you confirm. |
| Collection → Glossary and Tools → Concept glossary: ✨ Name the terms | Gives Concept highlights without a comment a term (1–4 words that occur in the passage). |
| Review → Extraction: ✨ Fill empty cells | Fills the empty extraction cells of the included studies, each with its page. |
| Tools → Compare two papers: ✨ What differs? | Research question, method, findings, agreements and differences, from abstracts, key points and your summaries. |
| Tools → Weekly digest: ✨ Add a three-sentence summary | Three sentences on top of the digest. |

All of it runs on the local model; values and texts it writes are marked ✨ until you have checked them.

## New in v0.12

**✨ marks everything the local model produced or will produce** — buttons, the AI tab, answers, drafts and AI-filled fields. A value that starts with ✨ has not been checked by you yet; delete the symbol once you have.

**Language (View → Language → English / Deutsch).** Switching restarts the app. In German mode the whole interface (menus, tabs, dialogs, tooltips, status messages) is German and the model answers in German even when the papers are English. Questions asked in German are translated to English for the search, quotations and technical terms stay in the original language. Your own content (field names, tags, notes, templates already inserted) is never translated.

**Tools menu**

| Tool | What it does |
|---|---|
| ✨ Find a source / check my draft (Ctrl+Shift+F) | Paste a sentence or paragraph. For each sentence: passages in your library that support it, with paper, page and the supporting sentence; sentences without support are flagged. Also shows leads from the reference lists of your papers. Copy `[@key, p. N]` for your text. Library only, nothing online. |
| ✨ Claim map | For a claim you type: which papers support, contradict or qualify it, with the decisive sentence and page. Can be saved as a claim in the collection. |
| ✨ Gap finder | Limitations and future-work statements of a set of papers, with page, grouped into themes. |
| ✨ Fill key points | Fills the empty Key-points fields of the selected papers, each with `[p. N]`. Also a button in Details → Key points. |
| Concept glossary | All highlights of type Concept, grouped by term (no AI). |
| Weekly digest | Reading sessions, new highlights, dated notes, open tasks of the last N days as Markdown / Word (no AI). |
| Compare two papers | Two PDFs side by side with metadata and key points; differing rows tinted. |

**Details → Summary: ✨ Summarise with AI** appends a structured summary with page references to the summary field as a marked draft.

**Collection → Evidence / Glossary / Open questions:** a double-click inserts the entry into the synthesis (a single click only selects); the lists update as soon as you highlight in the reader.

**Details → Info: ✨ Fill with AI** fills or corrects title, authors, year and abstract of this one paper from its first page; changed fields are tinted violet; *Undo AI fill* restores the previous values.

**Text box (T) in read mode.** Click on the page and type; the text is drawn on the page, listed under Highlights, and written into the PDF as a FreeText annotation by *Export PDF with annotations*. Double-click to edit.

Limits: the AI tools make one model call per paper or sentence (seconds each on a GPU); their verdicts are suggestions — open the page and check.

## Features (v0.11)

### New in v0.11

- **Layout: list → preview → read mode.** The app starts with the paper list only. A click on a paper opens the right
  pane with a **Preview** of the PDF (plus Details, Notes, Highlights, AI, Graph, Citations, Collection, Review); the list
  keeps most of the width and drops less important columns when it gets narrow so titles stay readable. **Read mode**
  (double-click, F11, or the 📖 button) shows the PDF with all highlighters on the left half and the tools on the right
  half; "☰ Back to list" / Esc returns. ✕ on the right pane hides it again.
- **First author's family name** in the Authors column ("Wood et al.", "van de Pol et al."), sortable.
- **Fix details** (Paper → Fix details of selected papers… / in whole library…): re-reads the first page and proposes
  corrected title, authors and year in a review table — by layout heuristics (title block, author lines, arXiv stamp,
  journal header) and, when the local AI is enabled, by the model, whose answer is accepted only if it is found on the
  page. Wrong values are marked red; nothing changes until you press Apply. Import uses the same heuristics.
- **Custom export** (Export → Custom export…, Ctrl+Shift+E): tick the papers (individually, or whole collections /
  tags / statuses), tick the content (details, formatted reference, key, status, tags, collections, abstract, summary,
  notes, highlights, comments, key points, tasks, related papers), choose the format (Markdown one file or one per
  paper, Word, HTML, text, Excel, CSV, JSON, BibTeX, RIS), grouping (collection / tag / year / status) and citation style.
- **Notes**: real tables — black grid, full width, drag a column border to resize, Table menu / right-click to add or
  delete rows and columns; templates (summary questions, critical reading, method card, comparison table, quotes);
  export of the notes as Word, PDF, Markdown, HTML or text; word count; Ctrl+click on `[@key, p. N]` jumps to the page.
- **AI**: scope "Choose papers…" opens the same tick-list (papers, collections, tags) instead of relying on the table
  selection; ⚙ → "About me / my project" (max 400 characters) lets answers emphasise what matters for your work
  without using it as a source.
- **Collection and Review tabs** are always available: without a collection selected they ask which one to use or
  create one (optionally from the selected papers).
- **Outline** button now opens a visible panel and falls back to section headings found in the text when the PDF has
  no bookmarks. Details → "Key points" (was "Review"); the Self-test tab is switched off.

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
- **Collections** (reading lists) can be nested: right-click → *New sub-collection*. A parent shows the
  papers of all its sub-collections. Drag papers from the table onto a collection, tag or status in the
  sidebar.
- **Review fields** — your own extraction columns per paper (research question, method, sample, key
  findings, relevance…; editable list). Shown in the *Review* tab; exported as a literature-review matrix.
- **Related papers**: link papers to each other (cites / related / builds on / contradicts / same topic,
  with a note). *Paper → Detect citations* scans every PDF's reference list and links papers that cite
  each other inside your library. *Graph* tab shows the citation/relation network (node size = cited-by
  count, colour = status, dashed = auto-detected).
- **Rich notes (Notion-style)** — the Notes tab and the reader's notes pane are a rich editor that stores
  Markdown: headings, bold/italic/strike/code, text highlight colours, bullet/numbered lists, checklists
  (double-click the box), quote blocks, tables, images (paste a screenshot with Ctrl+V — stored under
  `library/notes_images`), `@`-citations, Markdown shortcuts (`# `, `- `, `1. `, `[] `, `> ` + space), and
  **dated entries** (Ctrl+T inserts a heading with date and time). "Insert selection as quote" drops the selected PDF
  passage in as a block quote with `[@key, p. N]`. Same text in the reader and in Details; AI drafts insert here too.
- **Layout** — the PDF opens *below the paper table* in the middle column (▲ Table hides the table, Ctrl+W closes the
  reader); the right-hand pane holds Details · Notes · Highlights · AI · Graph · Citations · Collection, so the reader
  stays open while you use the AI or the graph.
- **Read mode** (F11, toolbar button, Esc leaves): library and table collapse; PDF left, notes right, half/half.
  Layout shortcuts: Ctrl+1 browse, Ctrl+2 reading, Ctrl+3 writing; Ctrl+Shift+←/→ moves the split.
  Dragging the splitter shows a guide line and resizes on release (no lag from re-rendering the PDF).
- **Review projects (PRISMA)** — right pane → *Review* tab on any collection → "Make this collection a review
  project". Screening with stages identified → title/abstract → full text → included, exclusion reasons from your own
  list (keys I / E / N / P / O), multi-select decisions; *Criteria & fields* (question, inclusion criteria, exclusion
  reasons, extraction fields, appraisal items); *Search log* (database, query, date, hits, imported, duplicates) for
  the methods section; *Extraction* matrix for included studies with .xlsx export/import for co-authors; *Appraisal*
  (0/1/2 per item); *PRISMA* numbers + flow diagram as SVG + methods text in Markdown; *Second reviewer*: export CSV,
  import a colleague's decisions, Cohen's κ and the conflict list. **AI: suggest** (local model) proposes
  include / exclude / unsure with a one-line reason from title + abstract against your criteria — marked as a
  suggestion, never decides.
- **Library on two PCs** (File → Library location…): move the library (database + PDFs) into a synced folder
  (OneDrive, Nextcloud, Dropbox) or onto a USB drive, or point a second PC at an existing library. Close the app on
  one PC before opening it on the other. A `location.txt` pointer in the default folder remembers the choice.
- **Timeline** (Graph tab → mode "Timeline"): every paper as a dot at its year, one row per tag / collection / status;
  size = cited by your papers, dashed arcs = citations inside the library — shows where the corpus is thin.
- **OCR for scanned PDFs** (Paper → OCR scanned PDFs…): Tesseract (installed by run.bat on Windows; German + English)
  recognises the text of PDFs without a text layer, so search, references, AI and metadata detection work on them.
- **Online metadata lookup — opt-in, OFF by default** (Paper → Allow online metadata lookup): when switched on,
  "Look up metadata online" sends the DOI or title of the selected paper to Crossref / OpenAlex and shows the fields
  that would change before applying them. This is the only internet feature; nothing is sent automatically.
- **Cite while you write** — Paper → *Citation picker* (Ctrl+Shift+C in the app, **Ctrl+Alt+C from any program** on
  Windows): an always-on-top search window; Enter copies the citation and pastes it into the window you came from.
  Forms: `[@key, p. N]` marker, formatted in-text citation, full reference, or the key. Then Paper → *Build
  bibliography for a document…*: scans a .docx / .md / .tex / .txt for markers, replaces them with formatted citations
  in the chosen CSL style (APA, IEEE, DIN 1505-2, Chicago, Harvard, DGPs …) and appends the reference list to a
  `_cited` copy; unknown keys are listed; ".bib for these keys" for LaTeX.
- **Note backlinks** (Details → Related → "Mentioned in"): every place your own writing cites this paper via `@key` —
  collection syntheses, memos, claims, other papers' notes — with the sentence around the citation. Double-click opens it.
- **Tag colours and number keys**: right-click a tag in the sidebar → Colour…, or bind it to a number key; in the
  table, keys 1–9 toggle those tags on all selected papers (Zotero style). Unbound: the nine most used tags.
- **Batch edit** (Ctrl+E, Paper → Edit selected papers…): status, add/remove tags, priority, rating, year, venue, entry
  type, add to collection, re-detect metadata — for all selected papers at once.
- **Split proceedings** (Paper → "Split proceedings PDF into papers…"): one conference or journal-issue PDF becomes
  one entry per paper. Boundaries come from the PDF bookmarks when there is one per paper, otherwise from page
  heuristics (abstract block, author e-mails/affiliations, previous page's reference list). You can untick (= merge)
  or correct first pages before importing; tags and collections of the proceedings record are inherited.
- **Smart collections** (File → "Save current filter as smart collection…", or edit rules by right-click in the
  sidebar): saved searches that update themselves — text, status, tags (all / any / none of), year range, PDF yes/no,
  rating, reading depth, "added in the last N days", inside a collection. Shown with a ⚡ and a live count.
- **AI chat** — the AI tab is a conversation per scope (paper / selection / collection / tags / library): follow-up
  questions carry the last 3 turns as context, and short or pronoun-style follow-ups ("and the effect size?") are first
  rewritten into a standalone question for retrieval (shown as "understood as: …"). Conversations are saved; "History ▾"
  reopens them, "New chat" starts over, "Insert as draft → Whole conversation into Notes" keeps it with the paper.
- **AI panel feedback** — stage indicator (preparing → indexing → retrieving → generating) with elapsed time;
  buttons disabled while a task runs; "Selected in table" scope reads the selection at the moment you ask.
- **Graph readability** — labels of small nodes appear only when zoomed in (or hovered: hovering a node shows its full
  title and highlights its edges); scope "Selected paper: 2 hops" shows what the selected paper cites, and what those cite.
- **Work merging** — references to the same work in different styles ("Devlin, J. 2018" vs "Jacob Devlin 2019",
  truncated titles) are merged into one node, so citation counts add up.
- **Junk titles** — Paper → "Re-detect title/authors from PDF" (selection) and "Fix junk titles in whole library…"
  replace file-name-like titles (`inr-019.dvi`, `Proceedings of…`) with the title read from the first page.
- **Reference extraction** (*Paper → Extract references*) — parses every PDF's reference list offline (ACM, APA,
  IEEE styles; DOIs, authors, year, title, venue). *Citations* tab: all cited works across your library ranked by
  how many of your papers cite them, ✓ = you have it, filter "only missing" → the citation-chasing list; right-click
  → add as reference record. The *Graph* can show these external works as hollow nodes ("External works cited ≥ 2×").
  References are re-matched automatically when you import new PDFs.
- **AI scope picker** — ask over *this paper*, the *papers selected in the table*, the *current collection*, *papers
  with chosen tags*, or the *whole library*. The header shows how many papers are in scope.
- **AI retrieval v2** — hybrid search (embeddings + BM25 over the chunk text, reciprocal-rank fusion) so exact
  numbers and rare terms are found; abstract and limitations passages are always included for single-paper
  questions; the prompt checks the question's premise (no causal language for observational studies); page
  citations are repaired against the passage that contains the numbers; quotations are checked verbatim and
  marked "[not verbatim]" otherwise.
- **Formatted citations (CSL, offline)** — Info tab: choose a style (APA 7, APA 6, DIN 1505-2, IEEE, Chicago
  author-date, Harvard, DGPs), *Copy citation* → `(Doe & Roe, 2024)`, *Copy reference* → formatted entry with
  italics; paste into Word. *Export → Formatted bibliography* (HTML opens in Word) and *Copy formatted
  bibliography* (Ctrl+Shift+C) for the selection. Drop extra `.csl` files into `<data folder>/csl/`.
- **Duplicate finder** (*Paper → Find duplicates*) — same DOI/title or very similar title with same author/year;
  pick the record to keep, everything else (tags, collections, notes, highlights, fields, links, questions, tasks)
  is merged into it.
- **Tasks per paper** (*Tasks* tab) — presets (read again, extract fields, discuss with supervisor, verify
  citation…) with due dates; sidebar ☐ Tasks shows papers with open tasks and overdue count.
- **PDF annotations both ways** — highlights/notes made in Acrobat, Zotero etc. are imported automatically when a
  PDF is added (colours map to facets); *Paper → Export PDF with annotations* writes your highlights (with facet
  label and comment) into a copy of the PDF as standard annotations, readable in any viewer.
- **Local AI assistant (optional, off by default)** — *AI* tab / menu *AI*. Runs through Ollama on your GPU;
  MeinKorpus refuses any host but 127.0.0.1. Default models for an 8 GB card: `qwen3:8b` (≈5.2 GB) for
  generation and `bge-m3` (≈1.2 GB, German + English) for embeddings; `qwen3.5:9b` selectable. Models are
  swapped, never held together. Context 16k by default (Ollama's 4k default would truncate papers).
  - *Structured summary*: five facets with page citations `[p. N]`.
  - *Ask*: question over this paper or the whole collection (retrieval over page-anchored chunks; answers
    cite `[@key, p. N]`, ready for the synthesis).
  - *Check claim*: for each selected paper — supports / contradicts / partially / not addressed, with a warrant.
  - *Self-test questions*: Q/A pairs → one click into the spaced-review queue.
  - **Provenance check** on every output: each sentence must cite a passage, and the cited passage must
    actually overlap it. Blue = citation (click → opens the page in the reader), **red** = cited passage does
    not support the sentence, **yellow** = no source cited. The verdict line counts supported sentences.
  - Output is always a *draft*: "Insert as draft" puts it into Summary / Notes / Synthesis with a header;
    nothing is written automatically.
  - Setup: `run.bat` installs Ollama (winget) if missing; *AI settings → Download models* pulls the two
    models (internet needed once, through Ollama). *Index for Q&A* embeds papers (automatic on first question).
- **Semantic highlight facets** (keys 1–5 in the reader; based on Scim's faceted highlights and argumentative
  zoning): *1 Finding/claim* (yellow), *2 Method/data* (green), *3 Concept/definition* (blue),
  *4 Critique/question* (red), *5 Relevant to me/quote* (purple); "Plain" keeps free colours. Facets drive:
  - *Review* tab: "↓ from N highlights" inserts the matching facet highlights as a draft into the review field
    (finding → Key findings, method → Method & design / Sample, concept → Theory, critique → Limitations,
    relevant → Relevance / Quotes). *Summary*: "Draft from highlights" gives a facet-grouped start.
  - *Depth* column in the table: ●○●○○ = which facets have at least one highlight (reading depth, not just status).
  - Collection *Glossary* (concept highlights across papers, term = highlight comment) and *Open questions*
    (critique highlights → "Insert all as Gap bullet list").
  - Evidence pane can group by facet.
- **Own-words nudge**: highlights are raw material (learning-science evidence); the reader and the Summary tab tell
  you when you have many highlights without comments or no summary.
- **Self-test questions + spaced review**: per paper (*Self-test* tab, or right-click a highlight → "Make
  self-test question"; "Suggest from highlights" uses finding highlights). *⟳ Review due* in the sidebar runs a
  review session (Space = reveal, 1–4 = again/hard/good/easy; SM-2 scheduling). Retrieval practice instead of rereading.
- **Citation context**: auto-detected "cites" links store the sentence in which the paper is cited; shown in *Related*.
- **Warrants**: each claim↔paper link carries a warrant (why the evidence bears on the claim); exported with the claims table.
- **PDF outline** panel in the reader (O) from the PDF's bookmarks.
- **Reading log**: sessions per paper (time, pages, highlights) in Info; weekly stats in the status bar.
- **Memos** per collection — a dated literature-review diary.
- **Collection workspace** (select a collection → *Collection* tab):
  - *Synthesis* — Markdown notes for the theme/chapter. Type `@` to cite a paper → `[@doe2024hint]`
    (pandoc syntax; `[@key, p. 4]`, `[-@key]` for year only). Ctrl+P preview resolves to (Doe et al., 2024).
    Template button gives a review-chapter skeleton (scope, state of research, tensions, gap).
  - *Evidence* — every highlight/note of the collection's papers; click inserts it as a block quote
    with citation and page. Right-click → attach to a claim.
  - *Claims* — the arguments you intend to make, each with supporting / contradicting / mixed papers
    and a note. "Insert claims table" or a claim sentence with citations into the synthesis.
  - *Matrix* — the paper × review-fields table, editable in place.
  - *Export → Chapter bundle* writes `<name>.md` (synthesis + claims table + matrix), `<name>.bib`
    (every cited paper + the collection), `<name>_evidence.md`, `<name>_matrix.xlsx` — ready for
    pandoc / LaTeX / Word.
- **@-citations everywhere**: paper Summary and Notes also complete `@`; a paper's *Related* tab lists
  "Mentioned in" backlinks (collections, claims, other papers' notes). Citation keys are generated
  (author+year+word, unique) and editable in Info.
- **Summary template** (Contribution / RQ / Method / Findings / Critique / Relevance) via one button.
- **Reference-only records**: import references without PDF (shown in italics, "Missing PDF" smart view),
  attach a PDF later — by hand or *File → Attach PDFs from folder to references* (matches by DOI/title).
- **Import**: BibTeX (.bib, incl. Zotero's `file` field → PDFs attached), RIS, CSV (header names are
  auto-mapped; works with Zotero/Notion CSV exports), or just drop a .bib/.ris/.csv on the window.
  Existing papers are matched by DOI or title; only empty fields are filled, user edits are never
  overwritten.
- **Search**: metadata + notes, optionally inside the full text of all PDFs ("in PDF text"), year range,
  sortable columns (click header), column chooser (right-click header).
- **Export** (menu *Export ▾*; applies to the selection, or the current view if nothing/one selected):
  - BibTeX / RIS — for LaTeX, Word plug-ins, other reference managers
  - Library table as Excel/CSV — every field incl. tags, collections, status, notes
  - Review matrix as Excel/CSV/Markdown — paper × your review fields (+ citation, tags, summary)
  - Markdown notes folder — one file per paper with summary, notes, review, highlights, `[[wiki-links]]`
    to related papers (Obsidian-ready)
  - Highlights report — all highlights of the selected papers, grouped by paper, with page numbers
  - JSON — complete structured dump
  - Full backup .zip — JSON + database + all PDFs (unzip into the data folder to restore)

## Run from source

```bash
python -m venv .venv
# Windows: .venv\Scripts\activate     Linux/macOS: source .venv/bin/activate
pip install -e .
python -m meinkorpus
```

Requires Python 3.10+. Dependencies: PySide6, pypdf (both installed by `pip install -e .`).

## Where data lives

| OS      | Folder                                      |
|---------|---------------------------------------------|
| Windows | `%APPDATA%\MeinKorpus`                       |
| macOS   | `~/Library/Application Support/MeinKorpus`   |
| Linux   | `~/.local/share/MeinKorpus`                  |

Inside: `meinkorpus.sqlite3` (database) and `library/` (your PDF copies). Back up that folder
and you have everything. Set the `MEINKORPUS_HOME` environment variable to use another
location (e.g. a USB drive for a portable install).

## Build a standalone app (for sharing with others)

```bash
pip install pyinstaller
pyinstaller meinkorpus.spec
```

Result: `dist/MeinKorpus/` (Windows: `MeinKorpus.exe` inside). Zip that folder and share it —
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
| Import references file | Ctrl+Alt+I |
| Show graph | Ctrl+G |
| Notes: preview with resolved citations | Ctrl+P |
| Reader: facet highlighters | 1 2 3 4 5 (H = plain) |
| Reader: outline | O |
| Review due questions | Ctrl+Shift+V |
| AI panel | Ctrl+J |

## Research grounding

Design principles and the literature behind them (active reading, Semantic Reader project, sensemaking/synthesis,
argument mapping, LLM-reading risks) are documented in the project doc `MeinKorpus_Forschungsgrundlage.md`.

## Roadmap

- AI: entailment check with the model itself (currently lexical overlap), per-facet re-generation, batch summaries overnight.
- Smarter PDF metadata (reference-list parsing, two-column layouts).
- Duplicate finder, PDF renaming rules, per-collection notes.

## Project layout

```
meinkorpus/
  app.py            entry point
  core/paths.py     data folder resolution
  core/schema.sql   SQLite schema (+ FTS5 triggers)
  core/db.py        database access layer
  core/pdfmeta.py   offline metadata extraction
  core/library.py   import / attach / remove / BibTeX
  core/importers.py BibTeX, RIS, CSV, Zotero importers
  core/exporters.py RIS, CSV/XLSX, review matrix, Markdown, JSON, backup
  core/citations.py in-library citation detection
  ui/main_window.py window, toolbar, menus, drag & drop
  ui/sidebar.py     Library / Tags / Reading lists tree
  ui/paper_table.py paper table model + view
  ui/detail_pane.py metadata / summary / notes editor
  ui/pdf_view.py    annotatable page renderer (selection, highlights, notes)
  ui/pdf_viewer.py  reader toolbar + split side panel
  ui/tag_editor.py  tag chips / completer / dropdown
  ui/graph_view.py  citation / relation graph
  ui/cite_editor.py Markdown editor with @-citation completion + preview
  ui/collection_pane.py synthesis / evidence / claims / matrix / glossary / open questions / memos
  ui/review_dialog.py spaced review of self-test questions
  ui/ai_panel.py    AI tab + settings dialog (threaded, streaming, provenance colouring)
  ai/ollama.py      loopback-only Ollama client (the only network code)
  ai/index.py       chunking + embeddings in SQLite, numpy search
  ai/tasks.py       summary / ask / claim check / questions
  ai/verify.py      sentence-level provenance check
  ai/setup.py       detect/start Ollama, model pulls, VRAM estimate
  ai/fake.py        offline stand-in (MEINKORPUS_FAKE_AI=1, tests)
  core/notes.py     citation resolution, templates, chapter bundle
  core/cite.py      CSL formatting (citeproc-py), bundled styles in resources/csl
  core/dupes.py     duplicate detection + merge
  core/pdfannots.py PDF annotation import/export
  ui/dupes_dialog.py duplicate finder dialog
  core/references.py reference-list parsing, cited works, promote to record
  ui/citations_pane.py cited works / reference list view
  ui/widgets.py     tag editor, star rating, tag chips
tests/test_core.py
meinkorpus.spec      PyInstaller build spec
```
