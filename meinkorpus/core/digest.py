"""Reports built from the library without any AI: weekly digest and concept glossary."""
from __future__ import annotations

import datetime as _dt
import re

from meinkorpus.core import metafix
from meinkorpus.core.db import FACETS, Database

_DATED = re.compile(r"^#{1,4}\s*(\d{4}-\d{2}-\d{2})(?:\s+(\d{2}:\d{2}))?\s*$", re.M)
_TABLE_HINT = re.compile(r"\n?<!-- mk:tables [^>]*-->\s*$")


def _label(p) -> str:
    return f"{metafix.short_authors(p.authors) or p.title[:30]} ({p.year or 'n.d.'})"


def dated_entries(notes: str, since: str) -> list[tuple[str, str]]:
    """(date time, text) of dated note entries on or after `since` (YYYY-MM-DD)."""
    notes = _TABLE_HINT.sub("", notes or "")
    ms = list(_DATED.finditer(notes))
    out = []
    for i, m in enumerate(ms):
        if m.group(1) < since:
            continue
        body = notes[m.end(): ms[i + 1].start() if i + 1 < len(ms) else len(notes)].strip()
        if body:
            out.append((f"{m.group(1)} {m.group(2) or ''}".strip(), body))
    return out


def weekly(db: Database, days: int = 7) -> str:
    now = _dt.datetime.now()
    since_dt = now - _dt.timedelta(days=days)
    since, since_d = since_dt.isoformat(timespec="seconds"), since_dt.date().isoformat()
    since_sql = since_dt.strftime("%Y-%m-%d %H:%M:%S")
    papers = {p.id: p for p in db.list_papers()}
    out = [f"# Reading digest {since_d} – {now.date().isoformat()}", ""]

    # reading sessions
    sess: dict[int, list[float]] = {}
    for r in db.conn.execute("SELECT paper_id, started, ended, from_page, to_page FROM sessions WHERE started >= ? OR started >= ?", (since, since_sql)):
        try:
            a = _dt.datetime.fromisoformat(str(r["started"]).replace(" ", "T"))
            b = _dt.datetime.fromisoformat(str(r["ended"]).replace(" ", "T")) if r["ended"] else a
            mins = max(0.0, min(240.0, (b - a).total_seconds() / 60))
        except Exception:  # noqa: BLE001
            mins = 0.0
        d = sess.setdefault(r["paper_id"], [0.0, 0])
        d[0] += mins
        d[1] = max(d[1], (r["to_page"] or 0) + 1)
    out.append("## Read this period")
    if sess:
        total = sum(v[0] for v in sess.values())
        out.append(f"_{len(sess)} paper(s), about {int(total)} minutes in the reader_")
        out.append("")
        for pid, (mins, page) in sorted(sess.items(), key=lambda x: -x[1][0]):
            p = papers.get(pid)
            if p:
                out.append(f"- **{_label(p)}** {p.title} — {int(mins)} min, up to p. {page} of {p.page_count or '?'} · status: {p.status.replace('_', ' ')}")
    else:
        out.append("- no reading sessions recorded")
    out.append("")

    added = [p for p in papers.values() if (p.added_at or "") >= since or (p.added_at or "") >= since_sql]
    if added:
        out.append(f"## Added to the library ({len(added)})")
        out += [f"- {_label(p)} {p.title}" for p in added[:40]]
        out.append("")

    # highlights
    rows = db.conn.execute("SELECT * FROM highlights WHERE created_at >= ? ORDER BY paper_id, page, id", (since_sql,)).fetchall()
    if rows:
        out.append(f"## New highlights and comments ({len(rows)})")
        cur, shown = None, 0
        per_paper: dict[int, int] = {}
        for r in rows:
            per_paper[r["paper_id"]] = per_paper.get(r["paper_id"], 0) + 1
        for r in rows:
            d = dict(r)
            p = papers.get(d["paper_id"])
            if not p:
                continue
            if cur != p.id:
                cur, shown = p.id, 0
                out += ["", f"### {_label(p)} — {p.title[:90]}"]
            shown += 1
            if shown > 12:
                if shown == 13:
                    out.append(f"- … and {per_paper[p.id] - 12} more (see the Highlights tab)")
                continue
            facet = FACETS[d["facet"]][0].split(" /")[0] if d.get("facet") in FACETS else ("note" if d["kind"] != "highlight" else "")
            text = " ".join((d["text"] or "").split())[:300]
            line = f"- p. {d['page'] + 1}" + (f" [{facet}]" if facet else "") + (f": {text}" if text else "")
            if (d["comment"] or "").strip():
                line += f" — **my comment:** {d['comment'].strip()}"
            out.append(line)
        out.append("")

    # dated note entries
    entries = []
    for p in papers.values():
        for when, body in dated_entries(p.notes, since_d):
            entries.append((when, p, body))
    if entries:
        out.append(f"## My dated notes ({len(entries)})")
        for when, p, body in sorted(entries, key=lambda x: x[0]):
            out += ["", f"### {when} — {_label(p)}", body]
        out.append("")

    try:
        memos = db.conn.execute("SELECT m.text, m.created_at, l.name FROM memos m JOIN lists l ON l.id = m.list_id WHERE m.created_at >= ? ORDER BY m.created_at", (since_sql,)).fetchall()
    except Exception:  # noqa: BLE001
        memos = []
    if memos:
        out.append("## Collection memos")
        out += [f"- {m['created_at'][:10]} ({m['name']}): {m['text'].strip()}" for m in memos]
        out.append("")

    tasks = db.open_tasks()
    if tasks:
        out.append(f"## Open tasks ({len(tasks)})")
        for t in tasks[:40]:
            p = papers.get(t["paper_id"])
            out.append(f"- [ ] {t['text']}" + (f" (due {t['due']})" if t.get("due") else "") + (f" — {_label(p)}" if p else ""))
        out.append("")

    # questions the reader marked (critique facet) this period
    qs = [dict(r) for r in rows if dict(r).get("facet") == "critique"]
    if qs:
        out.append("## Questions and critique to discuss")
        for d in qs[:20]:
            p = papers.get(d["paper_id"])
            out.append(f"- {(d['comment'] or d['text']).strip()[:240]}" + (f" — {_label(p)}, p. {d['page'] + 1}" if p else ""))
        out.append("")
    return "\n".join(out).rstrip() + "\n"


# ------------------------------------------------------------------ glossary
_DEF = re.compile(
    r"^\W*(?:the |a |an )?((?:[\w\-]+\s+){0,4}?[\w\-]+)\s+(?:is|are|was|were|refers? to|describes?|denotes?|means?|can be defined as|"
    r"is defined as|are defined as|was defined as|is understood as|bezeichnet|beschreibt|ist|sind)\b", re.I)


def term_of(text: str, comment: str) -> str:
    c = (comment or "").strip().lstrip("✨").strip()
    if c and len(c.split()) <= 4 and len(c) <= 40:
        return c.lower()
    m = _DEF.match(" ".join((text or "").split()))
    if m and len(m.group(1)) <= 45:
        t = m.group(1).strip().lower()
        first = t.split()[0]
        if t not in {"it", "this", "that", "there", "these", "they", "we", "which", "what", "here", "es", "dies", "das"} and first not in {
                "another", "one", "in", "for", "however", "to", "as", "while", "this", "that", "these", "those", "it", "its", "our", "their", "such",
                "when", "if", "since", "because", "there", "here", "we", "they", "he", "she", "each", "both", "all", "some", "many", "most", "but",
                "and", "or", "on", "at", "by", "with", "from", "although", "thus", "therefore", "also", "what", "which", "who", "how", "why"}:
            return re.sub(r"s$", "", t) if len(t) > 4 and not t.endswith("ss") else t
    return ""


def glossary(db: Database, paper_ids: list[int] | None = None) -> tuple[str, int, int]:
    """(markdown, number of terms, number of concept highlights without a recognisable term)."""
    papers = {p.id: p for p in db.list_papers()}
    groups: dict[str, list[tuple]] = {}
    loose = []
    for r in db.conn.execute("SELECT * FROM highlights WHERE facet = 'concept' ORDER BY paper_id, page"):
        d = dict(r)
        if paper_ids is not None and d["paper_id"] not in paper_ids:
            continue
        p = papers.get(d["paper_id"])
        if not p:
            continue
        text = " ".join((d["text"] or "").split())
        t = term_of(text, d["comment"])
        (groups.setdefault(t, []) if t else loose).append((p, d["page"] + 1, text, (d["comment"] or "").strip()))
    out = ["# Concept glossary", "", "_Built from the passages you highlighted as “Concept”. The term is taken from the highlight's comment "
           "(if it is 1–4 words) or from the start of the sentence (“X is …”, “X refers to …”)._", ""]
    for term in sorted(groups, key=lambda t: (-len({x[0].id for x in groups[t]}), t)):
        items = groups[term]
        out.append(f"## {term}  ·  {len({x[0].id for x in items})} paper(s)")
        for p, page, text, comment in items:
            out.append(f"- **{_label(p)}**, p. {page}: “{text}” [@{p.bibkey}, p. {page}]" + (f" — _{comment}_" if comment and comment.lower() != term else ""))
        out.append("")
    if loose:
        out.append(f"## Without a term yet ({len(loose)})")
        out.append("_Write the term (1–4 words) into the comment of these highlights and they will be sorted in._")
        for p, page, text, _c in loose:
            out.append(f"- {_label(p)}, p. {page}: “{text[:220]}”")
        out.append("")
    if not groups and not loose:
        out.append("No “Concept” highlights yet. In read mode press 3 (Concept) and mark a definition; add the term as the highlight's comment.")
    return "\n".join(out).rstrip() + "\n", len(groups), len(loose)
