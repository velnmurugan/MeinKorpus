"""Small AI helpers spread over the interface (all local, all offline).

- explain:          explain / simplify / translate a passage selected in the reader
- semantic_search:  find papers and passages by meaning, not by words
- similar:          papers close in content to a given paper (paper-level embeddings)
- draft_paragraph:  write a synthesis paragraph from chosen evidence, citing only that evidence
- suggest_tags:     propose tags for a paper from the tags that already exist
- name_terms:       give Concept highlights without a comment a term (for the glossary)
- fill_form:        extract named fields from a paper, each with its page (review extraction)
- compare:          what differs between two papers
- digest_summary:   three sentences on top of the reading digest
"""
from __future__ import annotations

import json
import re
import zlib
from typing import Callable

import numpy as np

from meinkorpus.ai import index
from meinkorpus.ai.config import AIConfig
from meinkorpus.ai.tasks import _full_text_budget, _strip_think, search_query
from meinkorpus.core import i18n, library, metafix
from meinkorpus.core.db import Database

Report = Callable[[str], None]
Cancelled = Callable[[], bool]

SCHEMA = """
CREATE TABLE IF NOT EXISTS ai_paper_vec (
    paper_id INTEGER NOT NULL,
    model    TEXT NOT NULL,
    sig      TEXT NOT NULL,
    vec      BLOB NOT NULL,
    PRIMARY KEY (paper_id, model)
);
"""


def _lang(cfg: AIConfig) -> str:
    return getattr(cfg, "language", "en")


def _chat(client, cfg: AIConfig, system: str, prompt: str, temperature: float = 0.1, num_ctx: int | None = None, german: bool = True) -> str:
    lang = _lang(cfg) if german else "en"
    msgs = [{"role": "system", "content": system + i18n.ai_instruction(lang)},
            {"role": "user", "content": prompt + i18n.ai_reminder(lang)}]
    return _strip_think(client.chat(cfg.gen_model, msgs, num_ctx=num_ctx or min(cfg.num_ctx, 8192), temperature=temperature)).strip()


def _label(p) -> str:
    return f"{metafix.short_authors(p.authors) or '—'} ({p.year or 'n.d.'})"


# ------------------------------------------------------------------ 1 explain a selection
MODES = {"explain": "Explain", "simplify": "Simplify", "de": "Translate to German", "en": "Translate to English"}


def explain(client, cfg: AIConfig, text: str, mode: str, title: str = "") -> str:
    text = " ".join((text or "").split())[:4000]
    if mode in ("de", "en"):
        target = "German" if mode == "de" else "English"
        sys = "You are a careful scientific translator. Output only the translation."
        prompt = (f"Translate this passage from a research paper into {target}. Keep technical terms that are normally left "
                  f"untranslated, keep numbers and citations exactly.\n\nPASSAGE:\n{text}")
        msgs = [{"role": "system", "content": sys}, {"role": "user", "content": prompt}]
        return _strip_think(client.chat(cfg.gen_model, msgs, num_ctx=min(cfg.num_ctx, 8192), temperature=0.0)).strip()
    if mode == "simplify":
        task = ("Rewrite this passage in plain language for a reader from another field: short sentences, no jargon "
                "(explain a term in brackets if it must stay). Do not add information that is not in the passage.")
    else:
        task = ("Explain what this passage says and why it matters in the paper: 3–5 sentences. Explain technical terms "
                "briefly. Do not add facts that are not in the passage; if something is unclear from the passage alone, say so.")
    sys = "You help a researcher understand a passage from a research paper. Use only the passage."
    return _chat(client, cfg, sys, f"{task}\n\nPaper: {title or '—'}\n\nPASSAGE:\n{text}")


# ------------------------------------------------------------------ paper-level vectors (similar papers, search)
def _paper_text(db: Database, p) -> str:
    body = (p.abstract or "").strip()
    if len(body) < 200 and db.has_text(p.id):
        pages = db.text_of(p.id)
        body = " ".join(" ".join(pages[:2]).split())[:1800]
    return f"{p.title}\n{body}"[:2200]


def ensure_paper_vecs(db: Database, client, model: str, paper_ids: list[int] | None = None, report: Report | None = None) -> int:
    """Embed title + abstract of each paper once (seconds for a whole library). Returns how many were (re)computed."""
    db.conn.executescript(SCHEMA)
    have = {r["paper_id"]: r["sig"] for r in db.conn.execute("SELECT paper_id, sig FROM ai_paper_vec WHERE model = ?", (model,))}
    todo = []
    for p in db.list_papers():
        if paper_ids is not None and p.id not in paper_ids:
            continue
        t = _paper_text(db, p)
        sig = f"{len(t)}:{zlib.crc32(t.encode('utf-8'))}"
        if len(t.strip()) > 20 and have.get(p.id) != sig:
            todo.append((p.id, t, sig))
    for i in range(0, len(todo), 16):
        batch = todo[i:i + 16]
        if report:
            report(f"indexing papers {i + 1}–{min(i + 16, len(todo))} of {len(todo)}")
        vecs = client.embed(model, [t for _id, t, _s in batch])
        for (pid, _t, sig), v in zip(batch, vecs):
            a = np.asarray(v, dtype=np.float32)
            a /= (np.linalg.norm(a) + 1e-9)
            db.conn.execute("INSERT OR REPLACE INTO ai_paper_vec (paper_id, model, sig, vec) VALUES (?,?,?,?)", (pid, model, sig, a.tobytes()))
        db.conn.commit()
    return len(todo)


def _paper_vecs(db: Database, model: str) -> tuple[list[int], np.ndarray | None]:
    db.conn.executescript(SCHEMA)
    rows = db.conn.execute("SELECT paper_id, vec FROM ai_paper_vec WHERE model = ?", (model,)).fetchall()
    alive = {p.id for p in db.list_papers()}
    rows = [r for r in rows if r["paper_id"] in alive]
    if not rows:
        return [], None
    return [r["paper_id"] for r in rows], np.vstack([np.frombuffer(r["vec"], dtype=np.float32) for r in rows])


def similar(db: Database, client, cfg: AIConfig, paper_id: int, top: int = 8, report: Report | None = None) -> list[tuple[int, float]]:
    ensure_paper_vecs(db, client, cfg.embed_model, None, report)
    ids, mat = _paper_vecs(db, cfg.embed_model)
    if mat is None or paper_id not in ids:
        return []
    q = mat[ids.index(paper_id)]
    sims = mat @ q
    order = [int(i) for i in np.argsort(-sims) if ids[int(i)] != paper_id][:top]
    return [(ids[i], float(sims[i])) for i in order]


# ------------------------------------------------------------------ 2 search by meaning
def semantic_search(db: Database, client, cfg: AIConfig, query: str, report: Report | None = None, top_papers: int = 15, top_passages: int = 12) -> dict:
    """{'query': english query, 'papers': [(paper_id, score)], 'passages': [Chunk], 'indexed': n papers with a passage index}"""
    q = search_query(client, cfg, query)
    ensure_paper_vecs(db, client, cfg.embed_model, None, report)
    ids, mat = _paper_vecs(db, cfg.embed_model)
    papers: list[tuple[int, float]] = []
    if mat is not None:
        v = np.asarray(client.embed(cfg.embed_model, [q])[0], dtype=np.float32)
        v /= (np.linalg.norm(v) + 1e-9)
        sims = mat @ v
        papers = [(ids[int(i)], float(sims[int(i)])) for i in np.argsort(-sims)[:top_papers]]
    index._ensure(db)
    indexed = [r[0] for r in db.conn.execute("SELECT DISTINCT paper_id FROM ai_chunks WHERE model = ?", (cfg.embed_model,))]
    passages = index.search(db, client, q, cfg.embed_model, indexed, top_k=top_passages, per_paper_cap=2, anchors=False) if indexed else []
    return {"query": q, "papers": papers, "passages": passages, "indexed": len(indexed)}


# ------------------------------------------------------------------ 3 synthesis paragraph from evidence
def draft_paragraph(client, cfg: AIConfig, items: list[dict], topic: str = "") -> tuple[str, list[str]]:
    """items: [{bibkey, page (1-based), text, comment, label}]. Returns (paragraph, problems). Citations outside the
    given evidence are removed and reported."""
    lines = []
    for i, it in enumerate(items[:14], 1):
        note = f" (reader's note: {it['comment'].strip()})" if (it.get("comment") or "").strip() else ""
        lines.append(f"[E{i}] cite as [@{it['bibkey']}, p. {it['page']}] — {it.get('label', '')}: “{' '.join(it['text'].split())[:700]}”{note}")
    sys = ("You draft one paragraph of a literature review from evidence quotes. You use ONLY the evidence given; you never "
           "add facts, numbers or sources from memory.")
    prompt = (
        (f"Topic of the section: {topic}\n\n" if topic.strip() else "")
        + "EVIDENCE:\n" + "\n".join(lines)
        + "\n\nWrite ONE paragraph of 4–7 sentences that synthesises this evidence: say what the sources agree on, where they "
          "differ, and what follows. After every statement put the citation of the evidence it rests on, exactly in the form "
          "given after 'cite as', e.g. [@key, p. 5]. Use every citation marker only as given. Paraphrase; do not copy whole "
          "sentences. Output only the paragraph."
    )
    text = _chat(client, cfg, sys, prompt, temperature=0.2)
    allowed = {it["bibkey"] for it in items}
    problems: list[str] = []

    def fix(m):
        keys = re.findall(r"@([\w:\-.]+)", m.group(0))
        if keys and all(k.rstrip(".") in allowed for k in keys):
            return m.group(0)
        problems.append(m.group(0))
        return ""
    text = re.sub(r"\[[^\[\]]*@[^\[\]]*\]", fix, text)
    text = re.sub(r"\[E\d+\]", "", text)
    text = re.sub(r"[ \t]{2,}", " ", text).replace(" .", ".").strip()
    if not re.search(r"\[@", text):
        problems.append("no citation kept")
    return text, problems


# ------------------------------------------------------------------ 5 tag suggestions
def suggest_tags(db: Database, client, cfg: AIConfig, paper_id: int, max_tags: int = 4) -> list[str]:
    p = db.get_paper(paper_id)
    tags = [t["name"] if isinstance(t, dict) else str(t) for t in db.all_tags()]
    tags = [t for t in tags if t and t not in (p.tags or [])]
    if not p or not tags:
        return []
    sys = "You assign existing library tags to a research paper. Output JSON only."
    prompt = (f"EXISTING TAGS: {json.dumps(tags[:150], ensure_ascii=False)}\n\nPaper title: {p.title}\n\nAbstract / first page:\n"
              f"{_paper_text(db, p)[:1800]}\n\nChoose the tags from EXISTING TAGS that clearly apply to this paper (0 to {max_tags}). "
              'Never invent a tag. Reply with JSON only: {"tags": ["..."]}')
    ans = _chat(client, cfg, sys, prompt, temperature=0.0, german=False)
    m = re.search(r"\{.*\}", ans, re.S)
    try:
        got = json.loads(m.group(0)).get("tags", []) if m else []
    except Exception:  # noqa: BLE001
        got = []
    low = {t.lower(): t for t in tags}
    out = []
    for g in got if isinstance(got, list) else []:
        t = low.get(str(g).strip().lower())
        if t and t not in out:
            out.append(t)
    return out[:max_tags]


# ------------------------------------------------------------------ 6 name glossary terms
def name_terms(db: Database, client, cfg: AIConfig, highlights: list[dict], report: Report | None = None, cancelled: Cancelled | None = None) -> int:
    """Give each Concept highlight without a comment a term (1–4 words that occur in the passage). Stored as the
    highlight's comment, prefixed ✨. Returns how many were named."""
    todo = [h for h in highlights if not (h.get("comment") or "").strip() and len((h.get("text") or "").split()) >= 3]
    n = 0
    sys = "You name the concept that a passage from a research paper defines or describes. Output JSON only."
    for i in range(0, len(todo), 8):
        if cancelled and cancelled():
            break
        batch = todo[i:i + 8]
        if report:
            report(f"naming terms {i + 1}–{min(i + 8, len(todo))} of {len(todo)}")
        body = "\n".join(f"[{j + 1}] {' '.join(h['text'].split())[:500]}" for j, h in enumerate(batch))
        prompt = (f"{body}\n\nFor each numbered passage give the term it defines or is mainly about: 1–4 words, a noun phrase that "
                  'occurs in the passage, in the language of the passage, singular, lower case. Use null if the passage defines '
                  'nothing. Reply with JSON only: {"1": "term", "2": null, ...}')
        ans = _chat(client, cfg, sys, prompt, temperature=0.0, german=False)
        m = re.search(r"\{.*\}", ans, re.S)
        try:
            data = json.loads(m.group(0)) if m else {}
        except Exception:  # noqa: BLE001
            data = {}
        for j, h in enumerate(batch):
            term = data.get(str(j + 1))
            if not isinstance(term, str):
                continue
            term = " ".join(term.split()).strip(" .,:;\"'“”")
            words = term.lower().split()
            text_low = " ".join(h["text"].lower().split())
            if not (1 <= len(words) <= 4) or len(term) > 40 or not all(w.rstrip("s") in text_low for w in words):
                continue
            db.update_highlight(h["id"], comment="✨ " + term.lower())
            n += 1
    return n


# ------------------------------------------------------------------ 7 form filling (review extraction)
def fill_form(db: Database, client, cfg: AIConfig, paper_id: int, fields: list[str], report: Report | None = None) -> dict[str, str]:
    """{field: '✨ text [p. N]'} for the fields the paper states. Nothing is stored here."""
    p = db.get_paper(paper_id)
    library.ensure_text(db, paper_id)
    pages = db.text_of(paper_id) if db.has_text(paper_id) else []
    if not p or not pages or not fields:
        return {}
    sel = _full_text_budget(pages, min(cfg.num_ctx, 16384))
    body = "\n\n".join(f"=== PAGE {i + 1} ===\n{t}" for i, t in sel)
    if report:
        report(f"reading “{p.title[:50]}”")
    sys = "You extract data from a research paper for a systematic review. Use only the paper text. Output JSON only."
    prompt = (
        f"Paper: {p.title}\n\nExtract these items from the paper text below:\n" + "\n".join(f"- {f}" for f in fields)
        + "\n\nReply with ONE JSON object and nothing else, with exactly these item names as keys. Each value is an object "
          '{"text": "short, concrete value (numbers, design, instruments) — at most 2 sentences", "page": N} where N is the page '
          "the information is on. Use null for an item the paper does not state — do not guess.\n\n" + body
    )
    ans = _chat(client, cfg, sys, prompt, temperature=0.0, num_ctx=min(cfg.num_ctx, 16384))
    m = re.search(r"\{.*\}", ans, re.S)
    try:
        data = json.loads(m.group(0)) if m else {}
    except Exception:  # noqa: BLE001
        data = {}
    low = {str(k).lower().strip(): v for k, v in data.items()} if isinstance(data, dict) else {}
    out = {}
    for f in fields:
        v = low.get(f.lower().strip())
        if not isinstance(v, dict) or not str(v.get("text") or "").strip():
            continue
        try:
            page = int(v.get("page")) if v.get("page") else None
        except (TypeError, ValueError):
            page = None
        if page is not None and not (1 <= page <= len(pages)):
            page = None
        out[f] = "✨ " + " ".join(str(v["text"]).split()) + (f" [p. {page}]" if page else "")
    return out


# ------------------------------------------------------------------ 8 compare two papers
def _card(db: Database, p) -> str:
    fields = db.fields_of(p.id)
    parts = [f"Title: {p.title}", f"Authors / year: {_label(p)}"]
    if (p.abstract or "").strip():
        parts.append("Abstract: " + " ".join(p.abstract.split())[:1500])
    elif db.has_text(p.id):
        parts.append("First page: " + " ".join(" ".join(db.text_of(p.id)[:1]).split())[:1500])
    for k, v in fields.items():
        if (v or "").strip():
            parts.append(f"{k}: {v.strip()[:400]}")
    if (p.summary or "").strip():
        parts.append("Reader's summary: " + " ".join(p.summary.split())[:900])
    return "\n".join(parts)


def compare(db: Database, client, cfg: AIConfig, a_id: int, b_id: int) -> str:
    a, b = db.get_paper(a_id), db.get_paper(b_id)
    sys = "You compare two research papers for a researcher. Use only the information given; never add facts from memory."
    heads = ["Research question", "Method and data", "Findings", "Where they agree", "Where they differ"]
    if _lang(cfg) == "de":
        heads = [i18n.DE.get(h, h) for h in heads]
    prompt = (
        f"PAPER A\n{_card(db, a)}\n\nPAPER B\n{_card(db, b)}\n\n"
        "Compare the two papers. Output Markdown with exactly these headings and 1–3 short bullet points each, naming A and B "
        "explicitly:\n" + "".join(f"## {h}\n" for h in heads) +
        "If the information given does not cover a point for one paper, say 'not stated' for that paper."
    )
    return _chat(client, cfg, sys, prompt, temperature=0.1)


# ------------------------------------------------------------------ 9 digest summary
def digest_summary(client, cfg: AIConfig, digest_md: str) -> str:
    sys = "You summarise a researcher's reading log for a meeting with their supervisor. Use only the log."
    prompt = ("Write exactly three sentences in the first person: (1) what I read and how much, (2) the most important things "
              "I noted or found, (3) what is open or next. No bullet points, no heading.\n\nREADING LOG:\n" + digest_md[:9000])
    return _chat(client, cfg, sys, prompt, temperature=0.2)
