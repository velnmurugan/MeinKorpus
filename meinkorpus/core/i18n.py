"""Language mode: English or German.

The setting does two things:
1. the local AI answers in that language (the papers may be in any language);
2. the interface is shown in that language — menus, tabs, main buttons and labels are translated through the
   dictionary below; texts without an entry stay English.
"""
from __future__ import annotations

LANGS = {"en": "English", "de": "Deutsch"}
_lang = "en"


def set_language(lang: str) -> None:
    global _lang
    _lang = lang if lang in LANGS else "en"


def language() -> str:
    return _lang


def load(db) -> str:
    set_language(db.get_setting("language", "en") or "en")
    return _lang


def save(db, lang: str) -> None:
    db.set_setting("language", lang if lang in LANGS else "en")
    set_language(lang)


def ai_instruction(lang: str | None = None) -> str:
    """Sentence appended to the system prompt so the model answers in the chosen language."""
    if (lang or _lang) != "de":
        return ""
    return (" LANGUAGE: Write your entire answer in German (Deutsch), in clear academic German, even when the passages "
            "or the question are in another language. Keep page citations exactly in the required form ([p. N] or "
            "[@key, p. N]). Keep verbatim quotations, proper names, numbers and established technical terms "
            "(e.g. Retrieval-Augmented Generation, Scaffolding) in the original language. JSON keys and single upper-case "
            "labels that an instruction prescribes literally stay exactly as prescribed; do not add any such labels yourself.")


def ai_reminder(lang: str | None = None) -> str:
    """Last line of a user prompt: models follow the most recent instruction best."""
    if (lang or _lang) != "de":
        return ""
    return ("\n\nWICHTIG: Schreibe deine Antwort auf Deutsch, auch wenn der Text oben englisch ist. Wörtliche Zitate, Eigennamen, Zahlen "
            "und Fachbegriffe bleiben im Original; Seitenangaben, JSON-Schlüssel und wörtlich vorgegebene Kennwörter bleiben unverändert.")


DE = {
    # menus
    "&File": "&Datei", "&Paper": "&Paper", "&View": "&Ansicht", "&AI": "&KI", "&Help": "&Hilfe", "&Tools": "&Werkzeuge",
    "＋ Import PDFs": "＋ PDFs importieren", "Import folder": "Ordner importieren",
    "Import references (BibTeX / RIS / CSV / Zotero)…": "Referenzen importieren (BibTeX / RIS / CSV / Zotero)…",
    "Attach PDFs from folder to references…": "PDFs aus Ordner den Referenzen zuordnen…", "Attach PDF…": "PDF anhängen…",
    "New reference (no PDF)…": "Neue Referenz (ohne PDF)…", "New collection": "Neue Sammlung",
    "Save current filter as smart collection…": "Aktuellen Filter als intelligente Sammlung speichern…",
    "Open reader": "Im Leser öffnen", "Open in system viewer": "Im Systembetrachter öffnen", "Remove": "Entfernen",
    "Detect citations between papers": "Zitationen zwischen Papern erkennen", "Find duplicates…": "Duplikate finden…",
    "Extract references (all papers)": "Literaturverzeichnisse auslesen (alle Paper)",
    "Fix details of selected papers (title, authors, year)…": "Angaben der gewählten Paper korrigieren (Titel, Autoren, Jahr)…",
    "Fix details in whole library…": "Angaben in der ganzen Bibliothek korrigieren…",
    "Citation picker (cite in any program)": "Zitier-Auswahl (in jedem Programm zitieren)",
    "Build bibliography for a document…": "Literaturverzeichnis für ein Dokument erstellen…",
    "Edit selected papers…": "Gewählte Paper bearbeiten…",
    "Allow online metadata lookup (Crossref / OpenAlex)": "Online-Metadatenabfrage erlauben (Crossref / OpenAlex)",
    "Look up metadata online for selected…": "Metadaten online nachschlagen…",
    "OCR scanned PDFs (Tesseract)…": "Texterkennung für gescannte PDFs (Tesseract)…",
    "Split proceedings PDF into papers…": "Tagungsband-PDF in einzelne Paper teilen…",
    "Re-import annotations from PDF": "Anmerkungen aus PDF erneut einlesen",
    "Export PDF with annotations…": "PDF mit Anmerkungen exportieren…",
    "Formatted bibliography (HTML / text)…": "Formatiertes Literaturverzeichnis (HTML / Text)…",
    "Copy formatted bibliography": "Formatiertes Literaturverzeichnis kopieren",
    "Library location (sync folder / USB)…": "Speicherort der Bibliothek (Sync-Ordner / USB)…",
    "Open library folder": "Bibliotheksordner öffnen", "Find": "Suchen", "Read mode": "Lesemodus",
    "Move split left": "Teiler nach links", "Move split right": "Teiler nach rechts",
    "Show / hide right pane (preview, details, notes…)": "Rechten Bereich ein-/ausblenden (Vorschau, Details, Notizen…)",
    "Leave read mode": "Lesemodus verlassen", "Layout: browse": "Layout: Durchsehen", "Layout: reading": "Layout: Lesen",
    "Layout: writing": "Layout: Schreiben", "About": "Über", "Quit": "Beenden",
    "Library table (Excel / CSV)…": "Bibliothekstabelle (Excel / CSV)…",
    "Review matrix (Excel / CSV / Markdown)…": "Übersichtsmatrix (Excel / CSV / Markdown)…",
    "Markdown notes folder (Obsidian)…": "Markdown-Notizordner (Obsidian)…", "This paper's notes (.md)…": "Notizen dieses Papers (.md)…",
    "Highlights report (.md)…": "Bericht der Markierungen (.md)…", "Everything as JSON…": "Alles als JSON…",
    "Full backup (.zip with PDFs)…": "Vollständige Sicherung (.zip mit PDFs)…",
    "Chapter bundle for this collection (.md + .bib + evidence + matrix)…": "Kapitelpaket für diese Sammlung (.md + .bib + Belege + Matrix)…",
    "Custom export… (choose papers, content, format)": "Individueller Export… (Paper, Inhalt, Format wählen)",
    "Export ▾": "Export ▾", "Export": "Exportieren", "Language": "Sprache",
    "Set status": "Status setzen", "Add to collection": "Zu Sammlung hinzufügen", "Toggle tag (number keys)": "Schlagwort umschalten (Zifferntasten)",
    # tools
    "✨ Find a source / check my draft…": "✨ Quelle finden / Entwurf prüfen…", "✨ Fill key points with AI (selected papers)…": "✨ Kernpunkte mit KI ausfüllen (gewählte Paper)…",
    "✨ Gap finder (limitations and future work)…": "✨ Forschungslücken finden (Limitationen und Ausblick)…",
    "✨ Claim map: who supports / contradicts…": "✨ Aussagen-Karte: wer stützt / widerspricht…",
    "Concept glossary…": "Begriffsglossar…", "Weekly digest…": "Wochenübersicht…", "Compare two papers side by side…": "Zwei Paper nebeneinander vergleichen…",
    # tabs
    "Preview": "Vorschau", "Details": "Details", "Notes": "Notizen", "Highlights": "Markierungen", "AI": "KI", "✨ AI": "✨ KI",
    "Graph": "Graph", "Citations": "Zitationen", "Collection": "Sammlung", "Review": "Review", "Info": "Info", "Summary": "Zusammenfassung",
    "Key points": "Kernpunkte", "Related": "Verknüpft", "Tasks": "Aufgaben", "Synthesis": "Synthese", "Evidence": "Belege",
    "Claims": "Aussagen", "Matrix": "Matrix", "Memos": "Memos", "Open questions": "Offene Fragen", "Glossary": "Glossar",
    "Screening": "Screening", "Criteria && fields": "Kriterien && Felder", "Search log": "Suchprotokoll", "Extraction": "Extraktion",
    "Appraisal": "Qualitätsbewertung", "PRISMA": "PRISMA", "Second reviewer": "Zweitgutachter",
    "Reference list of this paper": "Literaturverzeichnis dieses Papers", "Cited works (library-wide)": "Zitierte Werke (ganze Bibliothek)",
    # reader
    "Select": "Auswählen", "Plain": "Neutral", "Sticky note": "Notizzettel", "Text box": "Textfeld", "Highlight selection": "Auswahl markieren",
    "◀ Prev": "◀ Zurück", "Next ▶": "Weiter ▶", "Outline": "Gliederung", "☰ Back to list": "☰ Zurück zur Liste", "📖 Read mode": "📖 Lesemodus",
    "⤵ Insert selection as quote": "⤵ Auswahl als Zitat einfügen", "Copy all": "Alles kopieren",
    # notes editor
    "▦ Table": "▦ Tabelle", "Template": "Vorlage", "🕒 Entry": "🕒 Eintrag", "Insert table…": "Tabelle einfügen…",
    "Insert row above": "Zeile darüber einfügen", "Insert row below": "Zeile darunter einfügen", "Insert column left": "Spalte links einfügen",
    "Insert column right": "Spalte rechts einfügen", "Delete row": "Zeile löschen", "Delete column": "Spalte löschen", "Delete table": "Tabelle löschen",
    "Column wider": "Spalte breiter", "Column narrower": "Spalte schmaler", "Equal column widths": "Gleiche Spaltenbreiten",
    "Copy all as Markdown": "Alles als Markdown kopieren",
    # details
    "Title": "Titel", "Authors": "Autoren", "Year": "Jahr", "Type": "Typ", "Venue": "Publikationsort", "Volume": "Band", "Pages": "Seiten",
    "Status": "Status", "Priority": "Priorität", "Rating": "Bewertung", "Tags": "Schlagwörter", "Abstract": "Abstract", "Style": "Zitierstil",
    "Reference": "Referenz", "Cite key": "Zitierschlüssel", "File": "Datei", "Copy citation": "Zitat kopieren", "Copy reference": "Referenz kopieren",
    "▾ Tags": "▾ Schlagwörter", "✨ Fill with AI": "✨ Mit KI ausfüllen", "Undo AI fill": "KI-Ausfüllen rückgängig",
    "＋ Add relation…": "＋ Verknüpfung hinzufügen…", "Detect citations": "Zitationen erkennen", "＋ Add": "＋ Hinzufügen",
    "↓ from highlights": "↓ aus Markierungen", "Edit fields…": "Felder bearbeiten…", "✨ Fill key points": "✨ Kernpunkte ausfüllen",
    # AI panel
    "Ask": "Fragen", "✨ Ask": "✨ Fragen", "Check claim": "Aussage prüfen", "✨ Check claim": "✨ Aussage prüfen", "New chat": "Neuer Chat",
    "History ▾": "Verlauf ▾", "Structured summary": "Strukturierte Zusammenfassung", "✨ Structured summary": "✨ Strukturierte Zusammenfassung",
    "Insert as draft ▾": "Als Entwurf einfügen ▾", "Stop": "Stopp", "Index for Q&A": "Für Fragen indexieren", "choose…": "wählen…",
    "✨ Find a source": "✨ Quelle finden", "Enable AI features": "KI-Funktionen aktivieren", "Generation model": "Sprachmodell",
    "Embedding model": "Embedding-Modell", "Context window": "Kontextfenster", "Temperature": "Temperatur", "About me / my project": "Über mich / mein Projekt",
    "VRAM estimate": "VRAM-Schätzung", "Check Ollama": "Ollama prüfen", "Download models": "Modelle herunterladen",
    "Answer language": "Antwortsprache",
    # generic
    "OK": "OK", "Cancel": "Abbrechen", "Close": "Schließen", "Save": "Speichern", "Delete": "Löschen", "Copy": "Kopieren", "All": "Alle", "None": "Keine",
    "Choose…": "Wählen…", "Apply ticked changes": "Angehakte Änderungen übernehmen", "Tick all": "Alle anhaken", "Untick all": "Alle abwählen",
    "Find corrections": "Korrekturen suchen", "Only papers that look wrong": "Nur Paper mit auffälligen Angaben",
    "Tick shown": "Angezeigte anhaken", "Untick shown": "Angezeigte abwählen", "Only my notes && highlights": "Nur meine Notizen && Markierungen",
    "File type": "Dateityp", "Order / grouping": "Reihenfolge / Gruppierung", "Citation style": "Zitierstil", "Document title": "Dokumenttitel",
    "in PDF text": "im PDF-Text", "Hide unlinked papers": "Unverknüpfte Paper ausblenden", "Re-layout": "Neu anordnen", "Fit": "Einpassen",
    "Insert into notes": "In Notizen einfügen", "Copy as Markdown": "Als Markdown kopieren", "Save as…": "Speichern unter…", "Start": "Start",
    "Run": "Ausführen", "Open page": "Seite öffnen", "Copy citation marker": "Zitiermarke kopieren",
    # sidebar / table
    "LIBRARY": "BIBLIOTHEK", "TAGS": "SCHLAGWÖRTER", "COLLECTIONS": "SAMMLUNGEN", "SMART COLLECTIONS": "INTELLIGENTE SAMMLUNGEN",
    "All papers": "Alle Paper", "To read": "Zu lesen", "Reading": "In Arbeit", "Read": "Gelesen", "Favourites": "Favoriten",
    "Missing PDF": "Ohne PDF", "Depth": "Lesetiefe", "Cited by": "Zitiert von", "Added": "Hinzugefügt",
}


DE.update({
    # research tools
    "✨ Find a source / check my draft": "✨ Quelle finden / Entwurf prüfen",
    "Paste a sentence or a paragraph from your own text. For every sentence the local model searches your library for passages "
    "that support it and shows the paper, page and the supporting sentence. Sentences without support are flagged. "
    "Only papers in your library (and their reference lists) can be found.":
        "Füge einen Satz oder Absatz aus deinem eigenen Text ein. Für jeden Satz sucht das lokale Modell in deiner Bibliothek nach Passagen, "
        "die ihn stützen, und zeigt Paper, Seite und den stützenden Satz. Sätze ohne Beleg werden markiert. "
        "Gefunden werden nur Paper aus deiner Bibliothek (und deren Literaturverzeichnisse).",
    "e.g.  Dense retrieval models often fall behind BM25 when they are applied to a new domain.":
        "z. B.  Dense-Retrieval-Modelle bleiben in einer neuen Domäne oft hinter BM25 zurück.",
    "Papers:": "Paper:", "✨ Find sources": "✨ Quellen finden", "Stop": "Stopp", "Run": "Start",
    "Sentence / supporting passage": "Satz / stützende Passage", "Source": "Quelle", "Page": "Seite", "page": "Seite",
    "Open page": "Seite öffnen", "Copy citation marker": "Zitiermarke kopieren", "Copy as Markdown": "Als Markdown kopieren", "Save as…": "Speichern unter…",
    "✨ generated by the local model — open the passages and verify before you use them":
        "✨ vom lokalen Modell erzeugt — Passagen öffnen und prüfen, bevor du sie verwendest",
    "✨ Gap finder": "✨ Forschungslücken",
    "Collects the limitations and future-work statements the authors themselves make, with page, and groups "
    "them into themes. Themes named by several papers are candidate research gaps. One model call per paper (about 5–15 s each).":
        "Sammelt die Limitationen und Ausblicke, die die Autor:innen selbst nennen (mit Seite), und gruppiert sie nach Themen. "
        "Themen, die mehrere Paper nennen, sind Kandidaten für Forschungslücken. Ein Modellaufruf pro Paper (je ca. 5–15 s).",
    "✨ Find gaps": "✨ Lücken finden", "Insert into collection synthesis": "In die Synthese der Sammlung einfügen",
    "✨ Claim map": "✨ Aussagen-Karte",
    "Type a claim. For every paper in the scope the local model decides whether the paper supports, contradicts or qualifies it — "
    "with the decisive sentence and page — or does not address it. One model call per paper.":
        "Gib eine Aussage ein. Für jedes Paper entscheidet das lokale Modell, ob es die Aussage stützt, ihr widerspricht oder sie einschränkt — "
        "mit dem entscheidenden Satz und der Seite — oder sie nicht behandelt. Ein Modellaufruf pro Paper.",
    "e.g.  Students often bypass the scaffolding an LLM tutor offers.": "z. B.  Lernende umgehen häufig das Scaffolding eines LLM-Tutors.",
    "✨ Map claim": "✨ Aussage prüfen", "Paper / decisive sentence": "Paper / entscheidender Satz",
    "Save as claim in the collection": "Als Aussage in der Sammlung speichern",
    "Concept glossary": "Begriffsglossar", "Reading digest": "Leseübersicht", "Compare two papers": "Zwei Paper vergleichen",
    "Key points come from Details → Key points of each paper (fill them by hand or with ✨ Fill key points). Rows that differ are tinted.":
        "Die Kernpunkte stammen aus Details → Kernpunkte jedes Papers (von Hand oder mit ✨ Kernpunkte ausfüllen). Abweichende Zeilen sind eingefärbt.",
    "Text to write on the page:": "Text, der auf die Seite geschrieben wird:", "Text on the page:": "Text auf der Seite:",
    "No PDF attached.": "Kein PDF angehängt.",
    "Whole library": "Ganze Bibliothek", "Choose papers…": "Paper auswählen…", "paper(s) with PDF": "Paper mit PDF",
})

from meinkorpus.core.i18n_de import DE_MORE, DE_TMPL  # noqa: E402

for _k, _v in DE_MORE.items():
    DE.setdefault(_k, _v)
DE.pop("Fit width", None) if False else None
_PATTERNS: list = []


def _compile() -> None:
    import re
    for en, de in DE_TMPL.items():
        if "{}" not in en:
            DE.setdefault(en, de)
            continue
        rx = "(.*?)".join(re.escape(part) for part in en.split("{}"))
        lit = len(en.replace("{}", "").strip())
        if en.startswith("{} ") and en[3:4].isalpha() and lit < 14:      # short templates: the first value must be a number, or free text would match
            rx = r"(\d[\d.,/]*)" + rx[len("(.*?)"):]
        _PATTERNS.append((re.compile("^" + rx + "$", re.S), de, en.split("{}")[0], lit))
    _PATTERNS.sort(key=lambda t: -t[3])          # most specific template first


_compile()
_CACHE: dict[str, str] = {}


def tr(text: str) -> str:
    """Translate one interface string (exact match); unknown strings are returned unchanged."""
    if _lang != "de" or not text or not isinstance(text, str):
        return text
    hit = DE.get(text)
    if hit is not None:
        return hit
    if len(text) > 600 or text in _CACHE:
        return _CACHE.get(text, text)
    out = text
    for rx, de, head, _n in _PATTERNS:
        if head and not text.startswith(head):
            continue
        m = rx.match(text)
        if m:
            try:
                out = de.format(*m.groups())
            except Exception:  # noqa: BLE001
                out = text
            break
    if len(_CACHE) < 5000:
        _CACHE[text] = out
    return out


def translate_widget(root) -> None:
    """Translate the texts of a widget tree in place (buttons, labels, tabs, menus, group boxes, placeholders)."""
    if _lang != "de" or root is None:
        return
    from PySide6.QtGui import QAction
    from PySide6.QtWidgets import QAbstractButton, QComboBox, QGroupBox, QLabel, QMenu, QTabWidget, QWidget

    def actions_of(w):
        try:
            return w.actions()
        except Exception:  # noqa: BLE001
            return []

    seen: set[int] = set()

    def do_action(a: QAction):
        if id(a) in seen:
            return
        seen.add(id(a))
        t = a.text()
        if tr(t) != t:
            a.setText(tr(t))
        for get, put in ((a.toolTip, a.setToolTip), (a.statusTip, a.setStatusTip)):
            v = get()
            if v and tr(v) != v:
                put(tr(v))
        if a.menu():
            do(a.menu())

    def do(w):
        try:
            if isinstance(w, QTabWidget):
                for i in range(w.count()):
                    t = w.tabText(i)
                    if tr(t) != t:
                        w.setTabText(i, tr(t))
            elif isinstance(w, QAbstractButton):
                t = w.text()
                if tr(t) != t:
                    w.setText(tr(t))
            elif isinstance(w, QLabel):
                t = w.text()
                if tr(t) != t:
                    w.setText(tr(t))
            elif isinstance(w, QGroupBox):
                t = w.title()
                if tr(t) != t:
                    w.setTitle(tr(t))
            elif isinstance(w, QMenu):
                t = w.title()
                if tr(t) != t:
                    w.setTitle(tr(t))
            from PySide6.QtWidgets import QDialog, QLineEdit, QPlainTextEdit, QTableWidget, QTextEdit, QTreeWidget
            if isinstance(w, (QLineEdit, QPlainTextEdit, QTextEdit)):
                t = w.placeholderText()
                if tr(t) != t:
                    w.setPlaceholderText(tr(t))
            elif isinstance(w, QTreeWidget):
                h = w.headerItem()
                for i in range(w.columnCount()):
                    if tr(h.text(i)) != h.text(i):
                        h.setText(i, tr(h.text(i)))
            elif isinstance(w, QTableWidget):
                for i in range(w.columnCount()):
                    h = w.horizontalHeaderItem(i)
                    if h is not None and h.text() in DE:
                        h.setText(DE[h.text()])
            if isinstance(w, QDialog) and tr(w.windowTitle()) != w.windowTitle():
                w.setWindowTitle(tr(w.windowTitle()))
            try:
                tip = w.toolTip()
                if tip and tr(tip) != tip:
                    w.setToolTip(tr(tip))
            except Exception:  # noqa: BLE001
                pass
            for a in actions_of(w):
                do_action(a)
            if isinstance(w, QComboBox):
                if not w.isEditable():      # only the shown text changes; items that carry data keep it
                    for i in range(w.count()):
                        if not w.property("mk_keep"):
                            t = w.itemText(i)
                            if tr(t) != t:
                                w.setItemText(i, tr(t))
                return
            for c in w.findChildren(QWidget, options=__import__("PySide6.QtCore", fromlist=["Qt"]).Qt.FindDirectChildrenOnly):
                do(c)
        except RuntimeError:
            pass
    do(root)


def install(app) -> None:
    """Translate every dialog and menu when it is shown."""
    if _lang != "de":
        return
    from PySide6.QtCore import QEvent, QObject
    from PySide6.QtWidgets import (QAbstractButton, QComboBox, QDialog, QGroupBox, QLabel, QLineEdit, QMenu, QTabWidget,
                                   QTableWidget, QTreeWidget)

    class _Filter(QObject):
        def eventFilter(self, obj, ev):
            if ev.type() == QEvent.Show:
                if isinstance(obj, (QDialog, QMenu)):
                    translate_widget(obj)
                elif isinstance(obj, (QLabel, QAbstractButton, QLineEdit, QComboBox, QTabWidget, QGroupBox, QTreeWidget, QTableWidget)):
                    translate_widget(obj)
            return False
    _patch()
    try:                                   # Qt's own buttons (Yes / No / Cancel, context menus of text fields)
        from PySide6.QtCore import QLibraryInfo, QLocale, QTranslator
        QLocale.setDefault(QLocale(QLocale.German, QLocale.Germany))
        qt_tr = QTranslator(app)
        if qt_tr.load("qtbase_de", QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)):
            app.installTranslator(qt_tr)
            app._mk_qt_tr = qt_tr
    except Exception:  # noqa: BLE001
        pass
    f = _Filter(app)
    app.installEventFilter(f)
    app._mk_i18n_filter = f


def _patch() -> None:
    """Texts set after a window is shown (status lines, message boxes, tooltips) go through tr() too."""
    from PySide6 import QtGui, QtWidgets as W

    def wrap(cls, name, idx=(0,)):
        orig = getattr(cls, name, None)
        if orig is None or getattr(orig, "_mk", False):
            return

        def f(self, *a, **k):
            a = list(a)
            for i in idx:
                if i < len(a) and isinstance(a[i], str):
                    a[i] = tr(a[i])
            return orig(self, *a, **k)
        f._mk = True
        setattr(cls, name, f)

    def wrap_static(cls, name, idx):
        orig = getattr(cls, name, None)
        if orig is None or getattr(orig, "_mk", False):
            return

        def f(*a, **k):
            a = list(a)
            for i in idx:
                if i < len(a) and isinstance(a[i], str):
                    a[i] = tr(a[i])
            for key in ("caption", "title", "text", "label"):
                if isinstance(k.get(key), str):
                    k[key] = tr(k[key])
            return orig(*a, **k)
        f._mk = True
        setattr(cls, name, staticmethod(f))

    for cls in (W.QLabel, W.QAbstractButton, W.QPushButton, W.QToolButton, W.QCheckBox, W.QRadioButton, QtGui.QAction):
        wrap(cls, "setText")
    for cls in (W.QWidget, QtGui.QAction, W.QLabel, W.QPushButton, W.QToolButton, W.QLineEdit, W.QComboBox, W.QCheckBox):
        wrap(cls, "setToolTip")
    for cls in (W.QLineEdit, W.QPlainTextEdit, W.QTextEdit):
        wrap(cls, "setPlaceholderText")
    for cls in (W.QWidget, W.QDialog, W.QMainWindow):
        wrap(cls, "setWindowTitle")
    wrap(W.QTabWidget, "setTabText", (1,))
    wrap(W.QStatusBar, "showMessage")
    wrap(W.QProgressDialog, "setLabelText")
    wrap(W.QGroupBox, "setTitle")
    wrap(W.QTreeWidgetItem, "setToolTip", (1,))
    for name in ("information", "warning", "question", "critical", "about"):
        wrap_static(W.QMessageBox, name, (1, 2))
    for name in ("getText", "getInt", "getItem", "getMultiLineText", "getDouble"):
        wrap_static(W.QInputDialog, name, (1, 2))
    for name in ("getOpenFileName", "getOpenFileNames", "getSaveFileName", "getExistingDirectory"):
        wrap_static(W.QFileDialog, name, (1,))


def tr_markdown(md: str) -> str:
    """Translate a note template: headings, plain lines and table cells are looked up one by one."""
    if _lang != "de" or not md:
        return md
    out = []
    for line in md.split("\n"):
        st = line.strip()
        if st.startswith("|") and not set(st) <= set("|-: "):
            cells = line.split("|")
            out.append("|".join((" " + tr(c.strip()) + " ") if c.strip() else c for c in cells))
            continue
        import re
        m = re.match(r"^(\s*(?:#{1,6}\s+|[-*]\s+(?:\[[ x]\]\s+)?)?)(.*)$", line)
        out.append(m.group(1) + tr(m.group(2)) if m and m.group(2) else line)
    return "\n".join(out)
