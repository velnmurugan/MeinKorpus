"""Reference-list extraction (offline, heuristic).

Parses each paper's reference section into entries (authors, year, title, venue, doi), stores them in
`refs`, groups identical works across papers (`work_key`), and links entries to library papers when
they match. Accuracy ~80–90 % on ACM/APA/IEEE lists; raw text is kept so the user can check.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from meinkorpus.core import citations
from meinkorpus.core.db import Database, _title_key

SCHEMA = """
CREATE TABLE IF NOT EXISTS refs (
    id         INTEGER PRIMARY KEY,
    paper_id   INTEGER NOT NULL REFERENCES papers(id) ON DELETE CASCADE,  -- citing paper
    idx        INTEGER NOT NULL,
    raw        TEXT NOT NULL,
    authors    TEXT NOT NULL DEFAULT '',
    year       INTEGER,
    title      TEXT NOT NULL DEFAULT '',
    venue      TEXT NOT NULL DEFAULT '',
    doi        TEXT NOT NULL DEFAULT '',
    work_key   TEXT NOT NULL DEFAULT '',
    matched_id INTEGER REFERENCES papers(id) ON DELETE SET NULL,          -- library paper if present
    UNIQUE (paper_id, idx)
);
CREATE INDEX IF NOT EXISTS refs_key ON refs(work_key);
"""

YEAR = re.compile(r"\b(19[5-9]\d|20[0-4]\d)[a-z]?\b")
DOI = re.compile(r"(?:doi:\s*|https?://doi\.org/)?\b(10\.\d{4,9}/[^\s,;]+)", re.I)


def ensure(db: Database) -> None:
    db.conn.executescript(SCHEMA)
    db.conn.commit()


# ------------------------------------------------------------------ parsing
def split_entries(ref_text: str) -> list[str]:
    """Split a reference section into entries. Handles [n], n., and author-year (hanging) styles."""
    t = ref_text.replace("\r", "")
    # join hyphenated line breaks and soft wraps
    t = re.sub(r"-\n(?=[a-z])", "", t)
    if re.search(r"^\s*\[\d{1,3}\]", t, re.M):
        parts = re.split(r"\n?\s*(?=\[\d{1,3}\]\s)", t)
        entries = [re.sub(r"^\[\d{1,3}\]\s*", "", p).strip() for p in parts]
    elif re.search(r"^\s*\d{1,3}\.\s+[A-Z]", t, re.M) and len(re.findall(r"^\s*\d{1,3}\.\s+[A-Z]", t, re.M)) >= 3:
        parts = re.split(r"\n\s*(?=\d{1,3}\.\s+[A-Z])", t)
        entries = [re.sub(r"^\d{1,3}\.\s*", "", p).strip() for p in parts]
    else:
        # author-year: new entry starts at a line beginning with "Lastname, X." or "Lastname X" after a line ending with "." or page/doi
        lines = [l.strip() for l in t.split("\n") if l.strip()]
        entries, cur = [], ""
        for l in lines:
            starts = bool(re.match(r"^[A-ZÄÖÜ][\w'’\-]+,\s+[A-Z]\.", l)) or bool(re.match(r"^[A-ZÄÖÜ][\w'’\-]+,\s+[A-Z][a-z]+", l) and YEAR.search(l))
            if starts and cur and (cur.rstrip().endswith((".", ")")) or re.search(r"\d\s*$", cur) or "doi" in cur.lower()[-60:]):
                entries.append(cur.strip())
                cur = l
            else:
                cur = (cur + " " + l).strip()
        if cur:
            entries.append(cur.strip())
    out = []
    for e in entries:
        e = re.sub(r"\s+", " ", e).strip()
        if len(e) > 25 and YEAR.search(e):
            out.append(e)
    return out


@dataclass
class Ref:
    raw: str
    authors: str = ""
    year: int | None = None
    title: str = ""
    venue: str = ""
    doi: str = ""

    @property
    def work_key(self) -> str:
        if self.doi:
            return "doi:" + self.doi.lower().rstrip(".")
        k = _title_key(self.title)
        if len(k) >= 12:
            return "t:" + k[:80]
        fa = (self.authors.split(";")[0].split(",")[0] if self.authors else "").strip().lower()
        return f"a:{fa}:{self.year or ''}:{k[:30]}"


def _authors_from(s: str) -> str:
    s = s.strip(" .,;")
    if re.search(r",\s*[A-Z]$", s):
        s += "."
    # APA: "Last, I. I., Last, I., & Last, I."
    apa = re.findall(r"([A-ZÄÖÜ][\w'’\-]+(?:\s[A-ZÄÖÜ][\w'’\-]+)*),\s*((?:[A-Z]\.\s?-?)+)", s)
    if apa and sum(len(a) + len(b) for a, b in apa) > 0.5 * len(s):
        return "; ".join(f"{last}, {ini.strip()}" for last, ini in apa[:12])
    s = re.sub(r",?\s+and\s+", "; ", s)
    s = re.sub(r",\s+&\s+", "; ", s)
    parts = [p.strip() for p in re.split(r";|,(?=\s*[A-Z][a-z]+\s+[A-Z])", s) if p.strip()]
    norm = []
    for p in parts[:12]:
        p = p.strip(" .")
        if "," in p:
            norm.append(p)
        else:
            w = p.split()
            if len(w) >= 2:
                norm.append(f"{w[-1]}, {' '.join(w[:-1])}")
            elif w:
                norm.append(w[0])
    return "; ".join(norm)


def parse_entry(raw: str) -> Ref:
    r = Ref(raw=raw)
    m = DOI.search(raw)
    if m:
        r.doi = m.group(1).rstrip(".,;)")
    ym = YEAR.search(raw)
    if ym:
        r.year = int(ym.group(1))
    body = raw[:m.start()] if m else raw
    if ym:
        before, after = body[:ym.start()], body[ym.end():]
        # ACM / APA: authors. YEAR. Title. Venue...
        before = re.sub(r"[\s.(]*$", "", before)
        r.authors = _authors_from(before)
        after = after.lstrip(" .):")
        after = re.sub(r"\bIn(?=[A-Z])", "In ", after)                      # "InProceedings" -> "In Proceedings"
        after = re.sub(r"(?<=[a-z])\.(?=[A-Z][a-z])", ". ", after)          # "Learning.Learning" -> "Learning. Learning"
        after = re.sub(r"(?<=[a-z])(?=\d{1,3}\s*[,(])", " ", after)        # "Instruction29 (2014)" -> "Instruction 29 (2014)"
        segs = [x.strip() for x in re.split(r"(?<!\b[A-Z])(?<!\bvol)(?<!\bno)(?<!\bpp)\.\s+(?=[A-Z\"“])", after) if x.strip()]
        if segs:
            r.title = segs[0].strip(" .\"“”")
            rest = " ".join(segs[1:])
            vm = re.match(r"(?:In\s*:\s*|In\s+)?([^.(]{4,140}?)(?=\s*(?:\(|,\s*\d|\d+\s*\(|\.|$))", rest)
            if vm:
                r.venue = vm.group(1).strip(" .,:")
        # IEEE style: authors, "Title," Venue, ...
        q = re.search(r"[\"“]([^\"”]{10,300})[\"”]", raw)
        if q:
            r.title = q.group(1).strip(" ,.")
    else:
        r.title = raw[:120]
    if len(r.title) > 300:
        r.title = r.title[:300]
    return r


# ----------------------------------------------------------------- extraction
def extract_for_paper(db: Database, paper_id: int) -> int:
    ensure(db)
    pages = db.text_of(paper_id)
    if not pages:
        return 0
    ref_text = citations.reference_text(pages)
    # cut trailing appendix if any
    ref_text = re.split(r"\n\s*(appendix|supplementary material)\b", ref_text, flags=re.I)[0]
    entries = split_entries(ref_text)
    db.conn.execute("DELETE FROM refs WHERE paper_id = ?", (paper_id,))
    lib = {_title_key(p.title): p.id for p in db.list_papers() if len(_title_key(p.title)) >= 12}
    lib_doi = {p.doi.lower(): p.id for p in db.list_papers() if p.doi}
    rows = []
    for i, raw in enumerate(entries):
        r = parse_entry(raw)
        matched = lib_doi.get(r.doi.lower()) if r.doi else None
        if not matched:
            k = _title_key(r.title)
            matched = lib.get(k)
            if not matched and len(k) >= 25:
                matched = next((pid for lk, pid in lib.items() if k in lk or lk in k), None)
        if matched == paper_id:
            matched = None
        rows.append((paper_id, i, raw, r.authors, r.year, r.title, r.venue, r.doi, r.work_key, matched))
    db.conn.executemany(
        "INSERT INTO refs (paper_id, idx, raw, authors, year, title, venue, doi, work_key, matched_id) VALUES (?,?,?,?,?,?,?,?,?,?)", rows)
    db.conn.commit()
    # matched refs also become 'cites' links
    for row in rows:
        if row[9]:
            db.add_link(paper_id, row[9], "cites", auto=True, context=citations.citation_context(pages, db.get_paper(row[9])))
    return len(rows)


def extract_all(db: Database, progress=None, only_missing: bool = True) -> int:
    ensure(db)
    papers = [p for p in db.list_papers(has_pdf=True)]
    done = {r["paper_id"] for r in db.conn.execute("SELECT DISTINCT paper_id FROM refs")}
    todo = [p for p in papers if not only_missing or p.id not in done]
    n = 0
    for i, p in enumerate(todo):
        if progress:
            progress(i, len(todo), p.title)
        n += extract_for_paper(db, p.id)
    return n


def rematch(db: Database) -> int:
    """After new imports: link refs to papers that are now in the library."""
    ensure(db)
    lib = {_title_key(p.title): p.id for p in db.list_papers() if len(_title_key(p.title)) >= 12}
    lib_doi = {p.doi.lower(): p.id for p in db.list_papers() if p.doi}
    n = 0
    for r in db.conn.execute("SELECT id, paper_id, title, doi FROM refs WHERE matched_id IS NULL").fetchall():
        m = lib_doi.get((r["doi"] or "").lower()) or lib.get(_title_key(r["title"]))
        if m and m != r["paper_id"]:
            db.conn.execute("UPDATE refs SET matched_id = ? WHERE id = ?", (m, r["id"]))
            db.add_link(r["paper_id"], m, "cites", auto=True)
            n += 1
    db.conn.commit()
    return n


# ------------------------------------------------------------------- queries
def refs_of(db: Database, paper_id: int) -> list[dict]:
    ensure(db)
    return [dict(r) for r in db.conn.execute("SELECT * FROM refs WHERE paper_id = ? ORDER BY idx", (paper_id,))]


def cited_works(db: Database, min_count: int = 1, only_missing: bool = False) -> list[dict]:
    """Distinct cited works across the library with how many library papers cite them."""
    ensure(db)
    sql = ("SELECT work_key, MIN(title) title, MIN(authors) authors, MIN(year) year, MIN(venue) venue, MIN(doi) doi, "
           "MAX(matched_id) matched_id, COUNT(DISTINCT paper_id) n, GROUP_CONCAT(DISTINCT paper_id) citing "
           "FROM refs WHERE work_key != '' GROUP BY work_key HAVING n >= ? ")
    if only_missing:
        sql += "AND matched_id IS NULL "
    sql += "ORDER BY n DESC, year DESC"
    out = []
    for r in db.conn.execute(sql, (min_count,)):
        d = dict(r)
        d["citing"] = [int(x) for x in str(d["citing"]).split(",") if x]
        out.append(d)
    return out


def promote(db: Database, work_key: str) -> int:
    """Create a reference-only library record for a cited work and link citing papers to it."""
    from meinkorpus.core import library
    r = db.conn.execute("SELECT * FROM refs WHERE work_key = ? ORDER BY length(title) DESC LIMIT 1", (work_key,)).fetchone()
    if not r:
        return 0
    pid = library.add_reference(db, title=r["title"] or r["raw"][:200], authors=r["authors"], year=r["year"], venue=r["venue"], doi=r["doi"])
    db.conn.execute("UPDATE refs SET matched_id = ? WHERE work_key = ?", (pid, work_key))
    db.conn.commit()
    for row in db.conn.execute("SELECT DISTINCT paper_id FROM refs WHERE work_key = ?", (work_key,)).fetchall():
        db.add_link(row["paper_id"], pid, "cites", auto=True)
    return pid


def stats(db: Database) -> dict:
    ensure(db)
    r = db.conn.execute("SELECT COUNT(*) n, COUNT(DISTINCT work_key) works, SUM(matched_id IS NOT NULL) matched, COUNT(DISTINCT paper_id) papers FROM refs").fetchone()
    return {"refs": r["n"] or 0, "works": r["works"] or 0, "matched": r["matched"] or 0, "papers": r["papers"] or 0}
