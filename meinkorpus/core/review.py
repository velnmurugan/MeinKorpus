"""Systematic / scoping review support (PRISMA 2020 workflow), offline.

A review project is attached to a collection. Each paper in the collection moves through stages
identified → title/abstract screening → full-text screening → included, or is excluded with a reason from the
project's own exclusion list. Search runs are logged for the methods section, the PRISMA flow numbers and diagram
are derived from the data, extraction fields and quality-appraisal items are defined per project, and a second
reviewer's decisions can be imported (CSV) to compute agreement (Cohen's kappa).
"""
from __future__ import annotations

import csv
import datetime as _dt
import io
import json
from dataclasses import dataclass

from meinkorpus.core.db import Database

SCHEMA = """
CREATE TABLE IF NOT EXISTS review_projects (
    id          INTEGER PRIMARY KEY,
    list_id     INTEGER NOT NULL UNIQUE REFERENCES lists(id) ON DELETE CASCADE,
    question    TEXT NOT NULL DEFAULT '',
    inclusion   TEXT NOT NULL DEFAULT '[]',   -- json list of criteria
    exclusion   TEXT NOT NULL DEFAULT '[]',   -- json list of reason labels
    fields      TEXT NOT NULL DEFAULT '[]',   -- json list of extraction field names
    appraisal   TEXT NOT NULL DEFAULT '[]',   -- json list of appraisal items
    created_at  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS review_papers (
    project_id  INTEGER NOT NULL REFERENCES review_projects(id) ON DELETE CASCADE,
    paper_id    INTEGER NOT NULL REFERENCES papers(id) ON DELETE CASCADE,
    stage       TEXT NOT NULL DEFAULT 'identified',   -- identified | screened | fulltext | included | excluded
    excluded_at TEXT NOT NULL DEFAULT '',             -- stage at which it was excluded
    reason      TEXT NOT NULL DEFAULT '',
    note        TEXT NOT NULL DEFAULT '',
    decided_at  TEXT NOT NULL DEFAULT '',
    ai_verdict  TEXT NOT NULL DEFAULT '',             -- include | exclude | unsure
    ai_reason   TEXT NOT NULL DEFAULT '',
    second      TEXT NOT NULL DEFAULT '',             -- second reviewer: include | exclude
    second_reason TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (project_id, paper_id)
);
CREATE TABLE IF NOT EXISTS review_searches (
    id          INTEGER PRIMARY KEY,
    project_id  INTEGER NOT NULL REFERENCES review_projects(id) ON DELETE CASCADE,
    database    TEXT NOT NULL DEFAULT '',
    query       TEXT NOT NULL DEFAULT '',
    date        TEXT NOT NULL DEFAULT '',
    hits        INTEGER NOT NULL DEFAULT 0,
    imported    INTEGER NOT NULL DEFAULT 0,
    duplicates  INTEGER NOT NULL DEFAULT 0,
    note        TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS review_values (
    project_id  INTEGER NOT NULL,
    paper_id    INTEGER NOT NULL,
    kind        TEXT NOT NULL,          -- field | appraisal
    name        TEXT NOT NULL,
    value       TEXT NOT NULL DEFAULT '',
    PRIMARY KEY (project_id, paper_id, kind, name)
);
"""

STAGES = ["identified", "screened", "fulltext", "included", "excluded"]
STAGE_LABELS = {"identified": "Identified", "screened": "Title/abstract OK", "fulltext": "Full text OK",
                "included": "Included", "excluded": "Excluded"}
NEXT = {"identified": "screened", "screened": "fulltext", "fulltext": "included", "included": "included"}
SCREEN_STAGE_OF = {"identified": "title/abstract", "screened": "full text", "fulltext": "full text"}
DEFAULT_EXCLUSION = ["Not the population", "Not the intervention / topic", "No empirical data", "Wrong publication type",
                     "Language", "Before date range", "Duplicate", "Full text not available", "Other"]
DEFAULT_FIELDS = ["Country", "Population / sample", "Sample size", "Design", "Intervention", "Comparison",
                  "Outcome measures", "Main finding", "Limitations"]
DEFAULT_APPRAISAL = ["Clear research question", "Appropriate design", "Sample described", "Valid measures",
                     "Analysis adequate", "Limitations discussed"]


def ensure(db: Database) -> None:
    db.conn.executescript(SCHEMA)


def _now() -> str:
    return _dt.datetime.now().isoformat(timespec="seconds")


# ------------------------------------------------------------------ project
def project_for_list(db: Database, list_id: int) -> dict | None:
    ensure(db)
    r = db.conn.execute("SELECT * FROM review_projects WHERE list_id = ?", (list_id,)).fetchone()
    return _proj(r) if r else None


def _proj(r) -> dict:
    d = dict(r)
    for k in ("inclusion", "exclusion", "fields", "appraisal"):
        d[k] = json.loads(d[k] or "[]")
    return d


def create_project(db: Database, list_id: int, question: str = "") -> dict:
    ensure(db)
    db.conn.execute("INSERT OR IGNORE INTO review_projects (list_id, question, inclusion, exclusion, fields, appraisal, created_at) "
                    "VALUES (?,?,?,?,?,?,?)",
                    (list_id, question, "[]", json.dumps(DEFAULT_EXCLUSION), json.dumps(DEFAULT_FIELDS),
                     json.dumps(DEFAULT_APPRAISAL), _now()))
    db.conn.commit()
    p = project_for_list(db, list_id)
    sync_papers(db, p["id"])
    return p


def update_project(db: Database, pid: int, **fields) -> None:
    for k in ("inclusion", "exclusion", "fields", "appraisal"):
        if k in fields and not isinstance(fields[k], str):
            fields[k] = json.dumps(fields[k])
    sets = ", ".join(f"{k} = ?" for k in fields)
    db.conn.execute(f"UPDATE review_projects SET {sets} WHERE id = ?", (*fields.values(), pid))
    db.conn.commit()


def sync_papers(db: Database, pid: int) -> int:
    """Every paper of the collection (and sub-collections) gets a review row; returns number added."""
    p = db.conn.execute("SELECT list_id FROM review_projects WHERE id = ?", (pid,)).fetchone()
    if not p:
        return 0
    ids = [x.id for x in db.list_papers(list_id=p["list_id"])]
    have = {r["paper_id"] for r in db.conn.execute("SELECT paper_id FROM review_papers WHERE project_id = ?", (pid,))}
    new = [i for i in ids if i not in have]
    db.conn.executemany("INSERT OR IGNORE INTO review_papers (project_id, paper_id) VALUES (?, ?)", [(pid, i) for i in new])
    gone = [i for i in have if i not in ids]
    if gone:
        db.conn.executemany("DELETE FROM review_papers WHERE project_id = ? AND paper_id = ?", [(pid, i) for i in gone])
    db.conn.commit()
    return len(new)


# ------------------------------------------------------------------ screening
def rows(db: Database, pid: int, stage: str | None = None) -> list[dict]:
    sql = ("SELECT rp.*, p.title, p.authors, p.year, p.abstract, p.bibkey, p.file_path FROM review_papers rp JOIN papers p ON p.id = rp.paper_id "
           "WHERE rp.project_id = ?")
    args: list = [pid]
    if stage:
        sql += " AND rp.stage = ?"
        args.append(stage)
    sql += " ORDER BY p.year DESC, p.title"
    return [dict(r) for r in db.conn.execute(sql, args)]


def decide(db: Database, pid: int, paper_id: int, include: bool, reason: str = "", note: str = "") -> str:
    """Advance one stage (include) or exclude at the current stage. Returns the new stage."""
    r = db.conn.execute("SELECT stage FROM review_papers WHERE project_id = ? AND paper_id = ?", (pid, paper_id)).fetchone()
    cur = r["stage"] if r else "identified"
    if cur == "excluded":
        cur = "identified"
    if include:
        new = NEXT.get(cur, "included")
        db.conn.execute("UPDATE review_papers SET stage = ?, excluded_at = '', reason = '', note = ?, decided_at = ? "
                        "WHERE project_id = ? AND paper_id = ?", (new, note, _now(), pid, paper_id))
    else:
        new = "excluded"
        db.conn.execute("UPDATE review_papers SET stage = 'excluded', excluded_at = ?, reason = ?, note = ?, decided_at = ? "
                        "WHERE project_id = ? AND paper_id = ?", (SCREEN_STAGE_OF.get(cur, "title/abstract"), reason, note, _now(), pid, paper_id))
    db.conn.commit()
    return new


def reset(db: Database, pid: int, paper_id: int) -> None:
    db.conn.execute("UPDATE review_papers SET stage = 'identified', excluded_at = '', reason = '', decided_at = '' "
                    "WHERE project_id = ? AND paper_id = ?", (pid, paper_id))
    db.conn.commit()


def set_ai(db: Database, pid: int, paper_id: int, verdict: str, reason: str) -> None:
    db.conn.execute("UPDATE review_papers SET ai_verdict = ?, ai_reason = ? WHERE project_id = ? AND paper_id = ?",
                    (verdict, reason[:500], pid, paper_id))
    db.conn.commit()


# ------------------------------------------------------------------ searches
def searches(db: Database, pid: int) -> list[dict]:
    return [dict(r) for r in db.conn.execute("SELECT * FROM review_searches WHERE project_id = ? ORDER BY date, id", (pid,))]


def add_search(db: Database, pid: int, **f) -> int:
    cols = ["project_id"] + list(f)
    cur = db.conn.execute(f"INSERT INTO review_searches ({', '.join(cols)}) VALUES ({', '.join('?' for _ in cols)})", (pid, *f.values()))
    db.conn.commit()
    return cur.lastrowid


def update_search(db: Database, sid: int, **f) -> None:
    db.conn.execute(f"UPDATE review_searches SET {', '.join(k + ' = ?' for k in f)} WHERE id = ?", (*f.values(), sid))
    db.conn.commit()


def delete_search(db: Database, sid: int) -> None:
    db.conn.execute("DELETE FROM review_searches WHERE id = ?", (sid,))
    db.conn.commit()


# ------------------------------------------------------------------ values
def values(db: Database, pid: int, kind: str) -> dict[tuple[int, str], str]:
    return {(r["paper_id"], r["name"]): r["value"] for r in db.conn.execute(
        "SELECT paper_id, name, value FROM review_values WHERE project_id = ? AND kind = ?", (pid, kind))}


def set_value(db: Database, pid: int, paper_id: int, kind: str, name: str, value: str) -> None:
    db.conn.execute("INSERT INTO review_values (project_id, paper_id, kind, name, value) VALUES (?,?,?,?,?) "
                    "ON CONFLICT(project_id, paper_id, kind, name) DO UPDATE SET value = excluded.value",
                    (pid, paper_id, kind, name, value))
    db.conn.commit()


def appraisal_scores(db: Database, pid: int) -> dict[int, tuple[int, int]]:
    """paper_id -> (points, max). Items are scored 0 / 1 / 2 (no / partly / yes)."""
    proj = _proj(db.conn.execute("SELECT * FROM review_projects WHERE id = ?", (pid,)).fetchone())
    vals = values(db, pid, "appraisal")
    out = {}
    for r in rows(db, pid):
        pts = sum(int(vals.get((r["paper_id"], it), "0") or 0) for it in proj["appraisal"])
        out[r["paper_id"]] = (pts, 2 * len(proj["appraisal"]))
    return out


# ------------------------------------------------------------------ PRISMA
@dataclass
class Flow:
    identified_db: int
    identified_other: int
    duplicates: int
    screened: int
    excluded_ta: int
    fulltext: int
    excluded_ft: dict
    included: int
    searches: list[dict]


def flow(db: Database, pid: int) -> Flow:
    s = searches(db, pid)
    ident_db = sum(x["imported"] or x["hits"] or 0 for x in s if x["database"].lower() not in ("other", "citation searching", "hand search", "snowballing"))
    ident_other = sum(x["imported"] or x["hits"] or 0 for x in s if x["database"].lower() in ("other", "citation searching", "hand search", "snowballing"))
    dup = sum(x["duplicates"] or 0 for x in s)
    rs = rows(db, pid)
    n_records = len(rs)
    if not s:
        ident_db = n_records
    screened = n_records
    excl_ta = sum(1 for r in rs if r["stage"] == "excluded" and r["excluded_at"] == "title/abstract")
    ft = sum(1 for r in rs if r["stage"] in ("screened", "fulltext", "included") or (r["stage"] == "excluded" and r["excluded_at"] == "full text"))
    excl_ft: dict = {}
    for r in rs:
        if r["stage"] == "excluded" and r["excluded_at"] == "full text":
            excl_ft[r["reason"] or "no reason given"] = excl_ft.get(r["reason"] or "no reason given", 0) + 1
    inc = sum(1 for r in rs if r["stage"] == "included")
    return Flow(ident_db, ident_other, dup, screened, excl_ta, ft, excl_ft, inc, s)


def flow_table(f: Flow) -> list[tuple[str, int | str]]:
    t = [("Records identified from databases", f.identified_db)]
    if f.identified_other:
        t.append(("Records identified from other sources", f.identified_other))
    t += [("Duplicates removed", f.duplicates), ("Records screened (title/abstract)", f.screened),
          ("Records excluded at title/abstract", f.excluded_ta), ("Reports assessed for eligibility (full text)", f.fulltext),
          ("Reports excluded at full text", sum(f.excluded_ft.values()))]
    for reason, n in sorted(f.excluded_ft.items(), key=lambda x: -x[1]):
        t.append((f"    – {reason}", n))
    t.append(("Studies included in review", f.included))
    return t


def prisma_svg(f: Flow, title: str = "") -> str:
    """PRISMA 2020-style flow diagram as SVG."""
    def box(x, y, w, h, lines, fill="#ffffff"):
        out = [f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="4" fill="{fill}" stroke="#37474f" stroke-width="1.2"/>']
        for i, l in enumerate(lines):
            out.append(f'<text x="{x + 10}" y="{y + 20 + i * 16}" font-family="Arial, Helvetica, sans-serif" font-size="12" fill="#263238">{_esc(l)}</text>')
        return "\n".join(out)

    def arrow(x1, y1, x2, y2):
        return f'<line x1="{x1}" y1="{y1}" x2="{x2}" y2="{y2}" stroke="#37474f" stroke-width="1.2" marker-end="url(#a)"/>'

    W, H = 760, 620
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" viewBox="0 0 {W} {H}">',
             '<defs><marker id="a" markerWidth="8" markerHeight="8" refX="7" refY="4" orient="auto"><path d="M0,0 L8,4 L0,8 z" fill="#37474f"/></marker></defs>',
             f'<rect width="{W}" height="{H}" fill="#ffffff"/>']
    if title:
        parts.append(f'<text x="20" y="24" font-family="Arial" font-size="14" font-weight="bold" fill="#263238">{_esc(title[:90])}</text>')
    # side labels
    for y, lab in ((60, "Identification"), (230, "Screening"), (500, "Included")):
        parts.append(f'<rect x="10" y="{y}" width="26" height="120" fill="#e3f2fd" stroke="#90caf9"/>'
                     f'<text transform="translate(27,{y + 110}) rotate(-90)" font-family="Arial" font-size="11" fill="#1565c0">{lab}</text>')
    ident = [f"Records identified from databases (n = {f.identified_db})"]
    for s in f.searches[:5]:
        ident.append(f"  {s['database']}: n = {s['imported'] or s['hits']}")
    if f.identified_other:
        ident.append(f"Other sources (n = {f.identified_other})")
    parts.append(box(60, 50, 330, 20 + 16 * len(ident), ident))
    parts.append(box(430, 50, 300, 52, [f"Duplicates removed (n = {f.duplicates})"]))
    parts.append(arrow(390, 76, 430, 76))
    y = 50 + 20 + 16 * len(ident) + 30
    parts.append(arrow(225, y - 30, 225, y))
    parts.append(box(60, y, 330, 52, [f"Records screened (title/abstract) (n = {f.screened})"]))
    parts.append(box(430, y, 300, 52, [f"Records excluded (n = {f.excluded_ta})"]))
    parts.append(arrow(390, y + 26, 430, y + 26))
    y2 = y + 90
    parts.append(arrow(225, y + 52, 225, y2))
    parts.append(box(60, y2, 330, 52, [f"Reports assessed for eligibility (n = {f.fulltext})"]))
    excl = [f"Reports excluded (n = {sum(f.excluded_ft.values())})"] + [f"  {r}: n = {n}" for r, n in sorted(f.excluded_ft.items(), key=lambda x: -x[1])[:8]]
    parts.append(box(430, y2, 300, 20 + 16 * len(excl), excl))
    parts.append(arrow(390, y2 + 26, 430, y2 + 26))
    y3 = max(y2 + 90, 500)
    parts.append(arrow(225, y2 + 52, 225, y3))
    parts.append(box(60, y3, 330, 52, [f"Studies included in review (n = {f.included})"], fill="#e8f5e9"))
    parts.append(f'<text x="20" y="{H - 12}" font-family="Arial" font-size="9" fill="#90a4ae">Flow diagram after PRISMA 2020 (Page et al., 2021). Generated by MeinKorpus.</text>')
    parts.append("</svg>")
    return "\n".join(parts)


def _esc(t: str) -> str:
    return str(t).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


# ------------------------------------------------------------------ second reviewer
def export_screening_csv(db: Database, pid: int, stage: str | None = None) -> str:
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["paper_id", "bibkey", "year", "title", "authors", "abstract", "my_decision", "my_reason", "decision", "reason"])
    for r in rows(db, pid, stage):
        mine = "exclude" if r["stage"] == "excluded" else ("include" if r["stage"] != "identified" else "")
        w.writerow([r["paper_id"], r["bibkey"], r["year"] or "", r["title"], r["authors"], (r["abstract"] or "")[:3000], mine, r["reason"], "", ""])
    return buf.getvalue()


def import_second_csv(db: Database, pid: int, text: str) -> dict:
    """Read a colleague's decisions (columns paper_id or bibkey, decision, reason). Returns agreement stats."""
    rd = csv.DictReader(io.StringIO(text))
    n = 0
    for row in rd:
        dec = (row.get("decision") or "").strip().lower()
        if dec not in ("include", "exclude", "i", "e", "yes", "no", "1", "0"):
            continue
        dec = "include" if dec in ("include", "i", "yes", "1") else "exclude"
        pid_ = row.get("paper_id")
        key = row.get("bibkey")
        if pid_ and pid_.isdigit():
            paper_id = int(pid_)
        elif key:
            p = db.paper_by_bibkey(key.strip())
            paper_id = p.id if p else None
        else:
            paper_id = None
        if paper_id is None:
            continue
        db.conn.execute("UPDATE review_papers SET second = ?, second_reason = ? WHERE project_id = ? AND paper_id = ?",
                        (dec, (row.get("reason") or "")[:300], pid, paper_id))
        n += 1
    db.conn.commit()
    return agreement(db, pid) | {"imported": n}


def agreement(db: Database, pid: int) -> dict:
    rs = [r for r in rows(db, pid) if r["second"] and r["stage"] != "identified"]
    pairs = [("exclude" if r["stage"] == "excluded" else "include", r["second"]) for r in rs]
    n = len(pairs)
    if n == 0:
        return {"n": 0, "agree": 0, "kappa": None, "conflicts": []}
    agree = sum(1 for a, b in pairs if a == b)
    pa = agree / n
    p_inc_a = sum(1 for a, _ in pairs if a == "include") / n
    p_inc_b = sum(1 for _, b in pairs if b == "include") / n
    pe = p_inc_a * p_inc_b + (1 - p_inc_a) * (1 - p_inc_b)
    kappa = (pa - pe) / (1 - pe) if pe < 1 else 1.0
    conflicts = [r for r in rs if ("exclude" if r["stage"] == "excluded" else "include") != r["second"]]
    return {"n": n, "agree": agree, "kappa": round(kappa, 3), "conflicts": conflicts}


# ------------------------------------------------------------------ export
def extraction_rows(db: Database, pid: int) -> tuple[list[str], list[list[str]]]:
    proj = _proj(db.conn.execute("SELECT * FROM review_projects WHERE id = ?", (pid,)).fetchone())
    vals = values(db, pid, "field")
    head = ["bibkey", "title", "year", "authors"] + proj["fields"]
    out = []
    for r in rows(db, pid, "included"):
        out.append([r["bibkey"], r["title"], str(r["year"] or ""), r["authors"]] + [vals.get((r["paper_id"], f), "") for f in proj["fields"]])
    return head, out


def methods_text(db: Database, pid: int, proj: dict) -> str:
    f = flow(db, pid)
    lines = ["## Search and selection", ""]
    if f.searches:
        lines.append("| Database | Query | Date | Hits | Imported | Duplicates |")
        lines.append("|---|---|---|---|---|---|")
        for s in f.searches:
            lines.append(f"| {s['database']} | `{s['query']}` | {s['date']} | {s['hits']} | {s['imported']} | {s['duplicates']} |")
        lines.append("")
    if proj.get("inclusion"):
        lines.append("Inclusion criteria: " + "; ".join(proj["inclusion"]) + ".")
    lines.append("")
    for k, v in flow_table(f):
        lines.append(f"- {k.strip()}: {v}")
    return "\n".join(lines) + "\n"
