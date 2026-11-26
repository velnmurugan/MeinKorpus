"""SQLite access layer. Plain sqlite3, one connection per app.

All functions take/return simple dicts so the UI never touches SQL.
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterable, Optional

from paperdesk.core import paths

STATUSES = ("to_read", "reading", "read")
STATUS_LABELS = {"to_read": "To read", "reading": "Reading", "read": "Read"}
PRIORITY_LABELS = {0: "–", 1: "Low", 2: "Medium", 3: "High"}
RELATIONS = {"cites": "cites", "related": "related to", "extends": "builds on", "contradicts": "contradicts", "same_topic": "same topic as"}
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
        self.conn.execute("PRAGMA journal_mode = WAL")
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
        if "parent_id" not in cols("lists"):
            self.conn.execute("ALTER TABLE lists ADD COLUMN parent_id INTEGER REFERENCES lists(id) ON DELETE CASCADE")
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

    def close(self) -> None:
        self.conn.close()

    # ----------------------------------------------------------------- papers
    def add_paper(self, **fields) -> int:
        cols = ", ".join(fields)
        marks = ", ".join("?" for _ in fields)
        cur = self.conn.execute(f"INSERT INTO papers ({cols}) VALUES ({marks})", list(fields.values()))
        self.conn.commit()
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
        order: str = "added_at DESC",
    ) -> list[Paper]:
        where, params = [], []
        joins = []
        if status:
            where.append("p.status = ?")
            params.append(status)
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
    def add_link(self, from_id: int, to_id: int, relation: str = "related", note: str = "", auto: bool = False) -> None:
        if from_id == to_id:
            return
        self.conn.execute(
            "INSERT OR IGNORE INTO paper_links (from_id, to_id, relation, note, auto) VALUES (?, ?, ?, ?, ?)",
            (from_id, to_id, relation, note, int(auto)),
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

    # ------------------------------------------------------------- highlights
    def add_highlight(self, paper_id: int, page: int, text: str, comment: str = "", color: str = "#ffe066",
                      kind: str = "highlight", rects: list | None = None) -> int:
        import json
        cur = self.conn.execute(
            "INSERT INTO highlights (paper_id, page, text, comment, color, kind, rects) VALUES (?, ?, ?, ?, ?, ?, ?)",
            (paper_id, page, text, comment, color, kind, json.dumps(rects or [])),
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
