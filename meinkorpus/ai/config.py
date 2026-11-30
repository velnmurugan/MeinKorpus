"""AI settings stored in the MeinKorpus settings table. Off by default."""
from __future__ import annotations

from dataclasses import dataclass

from meinkorpus.core.db import Database

# Model presets for an 8 GB GPU. (name, approx VRAM GB, note)
GEN_PRESETS = [
    ("qwen3:8b", 5.2, "Default — safe on any 8 GB card, strong multilingual (EN/DE)"),
    ("qwen3.5:9b", 6.2, "Newer, better; tight on 8 GB at long context"),
    ("llama3.1:8b", 4.7, "Fallback, English-centric"),
    ("qwen3:4b", 2.6, "Small/fast — for 4–6 GB cards or very long contexts"),
]
EMBED_PRESETS = [
    ("bge-m3", 1.2, "Default — multilingual (German + English), 8k context"),
    ("qwen3-embedding:0.6b", 1.5, "Strong multilingual alternative"),
    ("nomic-embed-text", 0.3, "Smallest, English-leaning"),
]


@dataclass
class AIConfig:
    enabled: bool = False
    host: str = "127.0.0.1"
    port: int = 11434
    gen_model: str = GEN_PRESETS[0][0]
    embed_model: str = EMBED_PRESETS[0][0]
    num_ctx: int = 16384
    temperature: float = 0.2
    chunk_tokens: int = 350
    top_k: int = 6
    language: str = "en"       # answer language: en | de (interface language setting)
    profile: str = ""          # a few words about the reader / project, added to the system prompt (max 400 chars)

    @classmethod
    def load(cls, db: Database) -> "AIConfig":
        c = cls()
        c.enabled = db.get_setting("ai_enabled", "0") == "1"
        c.host = db.get_setting("ai_host", c.host)
        c.port = int(db.get_setting("ai_port", str(c.port)))
        c.gen_model = db.get_setting("ai_gen_model", c.gen_model)
        c.embed_model = db.get_setting("ai_embed_model", c.embed_model)
        c.num_ctx = int(db.get_setting("ai_num_ctx", str(c.num_ctx)))
        c.temperature = float(db.get_setting("ai_temperature", str(c.temperature)))
        c.top_k = int(db.get_setting("ai_top_k", str(c.top_k)))
        c.profile = (db.get_setting("ai_profile", "") or "")[:400]
        c.language = db.get_setting("language", "en") or "en"
        return c

    def save(self, db: Database) -> None:
        db.set_setting("ai_enabled", "1" if self.enabled else "0")
        db.set_setting("ai_host", self.host)
        db.set_setting("ai_port", str(self.port))
        db.set_setting("ai_gen_model", self.gen_model)
        db.set_setting("ai_embed_model", self.embed_model)
        db.set_setting("ai_num_ctx", str(self.num_ctx))
        db.set_setting("ai_temperature", str(self.temperature))
        db.set_setting("ai_top_k", str(self.top_k))
        db.set_setting("ai_profile", (self.profile or "").strip()[:400])
