"""Research tools on top of the local model and the library index (all offline).

- find_sources:  for each sentence of a draft, which passages in the library support it (+ hints from reference lists)
- key_points:    pre-fill a paper's key-points form, each value with its page
- gaps:          limitations / future-work statements of several papers, grouped into themes
- claim_map:     per paper of a collection: supports / contradicts / qualifies / does not address a claim

Everything the model returns is checked against the retrieved text where possible (quotes must be verbatim,
pages come from the passages, not from the model's memory).
"""
from __future__ import annotations

import json
import re
from typing import Callable

from meinkorpus.ai import index
from meinkorpus.ai.config import AIConfig
from meinkorpus.ai.index import Chunk
from meinkorpus.ai.tasks import _full_text_budget, _strip_think, search_query
from meinkorpus.core import i18n, library, metafix
from meinkorpus.core.db import Database

Report = Callable[[str], None]
Cancelled = Callable[[], bool]

_JUDGE_SYS = ("You check whether text passages from research papers support a statement. You are strict: a passage "
              "supports a statement only if it says the same thing, not if it is merely about the same topic. "
              "Output only the lines you are asked for.")


def _sys(cfg: AIConfig) -> str:
    return _JUDGE_SYS + i18n.ai_instruction(getattr(cfg, "language", "en"))


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9äöüß]+", " ", (s or "").lower()).strip()


def _verbatim(quote: str, text: str) -> bool:
    q = _norm(quote)
    return len(q) >= 20 and q in _norm(text)


def _best_sentence(statement: str, text: str) -> str:
    """Sentence of the passage sharing most content words with the statement (fallback when the model's quote is not verbatim)."""
    words = {w for w in re.findall(r"[a-zäöüß]{4,}", statement.lower())}
    best, score = "", 0
    for s in re.split(r"(?<=[.!?])\s+", " ".join(text.split())):
        sc = len(words & set(re.findall(r"[a-zäöüß]{4,}", s.lower())))
        if sc > score and 30 <= len(s) <= 400:
            best, score = s, sc
    return best


def split_statements(text: str) -> list[str]:
    """Sentences of a draft that make a statement worth a source (citations and headings removed)."""
    text = re.sub(r"\[@[^\]]*\]|\([A-ZÄÖÜ][^()]{2,40},? \d{4}[a-z]?\)", "", text or "")
    out = []
    for line in text.splitlines():
        line = line.strip().lstrip("-*•> ").strip()
        if not line or line.startswith("#"):
            continue
        for s in re.split(r"(?<=[.!?])\s+(?=[A-ZÄÖÜ\"“(])", line):
            s = s.strip()
            if len(s.split()) >= 3:
                out.append(s)
    return out[:40]


# ------------------------------------------------------------------ find a source
def _ref_hints(db: Database, statement: str, refs: list[dict], limit: int = 3) -> list[dict]:
    words = {w for w in re.findall(r"[a-zäöüß]{5,}", statement.lower())} - {"which", "their", "there", "these", "those", "about", "between", "students", "learning"}
    scored = []
    for r in refs:
        tw = set(re.findall(r"[a-zäöüß]{5,}", (r["title"] or "").lower()))
        sc = len(words & tw)
        if sc >= 2:
            scored.append((sc, r))
    scored.sort(key=lambda x: -x[0])
    out, seen = [], set()
    for sc, r in scored:
        if r["work_key"] in seen:
            continue
        seen.add(r["work_key"])
        out.append({"title": r["title"], "authors": r["authors"], "year": r["year"], "in_library": bool(r["matched_id"]),
                    "matched_id": r["matched_id"], "cited_by": r["citing_title"], "score": sc})
        if len(out) >= limit:
            break
    return out


def find_sources(db: Database, client, cfg: AIConfig, text: str, paper_ids: list[int], report: Report, cancelled: Cancelled) -> list[dict]:
    statements = split_statements(text)
    if not statements:
        return []
    for pid in paper_ids:
        library.ensure_text(db, pid)
    report(f"indexing {len(paper_ids)} papers (first time only)…")
    index.ensure_indexed(db, client, paper_ids, cfg.embed_model, cfg.chunk_tokens,
                         lambda i, n, _p: report(f"indexing paper {i + 1}/{n} (first time only)…"))
    try:
        refs = [dict(r) for r in db.conn.execute(
            "SELECT r.title, r.authors, r.year, r.work_key, r.matched_id, p.title AS citing_title FROM refs r JOIN papers p ON p.id = r.paper_id "
            "WHERE r.title != ''")]
    except Exception:  # noqa: BLE001
        refs = []
    out = []
    for n, st in enumerate(statements):
        if cancelled():
            break
        report(f"sentence {n + 1}/{len(statements)}: searching the library…")
        chunks = index.search(db, client, search_query(client, cfg, st), cfg.embed_model, paper_ids, top_k=5, per_paper_cap=2, anchors=False)
        cands = []
        if chunks:
            report(f"sentence {n + 1}/{len(statements)}: checking {len(chunks)} passages…")
            body = "\n\n".join(f"PASSAGE {i + 1}:\n{c.text}" for i, c in enumerate(chunks))
            prompt = (f"STATEMENT: \"{st}\"\n\n{body}\n\nFor EACH passage output exactly one line in this form:\n"
                      "N | SUPPORTS or PARTLY or NO | why, at most 20 words | \"the one sentence of the passage, copied verbatim, that carries the support\" (or - if NO)\n"
                      "SUPPORTS = the passage states the same thing. PARTLY = it supports part of the statement or a weaker version. NO = same topic only, or unrelated.")
            try:
                ans = _strip_think(client.chat(cfg.gen_model, [{"role": "system", "content": _sys(cfg)}, {"role": "user", "content": prompt + __import__("meinkorpus.core.i18n", fromlist=["ai_reminder"]).ai_reminder(getattr(cfg, "language", "en"))}],
                                               num_ctx=min(cfg.num_ctx, 8192), temperature=0.0))
            except Exception as e:  # noqa: BLE001
                ans = ""
                report(f"model error: {e}")
            verdicts: dict[int, tuple[str, str, str]] = {}
            for line in ans.splitlines():
                m = re.match(r"^\W*(\d+)\s*\|\s*(SUPPORTS|PARTLY|NO)\b[^|]*\|\s*(.*?)\s*(?:\|\s*(.*))?$", line.strip(), re.I)
                if m:
                    verdicts[int(m.group(1)) - 1] = (m.group(2).upper(), m.group(3).strip(), (m.group(4) or "").strip().strip('"“”- '))
            for i, c in enumerate(chunks):
                v, why, quote = verdicts.get(i, ("NO", "", ""))
                if v == "NO":
                    continue
                p = db.get_paper(c.paper_id)
                if not _verbatim(quote, c.text):
                    quote = _best_sentence(st, c.text) or " ".join(c.text.split())[:220]
                cands.append({"paper_id": c.paper_id, "bibkey": p.bibkey, "label": f"{metafix.short_authors(p.authors) or p.title[:30]} ({p.year or 'n.d.'})",
                              "title": p.title, "page": c.page + 1, "verdict": v, "why": why, "quote": quote})
            cands.sort(key=lambda x: x["verdict"] != "SUPPORTS")
        out.append({"statement": st, "candidates": cands, "refs": _ref_hints(db, st, refs) if not any(c["verdict"] == "SUPPORTS" for c in cands) else []})
    return out


def sources_markdown(results: list[dict]) -> str:
    out = ["### ✨ Source check (local model — open each passage and verify before citing)", ""]
    for r in results:
        sup = [c for c in r["candidates"] if c["verdict"] == "SUPPORTS"]
        mark = "✅" if sup else ("🟡" if r["candidates"] else "❌")
        out.append(f"{mark} **{r['statement']}**")
        if not r["candidates"]:
            out.append("- no supporting passage found in the library")
        for c in r["candidates"]:
            out.append(f"- {c['verdict'].lower()}: [@{c['bibkey']}, p. {c['page']}] — “{c['quote']}”" + (f" ({c['why']})" if c["why"] else ""))
        for h in r["refs"]:
            out.append(f"- lead from a reference list: {h['authors'].split(';')[0]} ({h['year'] or 'n.d.'}) *{h['title']}* — cited by “{h['cited_by'][:60]}”"
                       + (" (in your library)" if h["in_library"] else " (not in your library)"))
        out.append("")
    return "\n".join(out)


# ------------------------------------------------------------------ key points
def key_points(db: Database, client, cfg: AIConfig, paper_id: int, report: Report, overwrite: bool = False) -> dict[str, str]:
    """Fill the paper's key-points fields. Returns {field: value written}. Values are marked ✨ and carry the page."""
    p = db.get_paper(paper_id)
    library.ensure_text(db, paper_id)
    pages = db.text_of(paper_id) if db.has_text(paper_id) else []
    if not p or not pages:
        return {}
    fields = db.review_fields()
    have = db.fields_of(paper_id)
    todo = [f for f in fields if overwrite or not (have.get(f) or "").strip()]
    if not todo:
        return {}
    sel = _full_text_budget(pages, min(cfg.num_ctx, 16384))
    body = "\n\n".join(f"=== PAGE {i + 1} ===\n{t}" for i, t in sel)
    report(f"reading “{p.title[:50]}” ({len(sel)} of {len(pages)} pages)…")
    prompt = (
        f"Paper: {p.title}\n\nFill this reading form from the paper text below. Fields:\n" + "\n".join(f"- {f}" for f in todo)
        + "\n\nReply with ONE JSON object and nothing else, with exactly these field names as keys. Each value is an object "
          '{"text": "1–2 concise sentences with the concrete facts (design, sample size, instruments, numbers)", "page": N} '
          "where N is the page the information is on. Use null for a field the paper does not state — do not guess. "
          "For a field about relevance to the reader's own work, use null.\n\n" + body
    )
    sys = ("You extract structured reading notes from a research paper. Use only the paper text. Output JSON only."
           + i18n.ai_instruction(getattr(cfg, "language", "en")))
    ans = _strip_think(client.chat(cfg.gen_model, [{"role": "system", "content": sys}, {"role": "user", "content": prompt + __import__("meinkorpus.core.i18n", fromlist=["ai_reminder"]).ai_reminder(getattr(cfg, "language", "en"))}],
                                   num_ctx=min(cfg.num_ctx, 16384), temperature=0.0))
    m = re.search(r"\{.*\}", ans, re.S)
    if not m:
        return {}
    try:
        data = json.loads(m.group(0))
    except Exception:  # noqa: BLE001
        return {}
    written = {}
    low = {k.lower().strip(): v for k, v in data.items()} if isinstance(data, dict) else {}
    for f in todo:
        v = low.get(f.lower().strip())
        if not isinstance(v, dict) or not str(v.get("text") or "").strip():
            continue
        try:
            page = int(v.get("page")) if v.get("page") else None
        except (TypeError, ValueError):
            page = None
        if page is not None and not (1 <= page <= len(pages)):
            page = None
        val = "✨ " + " ".join(str(v["text"]).split()) + (f" [p. {page}]" if page else "")
        db.set_field(paper_id, f, val)
        written[f] = val
    return written


# ------------------------------------------------------------------ gaps
_GAP_QUERY = "limitations of this study, threats to validity, future work, open questions, further research is needed"


def gaps(db: Database, client, cfg: AIConfig, paper_ids: list[int], report: Report, cancelled: Cancelled) -> str:
    for pid in paper_ids:
        library.ensure_text(db, pid)
    index.ensure_indexed(db, client, paper_ids, cfg.embed_model, cfg.chunk_tokens,
                         lambda i, n, _p: report(f"indexing paper {i + 1}/{n} (first time only)…"))
    items: list[tuple[str, str, int]] = []          # (bibkey, statement, page)
    labels: dict[str, str] = {}
    for n, pid in enumerate(paper_ids):
        if cancelled():
            break
        p = db.get_paper(pid)
        report(f"paper {n + 1}/{len(paper_ids)}: {p.title[:50]}…")
        chunks = index.search(db, client, _GAP_QUERY, cfg.embed_model, [pid], top_k=4, anchors=True)
        if not chunks:
            continue
        labels[p.bibkey] = f"{metafix.short_authors(p.authors) or p.title[:25]} ({p.year or 'n.d.'})"
        body = "\n\n".join(f"PASSAGE [p. {c.page + 1}]\n{c.text}" for c in chunks)
        prompt = ("From the passages below, list the limitations and the future-work / open-question statements that the AUTHORS THEMSELVES "
                  "make about their own study. One per line, in this form:\n- L | statement in one sentence | p. N\n- F | statement in one sentence | p. N\n"
                  "(L = limitation, F = future work / open question). At most 6 lines. If the passages contain none, output NONE.\n\n" + body)
        try:
            ans = _strip_think(client.chat(cfg.gen_model, [{"role": "system", "content": _sys(cfg)}, {"role": "user", "content": prompt + __import__("meinkorpus.core.i18n", fromlist=["ai_reminder"]).ai_reminder(getattr(cfg, "language", "en"))}],
                                           num_ctx=min(cfg.num_ctx, 8192), temperature=0.0))
        except Exception:  # noqa: BLE001
            continue
        valid_pages = {c.page + 1 for c in chunks}
        for line in ans.splitlines():
            m = re.match(r"^\W*([LF])\s*\|\s*(.+?)\s*\|\s*p\.?\s*(\d+)", line.strip(), re.I)
            if m and int(m.group(3)) in valid_pages:
                items.append((p.bibkey, ("Limitation: " if m.group(1).upper() == "L" else "Future work: ") + m.group(2).strip(), int(m.group(3))))
    if not items:
        return "No limitation or future-work statements were found in the selected papers."
    report(f"grouping {len(items)} statements into themes…")
    listing = "\n".join(f"{i + 1}. (@{k}) {s}" for i, (k, s, _pg) in enumerate(items[:120]))
    prompt = ("Below are limitation and future-work statements from several papers. Group them into 4–8 themes (research gaps). "
              "Output one line per theme in this form:\nTHEME: short name of the gap | numbers of the statements that belong to it, comma-separated\n"
              "Every statement number appears in exactly one theme.\n\n" + listing)
    themes: list[tuple[str, list[int]]] = []
    try:
        ans = _strip_think(client.chat(cfg.gen_model, [{"role": "system", "content": _sys(cfg)}, {"role": "user", "content": prompt + __import__("meinkorpus.core.i18n", fromlist=["ai_reminder"]).ai_reminder(getattr(cfg, "language", "en"))}],
                                       num_ctx=min(cfg.num_ctx, 12288), temperature=0.0))
        for line in ans.splitlines():
            m = re.match(r"^\W*THEME:\s*(.+?)\s*\|\s*([\d,\s]+)$", line.strip(), re.I)
            if m:
                nums = [int(x) - 1 for x in re.findall(r"\d+", m.group(2)) if 0 < int(x) <= len(items)]
                if nums:
                    themes.append((m.group(1).strip(), nums))
    except Exception:  # noqa: BLE001
        pass
    used = {i for _t, ns in themes for i in ns}
    rest = [i for i in range(len(items)) if i not in used]
    if rest:
        themes.append(("Other statements", rest))
    themes.sort(key=lambda t: -len({items[i][0] for i in t[1]}))
    out = [f"### ✨ Research gaps named in {len(labels)} papers (local model — verify each statement on its page)", ""]
    for name, nums in themes:
        papers = {items[i][0] for i in nums}
        out.append(f"#### {name} — {len(papers)} paper(s)")
        for i in nums:
            k, s, pg = items[i]
            out.append(f"- {labels.get(k, k)}: {s} [@{k}, p. {pg}]")
        out.append("")
    return "\n".join(out)


# ------------------------------------------------------------------ claim map
STANCES = ["SUPPORTS", "CONTRADICTS", "QUALIFIES", "NOT ADDRESSED"]


def claim_map(db: Database, client, cfg: AIConfig, claim: str, paper_ids: list[int], report: Report, cancelled: Cancelled) -> list[dict]:
    for pid in paper_ids:
        library.ensure_text(db, pid)
    index.ensure_indexed(db, client, paper_ids, cfg.embed_model, cfg.chunk_tokens,
                         lambda i, n, _p: report(f"indexing paper {i + 1}/{n} (first time only)…"))
    q = search_query(client, cfg, claim)
    out = []
    for n, pid in enumerate(paper_ids):
        if cancelled():
            break
        p = db.get_paper(pid)
        report(f"paper {n + 1}/{len(paper_ids)}: {p.title[:50]}…")
        chunks = index.search(db, client, q, cfg.embed_model, [pid], top_k=3, anchors=False)
        row = {"paper_id": pid, "bibkey": p.bibkey, "label": f"{metafix.short_authors(p.authors) or p.title[:30]} ({p.year or 'n.d.'})",
               "title": p.title, "stance": "NOT ADDRESSED", "why": "", "quote": "", "page": None}
        if chunks:
            body = "\n\n".join(f"PASSAGE {i + 1}:\n{c.text}" for i, c in enumerate(chunks))
            prompt = (f"CLAIM: \"{claim}\"\n\nThe passages below are from ONE paper. Decide the paper's position on the claim, from the passages only. "
                      "Answer in exactly this form:\nVERDICT: SUPPORTS or CONTRADICTS or QUALIFIES or NOT ADDRESSED\nPASSAGE: number of the decisive passage\n"
                      "WHY: one sentence\nQUOTE: \"the decisive sentence, copied verbatim from that passage\"\n"
                      "QUALIFIES = supports it only under conditions, or reports mixed evidence. NOT ADDRESSED = same topic only, or unrelated.\n\n" + body)
            try:
                ans = _strip_think(client.chat(cfg.gen_model, [{"role": "system", "content": _sys(cfg)}, {"role": "user", "content": prompt + __import__("meinkorpus.core.i18n", fromlist=["ai_reminder"]).ai_reminder(getattr(cfg, "language", "en"))}],
                                               num_ctx=min(cfg.num_ctx, 8192), temperature=0.0))
            except Exception:  # noqa: BLE001
                ans = ""
            v = re.search(r"VERDICT:\s*(SUPPORTS|CONTRADICTS|QUALIFIES|NOT ADDRESSED)", ans, re.I)
            pn = re.search(r"PASSAGE:\s*(\d+)", ans)
            why = re.search(r"WHY:\s*(.+)", ans)
            quote = re.search(r"QUOTE:\s*(.+)", ans)
            if v:
                row["stance"] = v.group(1).upper()
            if row["stance"] != "NOT ADDRESSED":
                ci = (int(pn.group(1)) - 1) if pn and 0 < int(pn.group(1)) <= len(chunks) else 0
                c = chunks[ci]
                qt = quote.group(1).strip().strip('"“”') if quote else ""
                if not _verbatim(qt, c.text):
                    hit = next((x for x in chunks if _verbatim(qt, x.text)), None)
                    if hit:
                        c = hit
                    else:
                        qt = _best_sentence(claim, c.text) or " ".join(c.text.split())[:220]
                row.update(why=why.group(1).strip() if why else "", quote=qt, page=c.page + 1)
        out.append(row)
    return out


def claim_map_markdown(claim: str, rows: list[dict]) -> str:
    out = [f"### ✨ Claim map: “{claim}”", "_local model — open each passage and verify before use_", ""]
    for st, head in (("SUPPORTS", "Supports"), ("CONTRADICTS", "Contradicts"), ("QUALIFIES", "Qualifies / mixed"), ("NOT ADDRESSED", "Does not address")):
        grp = [r for r in rows if r["stance"] == st]
        if not grp:
            continue
        out.append(f"#### {head} ({len(grp)})")
        for r in grp:
            if st == "NOT ADDRESSED":
                out.append(f"- {r['label']}")
            else:
                out.append(f"- {r['label']}: {r['why']} — “{r['quote']}” [@{r['bibkey']}, p. {r['page']}]")
        out.append("")
    return "\n".join(out)
