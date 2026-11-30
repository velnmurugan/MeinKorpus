"""Repair bibliographic details (title, authors, year) of imported PDFs.

Two sources, both offline:
1. heuristics on the first page's text (title block, author line(s), arXiv stamp / publication dates);
2. optionally the local language model, which reads the first page and returns the details as JSON.
Whatever the model returns is accepted only if it can be found in the page text, so it cannot invent a title or author.
"""
from __future__ import annotations

import datetime as _dt
import json
import re
import unicodedata
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from meinkorpus.core.db import Database, Paper

PARTICLES = {"van", "von", "de", "der", "den", "del", "della", "di", "da", "dos", "du", "la", "le", "ten", "ter", "bin", "ibn", "al", "el", "st."}
NOT_NAMES = {
    "university", "universität", "universidad", "université", "department", "dept", "institute", "institut", "school", "faculty",
    "college", "laboratory", "lab", "research", "center", "centre", "engineering", "science", "sciences", "technology",
    "technologies", "language", "languages", "tasks", "task", "tutors", "tutor", "dialogues", "knowledge", "learning",
    "education", "educational", "abstract", "introduction", "keywords", "proceedings", "conference", "journal", "volume",
    "ieee", "acm", "springer", "elsevier", "owner", "user", "windows", "admin", "administrator", "unknown", "anonymous",
    "author", "authors", "microsoft", "google", "press", "review", "article", "paper", "papers", "distillation",
    "generation", "retrieval", "models", "model", "systems", "system", "evaluation", "framework", "intelligence",
    "artificial", "information", "computer", "computing", "cognitive", "corresponding", "academy", "group", "team",
    "inc", "ltd", "gmbh", "limited", "published", "received", "accepted", "open", "access", "domain", "low-resource",
    "problem", "solving", "programming", "study", "analysis", "towards", "using", "with", "for", "the", "from",
    "tech", "united", "states", "kingdom", "graduate", "independent", "researcher", "usa", "uk", "china", "germany",
    "india", "exploding", "gradients", "and", "by", "edited", "reviewed", "correspondence", "question", "questions", "answering", "strategies", "strategy",
    "comparative", "approach", "approaches", "methods", "method", "design", "data", "text", "benchmark", "survey",
    "student", "students", "teaching", "classroom", "report", "technical", "challenges", "directions", "future",
    "applications", "application", "assessment", "feedback", "hints", "hint", "scaffolding", "agents", "agent",
    "pedagogical", "large", "small", "neural", "deep", "work", "works", "case", "studies", "evidence", "practice",
    "theory", "conversations", "interaction", "interactions", "generative", "adaptive", "intelligent", "personalized",
    "courses", "course", "mathematics", "math", "physics", "chemistry", "school", "schools", "higher", "vocational",
    "training", "skills", "outcomes", "performance", "quality", "robustness", "attacks", "refinement", "fusion",
    "embeddings", "multilingual", "semantic", "search", "dataset", "datasets", "documents", "document", "understanding",
}
_MARKERS = re.compile(r"\[\d{4}-[\d\-\sX]+\]|\(\s*B\s*\)|\bID\b|[\d\*∗†‡§¶⋄⋆#♢♠♣♡﻿]+(?:\s*,\s*[\d\*∗†‡§¶⋄⋆#♢]+)*")
_BOILER = re.compile(
    r"^(proceedings|\(?volume|vol[\.\-\s]|issn|isbn|doi\b|digital object|https?:|www\.|arxiv|received|accepted|revised|published|"
    r"posted date|citation|edited by|reviewed by|\*?correspond|research article|original (article|research)|review not|review$|article$|"
    r"highlights$|open access|journal|academic editors?|date of |type |©|copyright|\(c\)|c©|preprint|keywords?:|cross ref|page \d|pp\.|foundations and trends|"
    r"contents lists|available online|this (is|article|paper|work) |licensed|creative commons|check for|updates$|"
    r"international journal|[a-z]+ \d{1,2}\s*[-–]\s*[a-z]* ?\d{1,2}, \d{4})", re.I)
_JOURNAL_HDR = re.compile(r"\b(vol\.?|no\.|pp\.|issue)\s*\d|\bprinted in\b|\b\d{1,4}\s*[–-]\s*\d{1,4}\b.*\b(19|20)\d{2}\b", re.I)


# --------------------------------------------------------------------- names
def _strip_accents_key(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", s) if c.isalnum()).lower()


def clean_name(name: str) -> str:
    """One author name without affiliation markers; ALL-CAPS names are title-cased."""
    n = _MARKERS.sub(" ", name or "")
    n = re.sub(r"[¨˘ˇ´`^~]\s*", "", n)                 # detached diacritics from PDF text ('¨Ozge', 'Sauc˘a')
    n = re.sub(r"\s+", " ", n).strip(" ,;.:·-–")
    if n.isupper() and len(n) > 3:
        n = " ".join(w.capitalize() if len(w) > 2 or not w.endswith(".") else w for w in n.split())
    return n


def last_name(author: str) -> str:
    """Family name of 'First Middle Last', 'Last, First' or 'J. van de Pol'."""
    a = clean_name(author)
    if not a:
        return ""
    if "," in a:
        return a.split(",")[0].strip()
    words = a.split()
    if len(words) == 1:
        return words[0]
    i = len(words) - 1
    while i > 1 and words[i - 1].lower() in PARTICLES:
        i -= 1
    if i > 0 and words[i - 1].lower() in PARTICLES:
        i -= 1
    return " ".join(words[i:]) if i > 0 else words[-1]


def split_authors(authors: str) -> list[str]:
    return [clean_name(a) for a in (authors or "").split(";") if clean_name(a)]


def short_authors(authors: str) -> str:
    """'Wood et al.' / 'Zary & Zary' / 'Reiser' — family name of the first author first."""
    parts = split_authors(authors)
    if not parts:
        return ""
    if len(parts) == 1:
        return last_name(parts[0])
    if len(parts) == 2:
        return f"{last_name(parts[0])} & {last_name(parts[1])}"
    return f"{last_name(parts[0])} et al."


def plausible_name(name: str) -> bool:
    n = clean_name(name)
    words = [w for w in n.replace(",", " ").split() if not re.fullmatch(r"[a-z]", w)]
    if not (2 <= len(words) <= 6) or len(n) > 60:
        return False
    for w in words:
        lw = w.lower().strip(".")
        if lw in NOT_NAMES:
            return False
        if lw in PARTICLES:
            continue
        if not re.fullmatch(r"[^\W\d_][^\W\d_'’\-\.]*\.?(-[^\W\d_]+)*", w):
            return False
        if not w[0].isupper():
            return False
        core = w.strip(".")
        if not n.isupper() and len(core) > 2 and re.search(r"[A-Z]{2}", core) and not re.fullmatch(r"[A-Z]{2}", core):
            return False                                # acronyms: LLM, RAG, SLMs, NLP
    return True


def plausible_authors(authors: str) -> bool:
    parts = split_authors(authors)
    if any(len(last_name(x)) < 2 for x in parts):
        return False
    if len(parts) == 1 and re.fullmatch(r"[A-Z][^\W\d_]+(-[A-Z][^\W\d_]+)?", parts[0]) and parts[0].lower() not in NOT_NAMES:
        return True                       # surname only (e.g. taken from a file name)
    return bool(parts) and all(plausible_name(p) for p in parts[:3])


def from_filename(stem: str) -> dict:
    """'Bennani_2026_analysis-of-chunking-strategies' → surname, year, readable title."""
    stem = re.sub(r"^(unknown|paper)_(nd|\d{4})_", "", stem, flags=re.I)
    m = re.match(r"^([A-Z][A-Za-z\-]+)[_ \-]+((?:19|20)\d{2})[_ \-]+(.{4,})$", stem)
    if not m or m.group(1).lower() in NOT_NAMES:
        return {}
    title = re.sub(r"[_\-]+", " ", m.group(3)).strip()
    return {"authors": m.group(1), "year": int(m.group(2)), "title": title[:1].upper() + title[1:]}


def _names_in_line(line: str) -> list[str]:
    return _name_info(line)[0]


def _name_info(line: str) -> tuple[list[str], int, bool]:
    """(author names, number of comma/and-separated parts, had affiliation markers) for a candidate author line."""
    if "@" in line or len(line) > 260 or "http" in line.lower():
        return [], 0, False
    marked = bool(_MARKERS.search(line))
    s = _MARKERS.sub(",", line)
    s = re.sub(r"^\s*(by|and)\s+", "", s, flags=re.I)
    parts = [p.strip(" .[]-") for p in re.split(r",|;|&|\band\b|\s{3,}", s, flags=re.I) if p.strip(" .[]-")]
    if not parts:
        return [], 0, marked
    names = [clean_name(p) for p in parts if plausible_name(p)]
    ok = names and len(names) >= len(parts) * 0.7
    return (names if ok else []), len(parts), marked


# --------------------------------------------------------------------- page heuristics
_CONNECT = {"for", "of", "in", "on", "with", "and", "using", "from", "the", "a", "an", "to", "via", "against", "without",
            "across", "between", "through", "toward", "towards", "into", "at", "by", "as", "or", "under", "over",
            "based", "about", "among", "during", "is", "are", "can", "how", "when", "does", "do", "vs", "versus"}
_AFFIL = re.compile(r"@|universit|institut|department|dept\b|school|faculty|college|laborator|research|centre|center\b|gmbh|"
                    r"\binc\b|academy|hospital|\blab\b|corporation|company|ministry", re.I)


def _lines(text: str) -> list[str]:
    return [l for l in (re.sub(r"\s+", " ", x).strip() for x in (text or "").splitlines()) if l]


def _is_boiler(l: str) -> bool:
    return bool(_BOILER.match(l) or _JOURNAL_HDR.search(l)) or re.fullmatch(r"[\d\W_]+", l) is not None


def guess_title_authors(text: str) -> tuple[str, str]:
    lines = _lines(text)[:70]
    n = len(lines)
    title: list[str] = []
    i = 0
    while i < n:
        l = lines[i]
        if _is_boiler(l) or (len(l) < 8 and not title):
            if title:
                if len(" ".join(title).split()) < 4:
                    title = []                       # a header fragment, not the title
                else:
                    break
            i += 1
            continue
        if title:
            if l.lower().startswith(("abstract", "keywords")):
                break
            last = title[-1].split()[-1].lower().strip(":,-–") if title[-1].split() else ""
            open_end = last in _CONNECT or title[-1].endswith((":", "-", "–", ","))
            names, nparts, marked = _name_info(l)
            nxt = lines[i + 1] if i + 1 < n else ""
            if names and len(names) >= 2 and len(names) == nparts:
                break
            if names and not open_end:
                nn, _np, nmark = _name_info(nxt)
                if len(names) >= 2 or marked or _AFFIL.search(nxt) or (nn and (nmark or len(nn) >= 2)):
                    break
            if not open_end and not names and re.search(r"@|universit|institut|department", l, re.I):
                break
        title.append(l)
        i += 1
        if len(title) >= 5 or sum(len(t) for t in title) > 260:
            break
    authors: list[str] = []
    gap = 0
    for j in range(i, min(n, i + 45)):
        l = lines[j]
        low = l.lower()
        if low.startswith(("abstract", "keywords", "1 introduction", "1. introduction", "introduction", "summary")):
            break
        names, nparts, marked = _name_info(l)
        nxt = lines[j + 1] if j + 1 < n else ""
        if names and (len(names) >= 2 or marked or authors or _AFFIL.search(nxt) or j == i):
            authors += [x for x in names if x not in authors]
            gap = 0
        else:
            gap += 1
            if (authors and gap > 7) or len(l) > 220:
                break
    t = re.sub(r"\s+", " ", " ".join(title)).strip(" *∗")
    t = re.sub(r"^(review article|research article|original article|article|technical report\.?)\s+", "", t, flags=re.I)
    t = re.sub(r"^[A-Z][A-Z\s\-]{6,}\d+\s+(?=[A-Z])", "", t)          # running head + page number
    first = title[0] if title else ""
    if _name_info(first)[0] or re.search(r"universit|frontiersin|wileyonlinelibrary|\.com\b|\.org\b|\(\d{4}\)\.", t, re.I):
        t = ""
    t = re.sub(r"(\w)- (\w)", r"\1-\2", t)
    t = unicodedata.normalize("NFKC", t)
    return t[:300], "; ".join(authors[:40])


_MONTH = r"(?:jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*"


def guess_year(text: str) -> int | None:
    return year_with_confidence(text)[0]


def year_with_confidence(text: str) -> tuple[int | None, bool]:
    """(year, strong). strong = taken from an explicit stamp (arXiv date, journal header, published/© line)."""
    now = _dt.date.today().year
    ok = lambda y: 1900 <= y <= now  # noqa: E731
    head = (text or "")[:6000]
    m = re.search(r"arXiv:\d{4}\.\d{4,5}(?:v\d+)?\s*\[[^\]]+\]\s*\d{1,2}\s+" + _MONTH + r"\s+((?:19|20)\d{2})", text or "", re.I)
    if m and ok(int(m.group(1))):
        return int(m.group(1)), True
    first = [l for l in _lines(head)[:6] if _JOURNAL_HDR.search(l) or _BOILER.match(l)]
    ys = [int(y) for l in first for y in re.findall(r"\b((?:19|20)\d{2})\b", l) if ok(int(y))]
    if ys:
        return max(ys), True
    strong = [int(y) for y in re.findall(
        r"(?:published|publication|accepted|posted date|©|\(c\)|c©|copyright)[^\n]{0,60}?\b((?:19|20)\d{2})\b", head, re.I) if ok(int(y))]
    if strong:
        return max(strong), True
    m = re.search(r"arXiv:(\d{2})(\d{2})\.\d{4,5}", text or "", re.I)
    if m and 1 <= int(m.group(2)) <= 12 and ok(2000 + int(m.group(1))):
        return 2000 + int(m.group(1)), True
    ys = [int(y) for y in re.findall(r"\b((?:19|20)\d{2})\b", head[:1500]) if ok(int(y))]
    if ys:
        return max(set(ys), key=lambda y: (ys.count(y), y)), False
    return None, False


# --------------------------------------------------------------------- judging stored values
def title_problem(title: str) -> str:
    from meinkorpus.core import pdfmeta
    t = (title or "").strip()
    if not pdfmeta.looks_like_title(t):
        return "looks like a file name"
    if _BOILER.match(t) or _JOURNAL_HDR.search(t):
        return "is a journal/proceedings header"
    if t[:1].islower():
        return "starts mid-sentence"
    if re.search(r"[a-z]\d(,\d)*[,∗\*†]", t) or re.search(r"[∗†‡]", t):
        return "contains author names"
    if len(t.split()) < 3:
        return "too short"
    return ""


def year_problem(year: int | None) -> str:
    if not year:
        return "missing"
    if year > _dt.date.today().year or year < 1900:
        return "implausible"
    return ""


def problems(p: "Paper") -> list[str]:
    out = []
    if (tp := title_problem(p.title)):
        out.append(f"title {tp}")
    if not p.authors.strip():
        out.append("no authors")
    elif not plausible_authors(p.authors):
        out.append("authors are not names")
    if (yp := year_problem(p.year)):
        out.append(f"year {yp}")
    return out


# --------------------------------------------------------------------- local model
AI_PROMPT = (
    "Below is the text of the first page of a scientific paper (PDF text extraction; words may be glued together or "
    "split). Extract its bibliographic details. Reply with ONE JSON object and nothing else:\n"
    '{"title": "full paper title", "authors": ["First Last", "First Last"], "year": 2025, "venue": "journal or conference or empty"}\n'
    "Rules: the title is the paper's own title (not the journal, proceedings or section name); list ALL authors in order, "
    "given name first, without numbers, symbols or affiliations; year = publication year stated on the page (null if "
    "none is stated); copy, do not invent.\n\nFIRST PAGE:\n"
)


def ai_extract(client, model: str, page_text: str) -> dict:
    out = client.chat(model, [{"role": "system", "content": "You extract bibliographic metadata. Output JSON only."},
                              {"role": "user", "content": AI_PROMPT + page_text[:3500]}], num_ctx=4096, temperature=0.0)
    out = re.sub(r"<think>.*?</think>", "", out or "", flags=re.S)
    m = re.search(r"\{.*\}", out, re.S)
    if not m:
        return {}
    try:
        d = json.loads(m.group(0))
    except Exception:  # noqa: BLE001
        return {}
    return d if isinstance(d, dict) else {}


def _in_text(needle: str, hay_key: str, ratio: float = 0.75) -> bool:
    """Are (most of) the words of `needle` present in the page text? Robust to glued / split words."""
    words = [w for w in re.findall(r"[^\W\d_]{3,}", needle)]
    if not words:
        return False
    hit = sum(1 for w in words if _strip_accents_key(w) in hay_key)
    return hit / len(words) >= ratio


def validate_ai(d: dict, page_text: str) -> dict:
    """Keep only what can be verified against the page."""
    key = _strip_accents_key(page_text[:8000])
    out: dict = {}
    t = re.sub(r"\s+", " ", str(d.get("title") or "")).strip()
    if 8 <= len(t) <= 300 and _in_text(t, key, 0.8) and not title_problem(t) and not re.fullmatch(r"[A-Z\s\-:]+\d*", t):
        out["title"] = t
    auths = d.get("authors") or []
    if isinstance(auths, str):
        auths = re.split(r";|,| and ", auths)
    good = []
    for a in auths:
        a = clean_name(str(a))
        if a and _strip_accents_key(last_name(a)) in key and len(a.split()) <= 6:
            good.append(a)
    if good and len(good) >= max(1, len(auths) * 0.6):
        out["authors"] = "; ".join(good)
    try:
        y = int(d.get("year")) if d.get("year") else None
    except (TypeError, ValueError):
        y = None
    if y and not year_problem(y) and str(y) in page_text[:8000]:
        out["year"] = y
    v = re.sub(r"\s+", " ", str(d.get("venue") or "")).strip()
    if 4 <= len(v) <= 150 and _in_text(v, key, 0.8):
        out["venue"] = v
    return out


# --------------------------------------------------------------------- proposals
def propose(db: "Database", p: "Paper", client=None, model: str = "", force: bool = False) -> dict:
    """Changes worth making for this paper: {field: (old, new)}. With force=False only fields that look wrong
    (or are empty) are replaced."""
    pages = db.text_of(p.id) if db.has_text(p.id) else []
    page0 = (pages[0] if pages else "")
    if len(page0.strip()) < 200 and len(pages) > 1:
        page0 += "\n" + pages[1]
    if not page0.strip():
        fn = from_filename(p.title) or from_filename(re.sub(r"\.pdf$", "", p.file_path or "", flags=re.I))
        out = {}
        if fn:
            if fn["title"] != p.title and title_problem(p.title):
                out["title"] = (p.title, fn["title"])
            if not plausible_authors(p.authors):
                out["authors"] = (p.authors, fn["authors"])
            if year_problem(p.year):
                out["year"] = (p.year, fn["year"])
        return out
    h_title, h_auth = guess_title_authors(page0)
    cand = {"title": h_title if not title_problem(h_title) else "", "authors": h_auth if plausible_authors(h_auth) else "",
            "year": None, "venue": ""}
    h_year, strong = year_with_confidence("\n".join(pages[:2]))
    cand["year"] = h_year
    ai_authors = False
    if client is not None:
        try:
            ai = validate_ai(ai_extract(client, model, page0), page0)
        except Exception:  # noqa: BLE001
            ai = {}
        at = ai.get("title", "")
        if at:
            ht = cand["title"]
            norm = lambda x: re.sub(r"\W+", " ", unicodedata.normalize("NFKC", x)).strip().lower()  # noqa: E731
            # the model sometimes returns only the first line of a multi-line title: keep the longer heuristic one
            if not (ht and norm(ht).startswith(norm(at)) and len(ht) > len(at)):
                cand["title"] = at
        if ai.get("authors") and all(len(last_name(x)) >= 2 for x in split_authors(ai["authors"])):
            cand["authors"] = ai["authors"]
            ai_authors = True
        if ai.get("venue"):
            cand["venue"] = ai["venue"]
        if ai.get("year") and not strong:
            cand["year"], strong = ai["year"], True
    changes: dict = {}
    if cand["title"] and cand["title"] != p.title and (force or title_problem(p.title)
                                                        or (cand["title"].lower().startswith(p.title.lower().rstrip("*∗ ")) and len(cand["title"]) > len(p.title) + 3)):
        changes["title"] = (p.title, cand["title"])
    if cand["authors"] and cand["authors"] != p.authors:
        old_n, new_n = len(split_authors(p.authors)), len(split_authors(cand["authors"]))
        same_first = last_name((p.authors or "").split(";")[0]).lower() == last_name(cand["authors"].split(";")[0]).lower()
        if force or not plausible_authors(p.authors) or (new_n > old_n and (same_first or ai_authors)) \
                or (ai_authors and not same_first):
            changes["authors"] = (p.authors, cand["authors"])
    if "authors" not in changes:
        cleaned = "; ".join(split_authors(p.authors))
        if cleaned and cleaned != p.authors and plausible_authors(cleaned):
            changes["authors"] = (p.authors, cleaned)
    if cand["year"] and cand["year"] != p.year and (force or year_problem(p.year) or strong):
        changes["year"] = (p.year, cand["year"])
    elif not cand["year"] and year_problem(p.year) == "implausible":
        changes["year"] = (p.year, None)
    if cand["venue"] and not p.venue:
        changes["venue"] = (p.venue, cand["venue"])
    return changes


def apply(db: "Database", paper_id: int, changes: dict) -> None:
    fields = {k: new for k, (_old, new) in changes.items()}
    if not fields:
        return
    if "year" in fields and fields["year"] is None:
        db.conn.execute("UPDATE papers SET year = NULL WHERE id = ?", (paper_id,))
        db.conn.commit()
        fields.pop("year")
    p = db.get_paper(paper_id)
    if fields:
        db.update_paper(paper_id, **fields)
    # the citation key was built from the old author/year: renew it unless the user's notes already cite it
    if p and ({"authors", "year"} & set(changes)) and not db.backlinks(paper_id):
        db.conn.execute("UPDATE papers SET bibkey = '' WHERE id = ?", (paper_id,))
        db.conn.commit()
        db.ensure_bibkeys()
