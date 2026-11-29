"""Setup helpers: is Ollama installed/running, start it, pull the models, estimate VRAM."""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time

from meinkorpus.ai.config import AIConfig, EMBED_PRESETS, GEN_PRESETS
from meinkorpus.ai.ollama import OllamaClient


def ollama_binary() -> str | None:
    p = shutil.which("ollama")
    if p:
        return p
    if sys.platform.startswith("win"):
        for cand in (os.path.expandvars(r"%LOCALAPPDATA%\Programs\Ollama\ollama.exe"),
                     os.path.expandvars(r"%ProgramFiles%\Ollama\ollama.exe")):
            if os.path.exists(cand):
                return cand
    return None


def try_start(cfg: AIConfig, wait: float = 15.0) -> bool:
    """Start `ollama serve` in the background if it is installed but not running."""
    client = OllamaClient(cfg.host, cfg.port)
    if client.is_up():
        return True
    binary = ollama_binary()
    if not binary:
        return False
    kwargs = {}
    if sys.platform.startswith("win"):
        kwargs["creationflags"] = 0x00000008 | 0x00000200  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP
    try:
        subprocess.Popen([binary, "serve"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, **kwargs)
    except OSError:
        return False
    t0 = time.time()
    while time.time() - t0 < wait:
        if client.is_up():
            return True
        time.sleep(0.5)
    return False


def missing_models(cfg: AIConfig) -> list[str]:
    client = OllamaClient(cfg.host, cfg.port)
    have = client.models()
    out = []
    for m in (cfg.gen_model, cfg.embed_model):
        if not any(h == m or h == f"{m}:latest" or (":" not in m and h.split(":")[0] == m) for h in have):
            out.append(m)
    return out


def vram_estimate(cfg: AIConfig) -> str:
    g = next((v for n, v, _ in GEN_PRESETS if n == cfg.gen_model), 5.5)
    e = next((v for n, v, _ in EMBED_PRESETS if n == cfg.embed_model), 1.2)
    kv = cfg.num_ctx / 16384 * 1.3
    return (f"~{g:.1f} GB model + ~{kv:.1f} GB context ({cfg.num_ctx} tokens) while generating; "
            f"~{e:.1f} GB embedder while indexing (models are swapped, not held together).")


def install_hint() -> str:
    if sys.platform.startswith("win"):
        return ("Ollama is not installed. Run run.bat again (it installs Ollama via winget), or install from "
                "https://ollama.com/download and restart MeinKorpus.")
    if sys.platform == "darwin":
        return "Install Ollama: brew install ollama  (or https://ollama.com/download), then run `ollama serve`."
    return "Install Ollama: curl -fsSL https://ollama.com/install.sh | sh  — then run `ollama serve`."
