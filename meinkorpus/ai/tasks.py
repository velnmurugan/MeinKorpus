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
    "Never invent facts, numbers, authors or citations. If the passages do not answer the question, say so plainly. "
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
    facets = "\n".join(f"## {label}" for _k, (label, _c, _f) in FACETS.items())
    prompt = (
        f"Paper: {paper.title} ({paper.authors}, {paper.year or 'n.d.'}).\n"
        f"Read the paper text below and write a structured summary with exactly these five sections:\n{facets}\n\n"
        "Rules: 2–5 bullet points per section; each bullet ends with its page citation in the form [p. N]; "
        "quote numbers exactly as in the text and include the effect sizes and agreement statistics the paper reports; "
        "for 'Relevant to me / quote' copy 2–3 sentences VERBATIM from the text in quotation marks — do not assemble or paraphrase, "
        "and cite the page the sentence is on. "
        + ("NOTE: only the first pages fit; say so in one line at the end.\n" if truncated else "")
        + f"\n{body}"
    )
    text = client.chat(cfg.gen_model, [{"role": "system", "content": SYSTEM}, {"role": "user", "content": prompt}],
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
    chunks = index.search(db, client, retrieval_q, cfg.embed_model, paper_ids, top_k=cfg.top_k * (2 if multi else 1),
                          per_paper_cap=3 if multi else None)
    if not chunks:
        return Result("No text could be indexed for the selected paper(s) — reference-only records or scanned PDFs without a text layer.", task="ask")
    cite = "[@bibkey, p. N] exactly as given in the passage header" if multi else "[p. N]"
    none = "The selected papers do not address this." if multi else "The paper does not address this."
    prompt = (
        chatmod.history_block(history)
        + f"Question: {question}" + (f" (i.e. {rewritten})" if rewritten else "")
        + f"\n\nAnswer using ONLY the passages below. End every sentence with its citation {cite}. "
        + ("If different papers disagree, say so explicitly. " if multi else "")
        + f"FIRST sentence: a direct verdict — the answer, or exactly '{none}' when the passages do not contain it; only afterwards add what the paper does report instead. "
        "Do not reinterpret a measured outcome as a different construct (e.g. engagement is not learning gain). "
        "When a cited sentence contains several statistics (percentages, kappa, chi-square, effect sizes, n), report all of them.\n\n"
        + _passages(chunks, db, multi)
    )
    text = client.chat(cfg.gen_model, [{"role": "system", "content": SYSTEM}, {"role": "user", "content": prompt}],
                       num_ctx=min(cfg.num_ctx, 8192), temperature=cfg.temperature, on_token=on_token)
    return Result(text, chunks, task="ask", scope=question, rewritten=rewritten)


# ------------------------------------------------------------- claim check
def claim_check(db: Database, client: OllamaClient, cfg: AIConfig, claim: str, paper_ids: list[int],
                on_token: Callable[[str], None] | None = None, progress=None) -> Result:
    for pid in paper_ids:
        library.ensure_text(db, pid)
    index.ensure_indexed(db, client, paper_ids, cfg.embed_model, cfg.chunk_tokens, progress)
    chunks = index.search(db, client, claim, cfg.embed_model, paper_ids, top_k=4 * len(paper_ids), per_paper_cap=4)
    if not chunks:
        return Result("No indexed text available.", task="claim")
    keys = ", ".join(f"@{db.get_paper(p).bibkey}" for p in paper_ids)
    prompt = (
        f"Claim: \"{claim}\"\n\nFor EACH of these papers ({keys}) decide, from the passages only, whether it "
        "SUPPORTS, CONTRADICTS, PARTIALLY SUPPORTS or DOES NOT ADDRESS the claim. Output one block per paper:\n"
        "### @bibkey — VERDICT\nWarrant: one or two sentences explaining why, each ending with [@bibkey, p. N].\n\n"
        + _passages(chunks, db, True)
    )
    text = client.chat(cfg.gen_model, [{"role": "system", "content": SYSTEM}, {"role": "user", "content": prompt}],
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
    text = client.chat(cfg.gen_model, [{"role": "system", "content": SYSTEM}, {"role": "user", "content": prompt}],
                       num_ctx=cfg.num_ctx, temperature=0.3, on_token=on_token)
    return Result(text, [Chunk(0, paper.id, i, t) for i, t in sel], task="questions", scope=paper.title)


def parse_questions(text: str) -> list[tuple[str, str]]:
    out = []
    for q, a in re.findall(r"Q:\s*(.+?)\s*\nA:\s*(.+?)(?=\n\s*Q:|\Z)", text, re.S):
        out.append((q.strip(), a.strip()))
    return out
