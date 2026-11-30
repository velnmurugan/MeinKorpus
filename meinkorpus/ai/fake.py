"""Deterministic offline stand-in for OllamaClient — used by tests and by the '--demo-ai' flag."""
from __future__ import annotations

import hashlib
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
        if "Extract its bibliographic details" in prompt:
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
