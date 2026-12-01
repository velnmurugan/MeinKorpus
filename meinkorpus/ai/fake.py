"""Deterministic offline stand-in for OllamaClient — used by tests and by the '--demo-ai' flag."""
from __future__ import annotations

import hashlib
import json
import re

import numpy as np


class FakeClient:
    def __init__(self, *_a, **_k):
        self.calls: list[dict] = []

    def is_up(self):
        return True

    def models(self):
        return ["qwen3:8b", "bge-m3"]

    def has_model(self, name):
        return True

    def pull(self, name, progress=None):
        if progress:
            progress("done", 1, 1)

    def unload(self, model):
        pass

    def ps(self):
        return []

    def embed(self, model, texts, keep_alive=None):
        out = []
        for t in texts:
            v = np.zeros(64, dtype=np.float32)
            for w in re.findall(r"[a-z0-9]{3,}", t.lower()):
                h = int(hashlib.md5(w.encode()).hexdigest(), 16)
                v[h % 64] += 1.0
            out.append(v.tolist())
        return out

    def chat(self, model, messages, *, on_token=None, **kw):
        prompt = messages[-1]["content"]
        self.calls.append({"model": model, "prompt": prompt})
        # echo the first passage with its citation so verification has something to match
        m = re.search(r"PASSAGE (\[[^\]]+\])\n(.+?)(?:\n\n|\Z)", prompt, re.S)
        if "For EACH passage output exactly one line" in prompt:
            first = re.search(r"PASSAGE 1:\n(.+?)(?:\n\n|\Z)", prompt, re.S)
            sent = (first.group(1).split(". ")[0] if first else "").strip()
            text = f'1 | SUPPORTS | same statement | "{sent}"\n2 | NO | unrelated | -'
        elif "Translate this passage from a research paper" in prompt:
            text = "ÜBERSETZUNG: " + prompt.split("PASSAGE:\n", 1)[-1][:200]
        elif "PASSAGE:\n" in prompt and ("Rewrite this passage in plain language" in prompt or "Explain what this passage says" in prompt):
            text = "This passage says that " + prompt.split("PASSAGE:\n", 1)[-1].split("\n\nWICHTIG")[0][:120]
        elif "Write ONE paragraph of 4–7 sentences" in prompt:
            cites = re.findall(r"cite as (\[@[^\]]+\])", prompt)
            text = " ".join(f"Source {i + 1} reports a finding {c}." for i, c in enumerate(cites[:3])) + " An invented source agrees [@nobody2020, p. 1]."
        elif "EXISTING TAGS:" in prompt:
            tags = json.loads(re.search(r"EXISTING TAGS: (\[.*?\])\n", prompt, re.S).group(1))
            text = json.dumps({"tags": tags[:2] + ["invented-tag"]})
        elif "give the term it defines or is mainly about" in prompt:
            out = {}
            for mm in re.finditer(r"^\[(\d+)\] (.+)$", prompt, re.M):
                out[mm.group(1)] = " ".join(mm.group(2).split()[:2]).lower().strip(".,")
            text = json.dumps(out)
        elif "Extract these items from the paper text" in prompt:
            names = re.findall(r"^- (.+)$", prompt.split("paper text below:")[1].split("Reply with")[0], re.M)
            text = "{" + ", ".join('"%s": {"text": "Value from the paper.", "page": 1}' % n for n in names[:3]) + "}"
        elif "PAPER A\n" in prompt and "PAPER B\n" in prompt:
            text = "## Research question\n- A: not stated\n- B: not stated\n## Where they differ\n- A uses a benchmark, B a classroom study"
        elif "READING LOG:" in prompt:
            text = "I read two papers this week. I noted the main findings. Next I will compare the methods."
        elif "Fill this reading form" in prompt:
            names = re.findall(r"^- (.+)$", prompt.split("Fields:")[1].split("Reply with")[0], re.M)
            text = "{" + ", ".join('"%s": {"text": "Stated in the paper.", "page": 1}' % n for n in names[:3]) + "}"
        elif "list the limitations and the future-work" in prompt:
            pg = re.search(r"PASSAGE \[p\. (\d+)\]", prompt)
            text = f"- L | Small sample from one course | p. {pg.group(1) if pg else 1}\n- F | Replicate with other populations | p. {pg.group(1) if pg else 1}"
        elif "Group them into 4–8 themes" in prompt:
            n = len(re.findall(r"^\d+\. ", prompt, re.M))
            text = "THEME: Generalisability | " + ", ".join(str(i + 1) for i in range(n))
        elif "Decide the paper's position on the claim" in prompt:
            first = re.search(r"PASSAGE 1:\n(.+?)(?:\n\n|\Z)", prompt, re.S)
            sent = (first.group(1).split(". ")[0] if first else "").strip()
            text = f'VERDICT: SUPPORTS\nPASSAGE: 1\nWHY: It reports this.\nQUOTE: "{sent}"'
        elif "Translate the user's text into English" in str(messages[0].get("content", "")):
            text = prompt
        elif "Extract its bibliographic details" in prompt:
            import re as _re
            page = prompt.split("FIRST PAGE:\n", 1)[-1]
            lines = [l.strip() for l in page.splitlines() if l.strip()]
            text = '{"title": "%s", "authors": [], "year": null, "venue": ""}' % (lines[0].replace('"', "") if lines else "")
        elif "VERDICT: include | exclude | unsure" in prompt:
            text = "VERDICT: include\nREASON: The abstract reports an empirical study on the topic."
        elif "self-test questions" in prompt:
            text = "Q: What is the main finding?\nA: The main finding is X [p. 1]\n\nQ: Which method?\nA: A survey [p. 2]\n"
        elif m:
            first = m.group(2).split(". ")[0]
            text = f"{first} {m.group(1)}. This sentence is invented and has no citation."
        else:
            text = "## Finding / claim\n- The study reports an effect [p. 1]\n## Method / data\n- Survey of students [p. 1]\n"
        if on_token:
            for tok in text.split(" "):
                on_token(tok + " ")
        return text
