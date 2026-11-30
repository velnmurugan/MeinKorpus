"""SQLite access layer. Plain sqlite3, one connection per app.

All functions take/return simple dicts so the UI never touches SQL.
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Optional

from meinkorpus.core import paths

SCHEMA_VERSION = "6"
STATUSES = ("to_read", "reading", "read")
STATUS_LABELS = {"to_read": "To read", "reading": "Reading", "read": "Read"}
PRIORITY_LABELS = {0: "–", 1: "Low", 2: "Medium", 3: "High"}
RELATIONS = {"cites": "cites", "related": "related to", "extends": "builds on", "contradicts": "contradicts", "same_topic": "same topic as"}
# Semantic highlight facets (Scim / argumentative zoning inspired). key -> (label, colour, review fields it feeds)
FACETS = {
    "finding":  ("Finding / claim",      "#ffe066", ["Key findings"]),
    "method":   ("Method / data",        "#b2f2bb", ["Method & design", "Sample / data"]),
    "concept":  ("Concept / definition", "#a5d8ff", ["Theory / framework"]),
    "critique": ("Critique / question",  "#ffb3b3", ["Limitations"]),
    "relevant": ("Relevant to me / quote", "#d0bfff", ["Relevance to my work", "Quotes to use"]),
}
FACET_KEYS = list(FACETS)
DEFAULT_REVIEW_FIELDS = ["Research question", "Theory / framework", "Method & design", "Sample / data",
                         "Key findings", "Limitations", "Relevance to my work", "Quotes to use"]


@dataclass
class Paper:
    id: int
    title: str
    authors: str
    year: Optional[int]
    venue: str
    doi: str
    abstract: str
    file_path: str
    file_sha256: str
    page_count: int
    status: str
    priority: int
    rating: int
    summary: str
    notes: str
    last_page: int
    added_at: str
    read_at: Optional[str]
    updated_at: str
    bibkey: str = ""
    url: str = ""
    entry_type: str = "article"
    keywords: str = ""
    volume: str = ""
    pages: str = ""
    publisher: str = ""
    tags: list[str] = field(default_factory=list)

    @property
    def abs_path(self) -> Path:
        return paths.library_dir() / self.file_path

    @property
    def has_pdf(self) -> bool:
        return bool(self.file_path) and self.abs_path.exists()

    @property
    def first_author(self) -> str:
        return self.authors.split(";")[0].strip() if self.authors else ""

    @property
    def first_author_last(self) -> str:
        """Family name of the first author ('Wood', 'van de Pol')."""
        from meinkorpus.core import metafix
        return metafix.last_name(self.first_author)


def _row_to_paper(row: sqlite3.Row, tags: list[str] | None = None) -> Paper:
    d = dict(row)
    d.pop("rank", None)
    return Paper(**d, tags=tags or [])


class Database:
    def __init__(self, path: Path | None = None):
        self.path = path or paths.db_path()
        self.conn = sqlite3.connect(str(self.path))
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys = ON")
        # WAL is fastest, but its side files confuse folder-sync tools (OneDrive, Dropbox, USB): use the plain
        # rollback journal when the library lives in a user-chosen folder.
        self.conn.execute("PRAGMA journal_mode = " + ("DELETE" if paths.is_custom_location() else "WAL"))
        self._init_schema()

    def _init_schema(self) -> None:
        sql = (Path(__file__).parent / "schema.sql").read_text(encoding="utf-8")
        self.conn.executescript(sql)
        self._migrate()
        self.conn.commit()

    def _migrate(self) -> None:
        """Add columns introduced after v0.1 to existing databases."""
        def cols(table):
            return {r["name"] for r in self.conn.execute(f"PRAGMA table_info({table})")}
        hl = cols("highlights")
        if "kind" not in hl:
            self.conn.execute("ALTER TABLE highlights ADD COLUMN kind TEXT NOT NULL DEFAULT 'highlight'")
        if "rects" not in hl:
            self.conn.execute("ALTER TABLE highlights ADD COLUMN rects TEXT NOT NULL DEFAULT '[]'")
        if "facet" not in hl:
            self.conn.execute("ALTER TABLE highlights ADD COLUMN facet TEXT NOT NULL DEFAULT ''")
        if "context" not in cols("paper_links"):
            self.conn.execute("ALTER TABLE paper_links ADD COLUMN context TEXT NOT NULL DEFAULT ''")
        lc = cols("lists")
        if "parent_id" not in lc:
            self.conn.execute("ALTER TABLE lists ADD COLUMN parent_id INTEGER REFERENCES lists(id) ON DELETE CASCADE")
        if "notes" not in lc:
            self.conn.execute("ALTER TABLE lists ADD COLUMN notes TEXT NOT NULL DEFAULT ''")
        pc = cols("papers")
        for name, ddl in (("bibkey", "TEXT NOT NULL DEFAULT ''"), ("url", "TEXT NOT NULL DEFAULT ''"),
                          ("entry_type", "TEXT NOT NULL DEFAULT 'article'"), ("keywords", "TEXT NOT NULL DEFAULT ''"),
                          ("volume", "TEXT NOT NULL DEFAULT ''"), ("pages", "TEXT NOT NULL DEFAULT ''"),
                          ("publisher", "TEXT NOT NULL DEFAULT ''")):
            if name not in pc:
                self.conn.execute(f"ALTER TABLE papers ADD COLUMN {name} {ddl}")
        if "file_path" in pc:
            # file_path may be empty for metadata-only records (imported references without PDF)
            pass
        if not self.get_setting("review_fields"):
            import json
            self.set_setting("review_fields", json.dumps(DEFAULT_REVIEW_FIELDS))
        self._check_fts()
        self.ensure_bibkeys()

    def _check_fts(self) -> None:
        """External-content FTS tables must mirror their source rows, otherwise update triggers fail
        with 'database disk image is malformed'. Rebuild once per schema upgrade and whenever the
        integrity check complains."""
        rebuild_all = self.get_setting("schema_version") != SCHEMA_VERSION
        for fts in ("papers_fts", "paper_text_fts"):
            ok = not rebuild_all
            if ok:
                try:
                    self.conn.execute(f"INSERT INTO {fts}({fts}, rank) VALUES('integrity-check', 1)")
                except sqlite3.DatabaseError:
                    ok = False
            if not ok:
                self.conn.execute(f"INSERT INTO {fts}({fts}) VALUES('rebuild')")
        self.set_setting("schema_version", SCHEMA_VERSION)
        self.conn.commit()

    # ---------------------------------------------------------------- bibkeys
    def ensure_bibkeys(self) -> None:
        """Every paper gets a unique citation key (author+year+word) used for @-citations."""
        import re
        taken = {r["bibkey"] for r in self.conn.execute("SELECT bibkey FROM papers WHERE bibkey != ''")}
        for r in self.conn.execute("SELECT id, title, authors, year FROM papers WHERE bibkey = ''").fetchall():
            first = r["authors"].split(";")[0].strip() if r["authors"] else ""
            last = (first.split(",")[0] if "," in first else (first.split()[-1] if first else "unknown")).strip()
            last = re.sub(r"[^a-z]", "", last.lower()) or "unknown"
            words = [w.lower() for w in re.findall(r"[A-Za-z]{4,}", r["title"]) if w.lower() not in
                     {"with", "from", "that", "this", "using", "towards", "toward", "into", "their", "what", "when", "how"}]
            base = f"{last}{r['year'] or ''}{words[0] if words else 'paper'}"
            key, i = base, 1
            while key in taken:
                key = f"{base}{'abcdefghij'[i]}" if i < 10 else f"{base}{i}"
                i += 1
            taken.add(key)
            self.conn.execute("UPDATE papers SET bibkey = ? WHERE id = ?", (key, r["id"]))
        self.conn.commit()

    def paper_by_bibkey(self, key: str) -> Optional[Paper]:
        row = self.conn.execute("SELECT id FROM papers WHERE bibkey = ?", (key,)).fetchone()
        return self.get_paper(row["id"]) if row else None

    def set_bibkey(self, paper_id: int, key: str) -> bool:
        key = key.strip()
        if not key or self.conn.execute("SELECT 1 FROM papers WHERE bibkey = ? AND id != ?", (key, paper_id)).fetchone():
            return False
        self.conn.execute("UPDATE papers SET bibkey = ? WHERE id = ?", (key, paper_id))
        self.conn.commit()
        return True

    def backlinks(self, paper_id: int) -> list[dict]:
        """Collections whose notes/claims cite this paper (via @bibkey), plus papers whose notes mention it."""
        p = self.get_paper(paper_id)
        if not p or not p.bibkey:
            return []
        needle = f"@{p.bibkey}"

        def snippets(text: str, n: int = 3) -> list[str]:
            import re as _re
            out = []
            for m in _re.finditer(_re.escape(needle), text or ""):
                a = max(0, m.start() - 110)
                b = min(len(text), m.end() + 110)
                snip = " ".join(text[a:b].split())
                out.append(("…" if a > 0 else "") + snip + ("…" if b < len(text) else ""))
                if len(out) >= n:
                    break
            return out

        out = [{"kind": "collection", "id": r["id"], "name": r["name"], "snippets": snippets(r["notes"]), "n": r["notes"].count(needle)}
               for r in self.conn.execute("SELECT id, name, notes FROM lists WHERE instr(notes, ?) > 0", (needle,))]
        out += [{"kind": "memo", "id": r["list_id"], "name": f"memo {r['created_at'][:10]} in {r['lname']}", "snippets": snippets(r["text"]), "n": 1}
                for r in self.conn.execute("SELECT m.list_id, m.text, m.created_at, l.name lname FROM memos m JOIN lists l ON l.id = m.list_id WHERE instr(m.text, ?) > 0", (needle,))]
        out += [{"kind": "claim", "id": r["list_id"], "name": r["text"][:80], "snippets": [], "n": 1}
                for r in self.conn.execute("SELECT c.list_id, c.text FROM claims c JOIN claim_papers cp ON cp.claim_id = c.id WHERE cp.paper_id = ?", (paper_id,))]
        out += [{"kind": "paper", "id": r["id"], "name": r["title"], "snippets": snippets(r["notes"]) + snippets(r["summary"]),
                 "n": r["notes"].count(needle) + r["summary"].count(needle)}
                for r in self.conn.execute("SELECT id, title, notes, summary FROM papers WHERE id != ? AND (instr(notes, ?) > 0 OR instr(summary, ?) > 0)", (paper_id, needle, needle))]
        return out

    # ---------------------------------------------------------- collection notes
    def list_notes(self, list_id: int) -> str:
        row = self.conn.execute("SELECT notes FROM lists WHERE id = ?", (list_id,)).fetchone()
        return row["notes"] if row else ""

    def set_list_notes(self, list_id: int, notes: str) -> None:
        self.conn.execute("UPDATE lists SET notes = ? WHERE id = ?", (notes, list_id))
        self.conn.commit()

    def list_info(self, list_id: int) -> Optional[dict]:
        row = self.conn.execute("SELECT * FROM lists WHERE id = ?", (list_id,)).fetchone()
        return dict(row) if row else None

    # ------------------------------------------------------------------ claims
    def claims_of(self, list_id: int) -> list[dict]:
        out = []
        for r in self.conn.execute("SELECT * FROM claims WHERE list_id = ? ORDER BY position, id", (list_id,)):
            d = dict(r)
            d["papers"] = [dict(x) for x in self.conn.execute(
                "SELECT cp.paper_id, cp.stance, cp.note, p.title, p.bibkey, p.authors, p.year FROM claim_papers cp "
                "JOIN papers p ON p.id = cp.paper_id WHERE cp.claim_id = ? ORDER BY cp.stance, p.year", (r["id"],))]
            out.append(d)
        return out

    def add_claim(self, list_id: int, text: str, note: str = "") -> int:
        pos = self.conn.execute("SELECT COALESCE(MAX(position), 0) + 1 FROM claims WHERE list_id = ?", (list_id,)).fetchone()[0]
        cur = self.conn.execute("INSERT INTO claims (list_id, text, note, position) VALUES (?, ?, ?, ?)", (list_id, text.strip(), note, pos))
        self.conn.commit()
        return cur.lastrowid

    def update_claim(self, claim_id: int, **fields) -> None:
        sets = ", ".join(f"{k} = ?" for k in fields)
        self.conn.execute(f"UPDATE claims SET {sets} WHERE id = ?", [*fields.values(), claim_id])
        self.conn.commit()

    def delete_claim(self, claim_id: int) -> None:
        self.conn.execute("DELETE FROM claims WHERE id = ?", (claim_id,))
        self.conn.commit()

    def set_claim_paper(self, claim_id: int, paper_id: int, stance: str, note: str = "") -> None:
        self.conn.execute(
            "INSERT INTO claim_papers (claim_id, paper_id, stance, note) VALUES (?, ?, ?, ?) "
            "ON CONFLICT(claim_id, paper_id) DO UPDATE SET stance = excluded.stance, note = excluded.note",
            (claim_id, paper_id, stance, note))
        self.conn.commit()

    def remove_claim_paper(self, claim_id: int, paper_id: int) -> None:
        self.conn.execute("DELETE FROM claim_papers WHERE claim_id = ? AND paper_id = ?", (claim_id, paper_id))
        self.conn.commit()

    def highlights_for_papers(self, ids: list[int]) -> list[dict]:
        if not ids:
            return []
        import json
        marks = ",".join("?" for _ in ids)
        out = []
        for r in self.conn.execute(
            f"SELECT h.*, p.title, p.bibkey, p.authors, p.year FROM highlights h JOIN papers p ON p.id = h.paper_id "
            f"WHERE h.paper_id IN ({marks}) ORDER BY p.year, p.title, h.page, h.id", ids):
            d = dict(r)
            try:
                d["rects"] = json.loads(d.get("rects") or "[]")
            except ValueError:
                d["rects"] = []
            out.append(d)
        return out

    def close(self) -> None:
        self.conn.close()

    # ----------------------------------------------------------------- papers
    def add_paper(self, **fields) -> int:
        cols = ", ".join(fields)
        marks = ", ".join("?" for _ in fields)
        cur = self.conn.execute(f"INSERT INTO papers ({cols}) VALUES ({marks})", list(fields.values()))
        self.conn.commit()
        self.ensure_bibkeys()
        return cur.lastrowid

    def paper_by_doi(self, doi: str) -> Optional[Paper]:
        doi = doi.strip().lower()
        if not doi:
            return None
        row = self.conn.execute("SELECT id FROM papers WHERE lower(doi) = ?", (doi,)).fetchone()
        return self.get_paper(row["id"]) if row else None

    def paper_by_title(self, title: str) -> Optional[Paper]:
        key = _title_key(title)
        if len(key) < 12:
            return None
        for r in self.conn.execute("SELECT id, title FROM papers"):
            if _title_key(r["title"]) == key:
                return self.get_paper(r["id"])
        return None

    def paper_by_sha(self, sha: str) -> Optional[Paper]:
        row = self.conn.execute("SELECT * FROM papers WHERE file_sha256 = ?", (sha,)).fetchone()
        return self.get_paper(row["id"]) if row else None

    def get_paper(self, paper_id: int) -> Optional[Paper]:
        row = self.conn.execute("SELECT * FROM papers WHERE id = ?", (paper_id,)).fetchone()
        if not row:
            return None
        return _row_to_paper(row, self.tags_of(paper_id))

    def update_paper(self, paper_id: int, **fields) -> None:
        if not fields:
            return
        fields["updated_at"] = "datetime('now')"
        sets = ", ".join(f"{k} = ?" if k != "updated_at" else f"{k} = datetime('now')" for k in fields)
        vals = [v for k, v in fields.items() if k != "updated_at"]
        self.conn.execute(f"UPDATE papers SET {sets} WHERE id = ?", [*vals, paper_id])
        if fields.get("status") == "read":
            self.conn.execute("UPDATE papers SET read_at = COALESCE(read_at, datetime('now')) WHERE id = ?", (paper_id,))
        self.conn.commit()

    def delete_paper(self, paper_id: int) -> Optional[Path]:
        p = self.get_paper(paper_id)
        if not p:
            return None
        self.conn.execute("DELETE FROM papers WHERE id = ?", (paper_id,))
        self.conn.commit()
        return p.abs_path

    def list_papers(
        self,
        *,
        status: str | None = None,
        tag: str | None = None,
        list_id: int | None = None,
        query: str | None = None,
        fulltext: bool = False,
        year_from: int | None = None,
        year_to: int | None = None,
        has_pdf: bool | None = None,
        ids: list[int] | None = None,
        order: str = "added_at DESC",
    ) -> list[Paper]:
        where, params = [], []
        joins = []
        if status:
            where.append("p.status = ?")
            params.append(status)
        if ids is not None:
            if not ids:
                return []
            where.append(f"p.id IN ({','.join('?' for _ in ids)})")
            params += ids
        if has_pdf is True:
            where.append("p.file_path != ''")
        elif has_pdf is False:
            where.append("p.file_path = ''")
        if year_from:
            where.append("p.year >= ?")
            params.append(year_from)
        if year_to:
            where.append("p.year <= ?")
            params.append(year_to)
        if tag:
            joins.append("JOIN paper_tags pt ON pt.paper_id = p.id JOIN tags t ON t.id = pt.tag_id")
            where.append("t.name = ? COLLATE NOCASE")
            params.append(tag)
        if list_id is not None:
            ids = self.list_descendants(list_id)
            joins.append("JOIN list_papers lp ON lp.paper_id = p.id")
            where.append(f"lp.list_id IN ({','.join('?' for _ in ids)})")
            params += ids
            order = "lp.position, p.added_at DESC"
        if query:
            if fulltext:
                hits = self.fulltext_search(query)
                meta = [r["rowid"] for r in self.conn.execute("SELECT rowid FROM papers_fts WHERE papers_fts MATCH ?", (_fts_query(query),))]
                ids = sorted(set(hits) | set(meta))
                if not ids:
                    return []
                where.append(f"p.id IN ({','.join('?' for _ in ids)})")
                params += ids
            else:
                joins.append("JOIN papers_fts f ON f.rowid = p.id")
                where.append("papers_fts MATCH ?")
                params.append(_fts_query(query))
                order = "bm25(papers_fts)"
        sql = "SELECT DISTINCT p.* FROM papers p " + " ".join(joins)
        if where:
            sql += " WHERE " + " AND ".join(where)
        sql += f" ORDER BY {order}"
        rows = self.conn.execute(sql, params).fetchall()
        tag_map = self._tags_for_ids([r["id"] for r in rows])
        return [_row_to_paper(r, tag_map.get(r["id"], [])) for r in rows]

    def counts(self) -> dict:
        out = {"all": 0}
        for r in self.conn.execute("SELECT status, COUNT(*) c FROM papers GROUP BY status"):
            out[r["status"]] = r["c"]
            out["all"] += r["c"]
        out["no_pdf"] = self.conn.execute("SELECT COUNT(*) FROM papers WHERE file_path = ''").fetchone()[0]
        out["starred"] = self.conn.execute("SELECT COUNT(*) FROM papers WHERE rating >= 4").fetchone()[0]
        return out

    # ------------------------------------------------------------------- tags
    def all_tags(self) -> list[dict]:
        return [
            dict(r)
            for r in self.conn.execute(
                "SELECT t.id, t.name, t.color, COUNT(pt.paper_id) AS n "
                "FROM tags t LEFT JOIN paper_tags pt ON pt.tag_id = t.id "
                "GROUP BY t.id ORDER BY t.name COLLATE NOCASE"
            )
        ]

    def tags_of(self, paper_id: int) -> list[str]:
        return [
            r["name"]
            for r in self.conn.execute(
                "SELECT t.name FROM tags t JOIN paper_tags pt ON pt.tag_id = t.id "
                "WHERE pt.paper_id = ? ORDER BY t.name COLLATE NOCASE",
                (paper_id,),
            )
        ]

    def _tags_for_ids(self, ids: list[int]) -> dict[int, list[str]]:
        if not ids:
            return {}
        marks = ",".join("?" for _ in ids)
        out: dict[int, list[str]] = {}
        for r in self.conn.execute(
            f"SELECT pt.paper_id, t.name FROM paper_tags pt JOIN tags t ON t.id = pt.tag_id "
            f"WHERE pt.paper_id IN ({marks}) ORDER BY t.name COLLATE NOCASE",
            ids,
        ):
            out.setdefault(r["paper_id"], []).append(r["name"])
        return out

    def ensure_tag(self, name: str, color: str | None = None) -> int:
        name = name.strip()
        row = self.conn.execute("SELECT id FROM tags WHERE name = ? COLLATE NOCASE", (name,)).fetchone()
        if row:
            return row["id"]
        cur = self.conn.execute("INSERT INTO tags (name, color) VALUES (?, ?)", (name, color or _color_for(name)))
        self.conn.commit()
        return cur.lastrowid

    def set_tags(self, paper_id: int, names: Iterable[str]) -> None:
        self.conn.execute("DELETE FROM paper_tags WHERE paper_id = ?", (paper_id,))
        for n in {n.strip() for n in names if n.strip()}:
            tid = self.ensure_tag(n)
            self.conn.execute("INSERT OR IGNORE INTO paper_tags (paper_id, tag_id) VALUES (?, ?)", (paper_id, tid))
        self.conn.execute("DELETE FROM tags WHERE id NOT IN (SELECT tag_id FROM paper_tags)")
        self.conn.commit()

    def set_tag_color(self, tag_id: int, color: str) -> None:
        self.conn.execute("UPDATE tags SET color = ? WHERE id = ?", (color, tag_id))
        self.conn.commit()

    def toggle_tag(self, paper_id: int, name: str) -> bool:
        """Add the tag if the paper lacks it, else remove it. Returns True if it is now set."""
        tid = self.ensure_tag(name)
        has = self.conn.execute("SELECT 1 FROM paper_tags WHERE paper_id = ? AND tag_id = ?", (paper_id, tid)).fetchone()
        if has:
            self.conn.execute("DELETE FROM paper_tags WHERE paper_id = ? AND tag_id = ?", (paper_id, tid))
        else:
            self.conn.execute("INSERT OR IGNORE INTO paper_tags (paper_id, tag_id) VALUES (?, ?)", (paper_id, tid))
        self.conn.commit()
        return not has

    def quick_tags(self) -> list[str]:
        """Tags bound to number keys 1–9 (setting 'quick_tags', JSON list); default: the 9 most used."""
        import json as _json
        raw = self.get_setting("quick_tags")
        if raw:
            try:
                names = [n for n in _json.loads(raw) if n]
                return names[:9]
            except Exception:  # noqa: BLE001
                pass
        tags = sorted(self.all_tags(), key=lambda t: (-t["n"], t["name"].lower()))
        return [t["name"] for t in tags[:9]]

    def set_quick_tags(self, names: list[str]) -> None:
        import json as _json
        self.set_setting("quick_tags", _json.dumps(names[:9]))

    def rename_tag(self, tag_id: int, new_name: str) -> None:
        self.conn.execute("UPDATE tags SET name = ? WHERE id = ?", (new_name.strip(), tag_id))
        self.conn.commit()

    def delete_tag(self, tag_id: int) -> None:
        self.conn.execute("DELETE FROM tags WHERE id = ?", (tag_id,))
        self.conn.commit()

    # ------------------------------------------------------------------ lists
    def all_lists(self) -> list[dict]:
        return [
            dict(r)
            for r in self.conn.execute(
                "SELECT l.id, l.name, l.description, COUNT(lp.paper_id) AS n "
                "FROM lists l LEFT JOIN list_papers lp ON lp.list_id = l.id "
                "GROUP BY l.id ORDER BY l.name COLLATE NOCASE"
            )
        ]

    def create_list(self, name: str, description: str = "", parent_id: int | None = None) -> int:
        cur = self.conn.execute("INSERT INTO lists (name, description, parent_id) VALUES (?, ?, ?)", (name.strip(), description, parent_id))
        self.conn.commit()
        return cur.lastrowid

    def rename_list(self, list_id: int, name: str) -> None:
        self.conn.execute("UPDATE lists SET name = ? WHERE id = ?", (name.strip(), list_id))
        self.conn.commit()

    def delete_list(self, list_id: int) -> None:
        self.conn.execute("DELETE FROM lists WHERE id = ?", (list_id,))
        self.conn.commit()

    def add_to_list(self, list_id: int, paper_id: int) -> None:
        pos = self.conn.execute("SELECT COALESCE(MAX(position), 0) + 1 FROM list_papers WHERE list_id = ?", (list_id,)).fetchone()[0]
        self.conn.execute("INSERT OR IGNORE INTO list_papers (list_id, paper_id, position) VALUES (?, ?, ?)", (list_id, paper_id, pos))
        self.conn.commit()

    def remove_from_list(self, list_id: int, paper_id: int) -> None:
        self.conn.execute("DELETE FROM list_papers WHERE list_id = ? AND paper_id = ?", (list_id, paper_id))
        self.conn.commit()

    def lists_of(self, paper_id: int) -> list[int]:
        return [r["list_id"] for r in self.conn.execute("SELECT list_id FROM list_papers WHERE paper_id = ?", (paper_id,))]

    def set_list_parent(self, list_id: int, parent_id: int | None) -> None:
        if parent_id == list_id:
            return
        # prevent cycles
        cur = parent_id
        while cur is not None:
            row = self.conn.execute("SELECT parent_id FROM lists WHERE id = ?", (cur,)).fetchone()
            if not row:
                break
            if row["parent_id"] == list_id:
                return
            cur = row["parent_id"]
        self.conn.execute("UPDATE lists SET parent_id = ? WHERE id = ?", (parent_id, list_id))
        self.conn.commit()

    def list_tree(self) -> list[dict]:
        """All lists with parent_id and paper counts; UI builds the tree."""
        return [
            dict(r)
            for r in self.conn.execute(
                "SELECT l.id, l.name, l.description, l.parent_id, COUNT(lp.paper_id) AS n "
                "FROM lists l LEFT JOIN list_papers lp ON lp.list_id = l.id "
                "GROUP BY l.id ORDER BY l.name COLLATE NOCASE"
            )
        ]

    def list_descendants(self, list_id: int) -> list[int]:
        ids, frontier = [list_id], [list_id]
        while frontier:
            marks = ",".join("?" for _ in frontier)
            kids = [r["id"] for r in self.conn.execute(f"SELECT id FROM lists WHERE parent_id IN ({marks})", frontier)]
            kids = [k for k in kids if k not in ids]
            ids += kids
            frontier = kids
        return ids

    # ------------------------------------------------------------------ links
    def add_link(self, from_id: int, to_id: int, relation: str = "related", note: str = "", auto: bool = False,
                 context: str = "") -> None:
        if from_id == to_id:
            return
        self.conn.execute(
            "INSERT OR IGNORE INTO paper_links (from_id, to_id, relation, note, auto, context) VALUES (?, ?, ?, ?, ?, ?)",
            (from_id, to_id, relation, note, int(auto), context),
        )
        self.conn.commit()

    def delete_link(self, link_id: int) -> None:
        self.conn.execute("DELETE FROM paper_links WHERE id = ?", (link_id,))
        self.conn.commit()

    def links_of(self, paper_id: int) -> list[dict]:
        """Outgoing and incoming links with the other paper's title."""
        out = []
        for r in self.conn.execute(
            "SELECT l.*, p.title AS other_title, 'out' AS direction FROM paper_links l JOIN papers p ON p.id = l.to_id WHERE l.from_id = ? "
            "UNION ALL "
            "SELECT l.*, p.title AS other_title, 'in' AS direction FROM paper_links l JOIN papers p ON p.id = l.from_id WHERE l.to_id = ? "
            "ORDER BY direction DESC, relation, other_title",
            (paper_id, paper_id),
        ):
            d = dict(r)
            d["other_id"] = d["to_id"] if d["direction"] == "out" else d["from_id"]
            out.append(d)
        return out

    def all_links(self) -> list[dict]:
        return [dict(r) for r in self.conn.execute("SELECT * FROM paper_links")]

    def cited_by_counts(self) -> dict[int, int]:
        return {r["to_id"]: r["n"] for r in self.conn.execute("SELECT to_id, COUNT(*) n FROM paper_links WHERE relation='cites' GROUP BY to_id")}

    # ----------------------------------------------------------- review fields
    def review_fields(self) -> list[str]:
        import json
        try:
            return json.loads(self.get_setting("review_fields") or "[]")
        except ValueError:
            return list(DEFAULT_REVIEW_FIELDS)

    def set_review_fields(self, fields: list[str]) -> None:
        import json
        self.set_setting("review_fields", json.dumps([f.strip() for f in fields if f.strip()]))

    def fields_of(self, paper_id: int) -> dict[str, str]:
        return {r["field"]: r["value"] for r in self.conn.execute("SELECT field, value FROM paper_fields WHERE paper_id = ?", (paper_id,))}

    def set_field(self, paper_id: int, field_: str, value: str) -> None:
        if value.strip():
            self.conn.execute(
                "INSERT INTO paper_fields (paper_id, field, value) VALUES (?, ?, ?) "
                "ON CONFLICT(paper_id, field) DO UPDATE SET value = excluded.value",
                (paper_id, field_, value),
            )
        else:
            self.conn.execute("DELETE FROM paper_fields WHERE paper_id = ? AND field = ?", (paper_id, field_))
        self.conn.execute("UPDATE papers SET updated_at = datetime('now') WHERE id = ?", (paper_id,))
        self.conn.commit()

    def all_fields(self) -> dict[int, dict[str, str]]:
        out: dict[int, dict[str, str]] = {}
        for r in self.conn.execute("SELECT paper_id, field, value FROM paper_fields"):
            out.setdefault(r["paper_id"], {})[r["field"]] = r["value"]
        return out

    # -------------------------------------------------------------- page text
    def store_text(self, paper_id: int, pages: list[str]) -> None:
        self.conn.execute("DELETE FROM paper_text WHERE paper_id = ?", (paper_id,))
        self.conn.executemany("INSERT INTO paper_text (paper_id, page, text) VALUES (?, ?, ?)",
                              [(paper_id, i, t) for i, t in enumerate(pages)])
        self.conn.commit()

    def text_of(self, paper_id: int) -> list[str]:
        return [r["text"] for r in self.conn.execute("SELECT text FROM paper_text WHERE paper_id = ? ORDER BY page", (paper_id,))]

    def has_text(self, paper_id: int) -> bool:
        return self.conn.execute("SELECT 1 FROM paper_text WHERE paper_id = ? LIMIT 1", (paper_id,)).fetchone() is not None

    def fulltext_search(self, query: str) -> dict[int, list[int]]:
        """paper_id -> pages where the query occurs (inside the PDF text)."""
        out: dict[int, list[int]] = {}
        for r in self.conn.execute(
            "SELECT t.paper_id, t.page FROM paper_text_fts f JOIN paper_text t ON t.rowid = f.rowid "
            "WHERE paper_text_fts MATCH ? ORDER BY t.paper_id, t.page", (_fts_query(query),)
        ):
            out.setdefault(r["paper_id"], []).append(r["page"])
        return out

    def facet_counts(self, paper_id: int) -> dict[str, int]:
        return {r["facet"]: r["n"] for r in self.conn.execute(
            "SELECT facet, COUNT(*) n FROM highlights WHERE paper_id = ? AND facet != '' GROUP BY facet", (paper_id,))}

    def facet_counts_all(self) -> dict[int, dict[str, int]]:
        out: dict[int, dict[str, int]] = {}
        for r in self.conn.execute("SELECT paper_id, facet, COUNT(*) n FROM highlights WHERE facet != '' GROUP BY paper_id, facet"):
            out.setdefault(r["paper_id"], {})[r["facet"]] = r["n"]
        return out

    def highlights_by_facet(self, paper_id: int, facet: str) -> list[dict]:
        return [h for h in self.highlights_of(paper_id) if h["facet"] == facet]

    # ------------------------------------------------------------------- memos
    def memos_of(self, list_id: int) -> list[dict]:
        return [dict(r) for r in self.conn.execute("SELECT * FROM memos WHERE list_id = ? ORDER BY created_at DESC, id DESC", (list_id,))]

    def add_memo(self, list_id: int, text: str) -> int:
        cur = self.conn.execute("INSERT INTO memos (list_id, text) VALUES (?, ?)", (list_id, text.strip()))
        self.conn.commit()
        return cur.lastrowid

    def update_memo(self, memo_id: int, text: str) -> None:
        self.conn.execute("UPDATE memos SET text = ? WHERE id = ?", (text.strip(), memo_id))
        self.conn.commit()

    def delete_memo(self, memo_id: int) -> None:
        self.conn.execute("DELETE FROM memos WHERE id = ?", (memo_id,))
        self.conn.commit()

    # --------------------------------------------------------------- questions
    def questions_of(self, paper_id: int) -> list[dict]:
        return [dict(r) for r in self.conn.execute("SELECT * FROM questions WHERE paper_id = ? ORDER BY due, id", (paper_id,))]

    def add_question(self, paper_id: int, question: str, answer: str = "", source_hl: int | None = None) -> int:
        cur = self.conn.execute("INSERT INTO questions (paper_id, question, answer, source_hl) VALUES (?, ?, ?, ?)",
                                (paper_id, question.strip(), answer.strip(), source_hl))
        self.conn.commit()
        return cur.lastrowid

    def update_question(self, qid: int, **fields) -> None:
        sets = ", ".join(f"{k} = ?" for k in fields)
        self.conn.execute(f"UPDATE questions SET {sets} WHERE id = ?", [*fields.values(), qid])
        self.conn.commit()

    def delete_question(self, qid: int) -> None:
        self.conn.execute("DELETE FROM questions WHERE id = ?", (qid,))
        self.conn.commit()

    def due_questions(self, limit: int = 50) -> list[dict]:
        return [dict(r) for r in self.conn.execute(
            "SELECT q.*, p.title, p.bibkey, p.authors, p.year FROM questions q JOIN papers p ON p.id = q.paper_id "
            "WHERE q.due <= date('now') ORDER BY q.due, q.id LIMIT ?", (limit,))]

    def due_count(self) -> int:
        return self.conn.execute("SELECT COUNT(*) FROM questions WHERE due <= date('now')").fetchone()[0]

    def review_question(self, qid: int, grade: int) -> None:
        """grade: 0 = again, 1 = hard, 2 = good, 3 = easy. SM-2 style scheduling."""
        q = self.conn.execute("SELECT * FROM questions WHERE id = ?", (qid,)).fetchone()
        if not q:
            return
        ease, interval, reps = q["ease"], q["interval"], q["reps"]
        if grade == 0:
            interval, reps = 1.0, 0
            ease = max(1.3, ease - 0.2)
        else:
            if reps == 0:
                interval = {1: 1.0, 2: 2.0, 3: 4.0}[grade]
            elif reps == 1:
                interval = {1: 3.0, 2: 6.0, 3: 10.0}[grade]
            else:
                interval = interval * ({1: 1.2, 2: ease, 3: ease * 1.3}[grade])
            ease = max(1.3, ease + {1: -0.15, 2: 0.0, 3: 0.15}[grade])
            reps += 1
        self.conn.execute(
            "UPDATE questions SET ease = ?, interval = ?, reps = ?, due = date('now', ?), last_review = datetime('now') WHERE id = ?",
            (ease, interval, reps, f"+{int(round(interval))} days", qid))
        self.conn.commit()

    # ------------------------------------------------------------------- tasks
    TASK_PRESETS = ["Read", "Read again / in depth", "Write summary", "Extract review fields", "Check claim", "Discuss with supervisor",
                    "Verify citation", "Get full text", "Cite in chapter"]

    def tasks_of(self, paper_id: int) -> list[dict]:
        return [dict(r) for r in self.conn.execute("SELECT * FROM tasks WHERE paper_id = ? ORDER BY done, due IS NULL, due, id", (paper_id,))]

    def add_task(self, paper_id: int, text: str, due: str | None = None) -> int:
        cur = self.conn.execute("INSERT INTO tasks (paper_id, text, due) VALUES (?, ?, ?)", (paper_id, text.strip(), due or None))
        self.conn.commit()
        return cur.lastrowid

    def update_task(self, task_id: int, **fields) -> None:
        sets = ", ".join(f"{k} = ?" for k in fields)
        self.conn.execute(f"UPDATE tasks SET {sets} WHERE id = ?", [*fields.values(), task_id])
        self.conn.commit()

    def delete_task(self, task_id: int) -> None:
        self.conn.execute("DELETE FROM tasks WHERE id = ?", (task_id,))
        self.conn.commit()

    def open_tasks(self) -> list[dict]:
        return [dict(r) for r in self.conn.execute(
            "SELECT t.*, p.title, p.bibkey FROM tasks t JOIN papers p ON p.id = t.paper_id WHERE t.done = 0 "
            "ORDER BY t.due IS NULL, t.due, t.id")]

    def task_counts(self) -> dict:
        r = self.conn.execute("SELECT COUNT(*) n, SUM(CASE WHEN due IS NOT NULL AND due < date('now') THEN 1 ELSE 0 END) overdue, "
                              "SUM(CASE WHEN due = date('now') THEN 1 ELSE 0 END) today FROM tasks WHERE done = 0").fetchone()
        return {"open": r["n"] or 0, "overdue": r["overdue"] or 0, "today": r["today"] or 0}

    def papers_with_open_tasks(self) -> list[int]:
        return [r["paper_id"] for r in self.conn.execute("SELECT DISTINCT paper_id FROM tasks WHERE done = 0")]

    # ---------------------------------------------------------------- sessions
    def start_session(self, paper_id: int, page: int) -> int:
        cur = self.conn.execute("INSERT INTO sessions (paper_id, started, from_page, to_page) VALUES (?, datetime('now'), ?, ?)",
                                (paper_id, page, page))
        self.conn.commit()
        return cur.lastrowid

    def end_session(self, session_id: int, page: int, highlights: int) -> None:
        self.conn.execute("UPDATE sessions SET ended = datetime('now'), to_page = ?, highlights = ? WHERE id = ?", (page, highlights, session_id))
        # drop trivial sessions (< 30 s, nothing done)
        self.conn.execute("DELETE FROM sessions WHERE id = ? AND highlights = 0 AND (julianday(ended) - julianday(started)) * 86400 < 30", (session_id,))
        self.conn.commit()

    def sessions_of(self, paper_id: int) -> list[dict]:
        return [dict(r) for r in self.conn.execute(
            "SELECT *, ROUND((julianday(COALESCE(ended, datetime('now'))) - julianday(started)) * 1440) AS minutes "
            "FROM sessions WHERE paper_id = ? ORDER BY started DESC", (paper_id,))]

    def reading_stats(self) -> dict:
        r = self.conn.execute(
            "SELECT COUNT(*) n, COALESCE(SUM((julianday(ended) - julianday(started)) * 1440), 0) m, COUNT(DISTINCT paper_id) p "
            "FROM sessions WHERE ended IS NOT NULL AND started >= datetime('now', '-7 days')").fetchone()
        return {"sessions_7d": r["n"], "minutes_7d": int(r["m"]), "papers_7d": r["p"]}

    # ------------------------------------------------------------- highlights
    def add_highlight(self, paper_id: int, page: int, text: str, comment: str = "", color: str = "#ffe066",
                      kind: str = "highlight", rects: list | None = None, facet: str = "") -> int:
        import json
        cur = self.conn.execute(
            "INSERT INTO highlights (paper_id, page, text, comment, color, kind, rects, facet) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (paper_id, page, text, comment, color, kind, json.dumps(rects or []), facet),
        )
        self.conn.commit()
        return cur.lastrowid

    def highlights_of(self, paper_id: int) -> list[dict]:
        import json
        out = []
        for r in self.conn.execute("SELECT * FROM highlights WHERE paper_id = ? ORDER BY page, id", (paper_id,)):
            d = dict(r)
            try:
                d["rects"] = json.loads(d.get("rects") or "[]")
            except ValueError:
                d["rects"] = []
            out.append(d)
        return out

    def update_highlight(self, hl_id: int, **fields) -> None:
        sets = ", ".join(f"{k} = ?" for k in fields)
        self.conn.execute(f"UPDATE highlights SET {sets} WHERE id = ?", [*fields.values(), hl_id])
        self.conn.commit()

    def delete_highlight(self, hl_id: int) -> None:
        self.conn.execute("DELETE FROM highlights WHERE id = ?", (hl_id,))
        self.conn.commit()

    # --------------------------------------------------------------- settings
    def get_setting(self, key: str, default: str = "") -> str:
        row = self.conn.execute("SELECT value FROM settings WHERE key = ?", (key,)).fetchone()
        return row["value"] if row else default

    def set_setting(self, key: str, value: str) -> None:
        self.conn.execute("INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value", (key, value))
        self.conn.commit()


def _title_key(t: str) -> str:
    import re
    return re.sub(r"[^a-z0-9]+", "", t.lower())


def _fts_query(q: str) -> str:
    """Turn free text into a safe FTS5 prefix query: each word -> "word"* ."""
    words = [w.replace('"', "") for w in q.split() if w.strip()]
    return " ".join(f'"{w}"*' for w in words) if words else '""'


_PALETTE = ["#e57373", "#f06292", "#ba68c8", "#9575cd", "#7986cb", "#64b5f6", "#4fc3f7",
            "#4dd0e1", "#4db6ac", "#81c784", "#aed581", "#dce775", "#ffd54f", "#ffb74d", "#ff8a65", "#a1887f"]


def _color_for(name: str) -> str:
    return _PALETTE[sum(map(ord, name.lower())) % len(_PALETTE)]
