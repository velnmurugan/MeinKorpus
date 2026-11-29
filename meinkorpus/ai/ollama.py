"""Loopback-only Ollama client.

This is the ONLY module in MeinKorpus that opens a network socket, and it refuses any host that
is not the local machine. All data stays on this computer; Ollama runs the model on the local GPU.
"""
from __future__ import annotations

import http.client
import ipaddress
import json
from dataclasses import dataclass
from typing import Callable, Iterator

ALLOWED_HOSTS = {"127.0.0.1", "localhost", "::1"}
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 11434


class AIError(RuntimeError):
    pass


def _check_host(host: str) -> str:
    h = host.strip().lower()
    if h in ALLOWED_HOSTS:
        return h
    try:
        if ipaddress.ip_address(h).is_loopback:
            return h
    except ValueError:
        pass
    raise AIError(f"Refusing non-local AI host '{host}'. MeinKorpus only talks to Ollama on this machine.")


@dataclass
class OllamaClient:
    host: str = DEFAULT_HOST
    port: int = DEFAULT_PORT
    timeout: float = 600.0

    def __post_init__(self):
        self.host = _check_host(self.host)

    # ----------------------------------------------------------------- http
    def _conn(self) -> http.client.HTTPConnection:
        return http.client.HTTPConnection(self.host, self.port, timeout=self.timeout)

    def _post(self, path: str, body: dict) -> dict:
        c = self._conn()
        try:
            c.request("POST", path, body=json.dumps(body), headers={"Content-Type": "application/json"})
            r = c.getresponse()
            data = r.read()
            if r.status >= 400:
                raise AIError(f"Ollama {path} failed ({r.status}): {data[:300].decode(errors='replace')}")
            return json.loads(data) if data else {}
        except (ConnectionError, OSError) as e:
            raise AIError(f"Cannot reach Ollama at {self.host}:{self.port} — is it running? ({e})") from e
        finally:
            c.close()

    def _stream(self, path: str, body: dict) -> Iterator[dict]:
        c = self._conn()
        try:
            c.request("POST", path, body=json.dumps(body), headers={"Content-Type": "application/json"})
            r = c.getresponse()
            if r.status >= 400:
                raise AIError(f"Ollama {path} failed ({r.status}): {r.read()[:300].decode(errors='replace')}")
            for line in r:
                line = line.strip()
                if line:
                    yield json.loads(line)
        except (ConnectionError, OSError) as e:
            raise AIError(f"Cannot reach Ollama at {self.host}:{self.port} — is it running? ({e})") from e
        finally:
            c.close()

    # ------------------------------------------------------------------ api
    def is_up(self) -> bool:
        try:
            c = self._conn()
            c.request("GET", "/api/tags")
            r = c.getresponse()
            r.read()
            c.close()
            return r.status == 200
        except OSError:
            return False

    def models(self) -> list[str]:
        c = self._conn()
        try:
            c.request("GET", "/api/tags")
            r = c.getresponse()
            data = json.loads(r.read() or b"{}")
            return [m["name"] for m in data.get("models", [])]
        except OSError as e:
            raise AIError(f"Cannot reach Ollama ({e})") from e
        finally:
            c.close()

    def has_model(self, name: str) -> bool:
        names = self.models()
        return name in names or f"{name}:latest" in names or any(n.split(":")[0] == name.split(":")[0] and name.endswith(":latest") for n in names)

    def pull(self, name: str, progress: Callable[[str, int, int], None] | None = None) -> None:
        """Download a model through Ollama (needs internet once). progress(status, completed, total)."""
        for ev in self._stream("/api/pull", {"name": name, "stream": True}):
            if progress:
                progress(ev.get("status", ""), int(ev.get("completed", 0) or 0), int(ev.get("total", 0) or 0))
            if ev.get("error"):
                raise AIError(ev["error"])

    def unload(self, model: str) -> None:
        try:
            self._post("/api/generate", {"model": model, "keep_alive": 0})
        except AIError:
            pass

    def embed(self, model: str, texts: list[str], keep_alive: str | int = "5m") -> list[list[float]]:
        out: list[list[float]] = []
        for i in range(0, len(texts), 32):
            batch = texts[i:i + 32]
            r = self._post("/api/embed", {"model": model, "input": batch, "keep_alive": keep_alive})
            out.extend(r.get("embeddings", []))
        return out

    def chat(self, model: str, messages: list[dict], *, num_ctx: int = 16384, temperature: float = 0.2,
             think: bool = False, keep_alive: str | int = "10m", on_token: Callable[[str], None] | None = None) -> str:
        body = {
            "model": model, "messages": messages, "stream": True, "keep_alive": keep_alive,
            "options": {"num_ctx": num_ctx, "temperature": temperature, "num_predict": 2048},
        }
        if not think:
            body["think"] = False
        parts: list[str] = []
        for ev in self._stream("/api/chat", body):
            tok = ev.get("message", {}).get("content", "")
            if tok:
                parts.append(tok)
                if on_token:
                    on_token(tok)
            if ev.get("error"):
                raise AIError(ev["error"])
            if ev.get("done"):
                break
        return "".join(parts)

    def ps(self) -> list[dict]:
        c = self._conn()
        try:
            c.request("GET", "/api/ps")
            r = c.getresponse()
            return json.loads(r.read() or b"{}").get("models", [])
        except OSError:
            return []
        finally:
            c.close()
