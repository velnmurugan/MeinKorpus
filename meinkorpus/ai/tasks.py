"""AI tasks. Every result is a draft with evidence; nothing is written into the library automatically.

Result.text uses citation markers the UI/verify layer understands:
   [p. 7]            -> page of the current paper
   [@bibkey, p. 7]   -> paper + page (collection tasks)
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Callable

from meinkorpus.ai import index
from meinkorpus.ai.config import AIConfig
from meinkorpus.core import library
from meinkorpus.ai import chat as chatmod
from meinkorpus.ai.index import Chunk
from meinkorpus.ai.ollama import OllamaClient
from meinkorpus.core.db import FACETS, Database, Paper

SYSTEM = (
    "You are a careful research assistant for a doctoral researcher. You only use the provided passages. "
    "Never invent facts, numbers, authors or citations. Answer from the passages whenever they contain anything relevant, "
    "including names, tables and lists; say that the passages do not answer the question only when none of them touches it. "
    "Write concise academic English. Every sentence that states something from a paper MUST end with a page "
    "citation in the exact form given in the instructions, and the page must be the one in the header of the passage "
    "the sentence comes from. Report every statistic in the cited sentence with its exact value (e.g. percentages, "
    "test statistics, effect sizes, kappa, sample sizes). "
    "Check the question's premise: if a question presupposes something the passages do not support or that the paper "
    "explicitly limits (e.g. asks about causation when the study is observational/correlational, or asks for an outcome "
    "the paper did not measure), say so first and keep the paper's own wording (\"was associated with\", \"was followed by\")."
)


@dataclass
class Result:
    text: str
    evidence: list[Chunk] = field(default_factory=list)
    task: str = ""
    scope: str = ""
    rewritten: str = ""        # standalone form of a follow-up question (empty if unchanged)
    sentences: list | None = None   # support check computed in the worker (German mode: by embeddings)


def _system(cfg: AIConfig) -> str:
    from meinkorpus.core import i18n
    out = SYSTEM
    prof = (getattr(cfg, "profile", "") or "").strip()
    if prof:
        out += (" About the reader (use this only to choose emphasis, examples and what counts as relevant; it is "
                "never a source of facts and must not be cited): " + prof[:400])
    return out + i18n.ai_instruction(getattr(cfg, "language", "en"))


def _strip_think(t: str) -> str:
    import re as _re
    return _re.sub(r"<think>.*?</think>", "", t or "", flags=_re.S).strip()


def search_query(client: OllamaClient, cfg: AIConfig, text: str) -> str:
    """Query used for retrieval. In German mode the question is also translated to English, because the papers'
    wording (and therefore the keyword part of the search) is usually English."""
    if getattr(cfg, "language", "en") != "de":
        return text
    try:
        en = _strip_think(client.chat(cfg.gen_model, [
            {"role": "system", "content": "Translate the user's text into English. Output only the translation, one line."},
            {"role": "user", "content": text}], num_ctx=2048, temperature=0.0))
        en = en.splitlines()[0].strip().strip('"') if en else ""
    except Exception:  # noqa: BLE001
        en = ""
    return f"{en} {text}".strip() if en and len(en) < 600 else text


def embed_fn(client: OllamaClient, cfg: AIConfig):
    """Embedding function for the cross-lingual support check (German answer vs. English passage)."""
    if getattr(cfg, "language", "en") != "de":
        return None
    return lambda texts: client.embed(cfg.embed_model, texts)


def _check(db: Database, client: OllamaClient, cfg: AIConfig, text: str, chunks: list[Chunk]):
    emb = embed_fn(client, cfg)
    if emb is None:
        return None
    try:
        from meinkorpus.ai import verify
        keys = {c.paper_id: db.get_paper(c.paper_id).bibkey for c in chunks}
        text = verify.repair_citations(text, chunks, keys)
        return verify.check(text, chunks, keys, embed=emb)
    except Exception:  # noqa: BLE001
        return None


def _passages(chunks: list[Chunk], db: Database, with_key: bool) -> str:
    out = []
    for c in chunks:
        tag = f"[@{db.get_paper(c.paper_id).bibkey}, p. {c.page + 1}]" if with_key else f"[p. {c.page + 1}]"
        out.append(f"PASSAGE {tag}\n{c.text}")
    return "\n\n".join(out)


def _full_text_budget(pages: list[str], num_ctx: int) -> list[tuple[int, str]]:
    """Pages that fit into ~70 % of the context (approx. 4 chars/token)."""
    budget = int(num_ctx * 0.7 * 4)
    out, used = [], 0
    for i, t in enumerate(pages):
        if used + len(t) > budget:
            break
        out.append((i, t))
        used += len(t)
    return out


# ------------------------------------------------------------------ summary
def structured_summary(db: Database, client: OllamaClient, cfg: AIConfig, paper: Paper,
                       on_token: Callable[[str], None] | None = None) -> Result:
    library.ensure_text(db, paper.id)
    pages = db.text_of(paper.id)
    if not pages:
        return Result("No extractable text for this paper (reference only, or a scanned PDF without a text layer).", task="summary")
    sel = _full_text_budget(pages, cfg.num_ctx)
    body = "\n\n".join(f"=== PAGE {i + 1} ===\n{t}" for i, t in sel)
    truncated = len(sel) < len(pages)
    from meinkorpus.core import i18n
    de = getattr(cfg, "language", "en") == "de"
    facets = "\n".join(f"## {i18n.DE.get(label, label) if de else label}" for _k, (label, _c, _f) in FACETS.items())
    prompt = (
        f"Paper: {paper.title} ({paper.authors}, {paper.year or 'n.d.'}).\n"
        f"Read the paper text below and write a structured summary with exactly these five sections:\n{facets}\n\n"
        "Rules: 2–5 bullet points per section; each bullet ends with its page citation in the form [p. N]; "
        "quote numbers exactly as in the text and include the effect sizes and agreement statistics the paper reports; "
        "for the last section copy 2–3 sentences VERBATIM from the text in quotation marks — do not assemble or paraphrase, "
        "and cite the page the sentence is on. "
        + ("NOTE: only the first pages fit; say so in one line at the end.\n" if truncated else "")
        + f"\n{body}"
    )
    text = client.chat(cfg.gen_model, [{"role": "system", "content": _system(cfg)}, {"role": "user", "content": prompt + __import__("meinkorpus.core.i18n", fromlist=["ai_reminder"]).ai_reminder(getattr(cfg, "language", "en"))}],
                       num_ctx=cfg.num_ctx, temperature=cfg.temperature, on_token=on_token)
    ev = [Chunk(0, paper.id, i, t) for i, t in sel]
    return Result(text, ev, task="summary", scope=paper.title)


# -------------------------------------------------------------------- Q&A
def ask(db: Database, client: OllamaClient, cfg: AIConfig, question: str, paper_ids: list[int],
        on_token: Callable[[str], None] | None = None, progress=None,
        history: list[tuple[str, str]] | None = None) -> Result:
    for pid in paper_ids:
        library.ensure_text(db, pid)
    index.ensure_indexed(db, client, paper_ids, cfg.embed_model, cfg.chunk_tokens, progress)
    history = history or []
    rewritten = ""
    retrieval_q = question
    if chatmod.looks_like_followup(question, history):
        if progress:
            progress(-1, 0, "rewriting follow-up")
        rq = chatmod.rewrite_question(client, cfg.gen_model, question, history)
        if rq.strip().lower() != question.strip().lower():
            rewritten, retrieval_q = rq, rq
    multi = len(paper_ids) > 1
    retrieval_q = search_query(client, cfg, retrieval_q)
    chunks = index.search(db, client, retrieval_q, cfg.embed_model, paper_ids, top_k=cfg.top_k * (2 if multi else 1),
                          per_paper_cap=3 if multi else None)
    if not chunks:
        return Result("No text could be indexed for the selected paper(s) — reference-only records or scanned PDFs without a text layer.", task="ask")
    cite = "[@bibkey, p. N] exactly as given in the passage header" if multi else "[p. N]"
    none = "The selected papers do not address this." if multi else "The paper does not address this."
    prompt = (
        "PASSAGES (the only material you may use):\n\n" + _passages(chunks, db, multi) + "\n\n"
        + chatmod.history_block(history)
        + "INSTRUCTIONS\n"
        + "1. Read every passage. Find the ones that mention the question's key terms, even in passing (a table row, a dataset name, a footnote counts).\n"
        + f"2. Answer from those passages. End every sentence with its citation {cite}; the page is the one in the header of the passage the sentence comes from.\n"
        + "3. Start with a one-sentence direct answer (the verdict), then the details. "
        + ("If different papers disagree, say so explicitly. " if multi else "")
        + "Do not reinterpret a measured outcome as a different construct (e.g. engagement is not learning gain). "
        + "When a cited sentence contains several statistics (percentages, kappa, chi-square, effect sizes, n), report all of them.\n"
        + f"4. Only if NO passage contains anything about the question, answer exactly '{none}' and then say in one sentence what the passages cover instead. "
        + "A partial answer with citations is always better than this escape sentence.\n\n"
        + f"QUESTION: {question}" + (f"\n(standalone form: {rewritten})" if rewritten else "")
    )
    text = client.chat(cfg.gen_model, [{"role": "system", "content": _system(cfg)}, {"role": "user", "content": prompt + __import__("meinkorpus.core.i18n", fromlist=["ai_reminder"]).ai_reminder(getattr(cfg, "language", "en"))}],
                       num_ctx=min(cfg.num_ctx, 8192), temperature=cfg.temperature, on_token=on_token)
    return Result(text, chunks, task="ask", scope=question, rewritten=rewritten, sentences=_check(db, client, cfg, text, chunks))


# ------------------------------------------------------------- claim check
def claim_check(db: Database, client: OllamaClient, cfg: AIConfig, claim: str, paper_ids: list[int],
                on_token: Callable[[str], None] | None = None, progress=None) -> Result:
    for pid in paper_ids:
        library.ensure_text(db, pid)
    index.ensure_indexed(db, client, paper_ids, cfg.embed_model, cfg.chunk_tokens, progress)
    many = len(paper_ids) > 4
    chunks = index.search(db, client, search_query(client, cfg, claim), cfg.embed_model, paper_ids,
                          top_k=min(4 * len(paper_ids), 14), per_paper_cap=2 if many else 4, anchors=not many)
    if not chunks:
        return Result("No indexed text available.", task="claim")
    shown = list(dict.fromkeys(c.paper_id for c in chunks))            # only papers that have a relevant passage
    keys = ", ".join(f"@{db.get_paper(p).bibkey}" for p in shown)
    prompt = (
        f"Claim: \"{claim}\"\n\nFor EACH of these papers ({keys}) decide, from the passages only, whether it "
        "SUPPORTS, CONTRADICTS, PARTIALLY SUPPORTS or DOES NOT ADDRESS the claim. Output one block per paper:\n"
        "### @bibkey — VERDICT\nWarrant: one or two sentences explaining why, each ending with [@bibkey, p. N].\n\n"
        + _passages(chunks, db, True)
    )
    text = client.chat(cfg.gen_model, [{"role": "system", "content": _system(cfg)}, {"role": "user", "content": prompt + __import__("meinkorpus.core.i18n", fromlist=["ai_reminder"]).ai_reminder(getattr(cfg, "language", "en"))}],
                       num_ctx=min(cfg.num_ctx, 12288), temperature=0.1, on_token=on_token)
    return Result(text, chunks, task="claim", scope=claim)


# ---------------------------------------------------------- questions
def suggest_questions(db: Database, client: OllamaClient, cfg: AIConfig, paper: Paper, n: int = 5,
                      on_token: Callable[[str], None] | None = None) -> Result:
    library.ensure_text(db, paper.id)
    pages = db.text_of(paper.id)
    if not pages:
        return Result("No extractable text.", task="questions")
    sel = _full_text_budget(pages, min(cfg.num_ctx, 12288))
    body = "\n\n".join(f"=== PAGE {i + 1} ===\n{t}" for i, t in sel)
    prompt = (
        f"Write {n} self-test questions a doctoral student should be able to answer after reading this paper "
        "(research question, method, key result with numbers, limitation, implication). Format strictly:\n"
        "Q: <question>\nA: <short answer> [p. N]\n\n" + body
    )
    text = client.chat(cfg.gen_model, [{"role": "system", "content": _system(cfg)}, {"role": "user", "content": prompt + __import__("meinkorpus.core.i18n", fromlist=["ai_reminder"]).ai_reminder(getattr(cfg, "language", "en"))}],
                       num_ctx=cfg.num_ctx, temperature=0.3, on_token=on_token)
    return Result(text, [Chunk(0, paper.id, i, t) for i, t in sel], task="questions", scope=paper.title)


def parse_questions(text: str) -> list[tuple[str, str]]:
    out = []
    for q, a in re.findall(r"Q:\s*(.+?)\s*\nA:\s*(.+?)(?=\n\s*Q:|\Z)", text, re.S):
        out.append((q.strip(), a.strip()))
    return out


# ------------------------------------------------------------- review screening
def screen(db: Database, client: OllamaClient, cfg: AIConfig, paper: Paper, question: str, inclusion: list[str],
           exclusion: list[str], on_token: Callable[[str], None] | None = None) -> Result:
    """Suggest include / exclude / unsure for title + abstract against the review's criteria. A suggestion only."""
    abstract = paper.abstract or ""
    if not abstract.strip() and db.has_text(paper.id):
        abstract = " ".join(db.text_of(paper.id)[:1])[:3000]
    crit = "\n".join(f"- {c}" for c in inclusion) or "- (none given)"
    excl = "\n".join(f"- {c}" for c in exclusion) or "- (none given)"
    prompt = (
        f"Review question: {question or '(not given)'}\n\nInclusion criteria:\n{crit}\n\nExclusion reasons:\n{excl}\n\n"
        f"Record:\nTitle: {paper.title}\nYear: {paper.year or 'n.d.'}\nAbstract: {abstract or '(no abstract available)'}\n\n"
        "Decide from title and abstract ONLY whether this record should pass title/abstract screening. "
        "Answer in exactly this format:\nVERDICT: include | exclude | unsure\nREASON: one sentence; if exclude, name the matching exclusion reason verbatim.\n"
        "Be conservative: when the abstract does not show that a criterion is violated, answer unsure, not exclude."
    )
    text = client.chat(cfg.gen_model, [{"role": "system", "content": "You screen records for a systematic review. Output only the two lines asked for."},
                                        {"role": "user", "content": prompt + __import__("meinkorpus.core.i18n", fromlist=["ai_reminder"]).ai_reminder(getattr(cfg, "language", "en"))}], num_ctx=4096, temperature=0.0, on_token=on_token)
    return Result(text, [], task="screen", scope=paper.title[:60])


def parse_screen(text: str) -> tuple[str, str]:
    import re as _re
    t = _re.sub(r"<think>.*?</think>", "", text, flags=_re.S)
    v = _re.search(r"VERDICT:\s*(include|exclude|unsure)", t, _re.I)
    r = _re.search(r"REASON:\s*(.+)", t)
    return (v.group(1).lower() if v else "unsure"), (r.group(1).strip() if r else t.strip()[:300])
