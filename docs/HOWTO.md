# How to use MeinKorpus

A short walk through a normal working session. For every feature in detail see [FEATURES.md](FEATURES.md).

## 1. Add papers

- **Import PDFs** (toolbar) or drag PDF files onto the window. **Import folder** takes a whole folder.
- Title, authors and year are read from the first page. If they look wrong: *Paper → Fix details*, or the ✨ button in *Details → Info*.
- Coming from Zotero or Citavi: *File → Import references* reads `.bib` / `.ris` and attaches the PDFs.

## 2. Organise

| Tool | Use it for |
|---|---|
| Tags | Topics (RAG, Scaffolding). Add them in *Details → Info*. Right-click a tag in the sidebar to give it a number key. |
| Collections | A reading list, a chapter or a review. *New collection*, then drag papers onto it. |
| Status | To read / Reading / Read. Opening a paper sets it to Reading. |
| Search | The search field looks in title, authors, abstract and notes; tick *in PDF text* for the full text. |

## 3. Read and highlight

1. Select a paper and press **Read mode** (F11 or double-click). The PDF is on the left, the tools are on the right.
2. Pick a highlighter with the keys **1–5** and drag over the text:

   | Key | Facet | Mark |
   |---|---|---|
   | 1 | Finding | what the paper found or claims |
   | 2 | Method | design, sample, instruments |
   | 3 | Concept | definitions and terms |
   | 4 | Critique | weaknesses, open questions |
   | 5 | Relevant | passages you want to quote or use |

3. Double-click a highlight to add a comment. **N** places a sticky note, **T** writes a text box on the page.
4. **Esc** returns to the Select tool; with it you can select text and right-click for ✨ Explain or Translate.

## 4. Take notes

- The **Notes** tab is a text editor next to the PDF: headings, lists, check boxes, tables, pasted screenshots.
- **Ctrl+T** starts a dated entry. Type **@** to cite another paper.
- *Insert selection as quote* copies the selected PDF text with its page.
- **Details → Summary** is for your own summary; **Details → Key points** holds one short answer per field (research question, method, findings …).

## 5. Write from a collection

Select a collection in the sidebar and open the **Collection** tab.

| Sub-tab | What you do there |
|---|---|
| Synthesis | Write the text for this topic. `@` inserts a citation. |
| Evidence | All highlights of the collection. Double-click inserts one as a quote with source and page. |
| Claims | Sentences you want to argue, with the papers that support or contradict them. |
| Matrix | Papers × key points in one table. |
| Glossary | Your Concept highlights, grouped by term. |
| Open questions | Your Critique highlights: material for the research gap. |
| Memos | A dated diary of your decisions. |

*File → Export → Chapter bundle* writes the synthesis as Markdown plus a `.bib` file.

## 6. Cite in Word or LaTeX

- **Ctrl+Alt+C** opens the citation picker from any program: search, Enter, and the citation is pasted.
- Write `[@key, p. 12]` markers in your document; *Paper → Build bibliography* replaces them with formatted citations and adds the reference list.

## 7. Use the local AI (optional)

Switch it on once: **AI tab → ⚙ → Enable**. The models are downloaded the first time (about 6 GB). A GPU with about 8 GB is needed.

| Where | What it does |
|---|---|
| AI tab | Ask questions about a paper, a collection or the whole library. Answers cite the page; a click opens it. |
| Tools → Find a source | Paste your own sentences; get the passages in your library that support them. |
| Tools → Claim map / Gap finder | Which papers support a claim; limitations and future work across papers. |
| Details → Summary / Key points | Draft a summary or fill the key points, each with its page. |
| Read mode, right-click a selection | Explain, simplify or translate the passage. |
| Search field ✨ | Search by meaning instead of exact words. |

Everything the model writes is marked **✨**. Treat it as a draft: open the cited page and check it before you use it.

## 8. Language, backup, second PC

- **View → Language** switches between English and German (the app restarts).
- **File → Full backup** writes the database and all PDFs into one zip file.
- **File → Library location** moves the library into a synced folder (OneDrive, Nextcloud) to use it on two PCs. Close the app on one PC before opening it on the other.

## Shortcuts

| Key | Action |
|---|---|
| F11 | Read mode on / off |
| 1–5 | Highlighter by facet |
| H / N / T | Plain highlighter / sticky note / text box |
| Ctrl+F | Search the library |
| Ctrl+T | Dated note entry |
| Ctrl+Alt+C | Citation picker |
| Ctrl+Shift+F | Find a source |
| Ctrl+Shift+M | Search by meaning |
