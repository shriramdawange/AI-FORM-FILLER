"""Model access: local Ollama (Qwen3:4B + BGE-M3) first, optional cloud fallback.

Every function degrades to None / local fallback instead of raising, so the
agent keeps working (rules + local embeddings) when Ollama is not running.
"""
import hashlib
import math
import re

import httpx

import config

EMBED_NOT_CHAT = ("bge-m3", "embedding", "embed")


def hash_embed(text: str, dims: int = config.EMBED_DIMS) -> list[float]:
    """Deterministic offline embedding (token hashing). Only used when BGE-M3
    is unavailable; clearly labelled 'hash-fallback' so vectors from different
    providers are never mixed in search."""
    vec = [0.0] * dims
    for tok in re.findall(r"[a-z0-9']+", text.lower()):
        h = hashlib.md5(tok.encode()).digest()
        idx = int.from_bytes(h[:4], "little") % dims
        vec[idx] += 1.0 if h[4] % 2 == 0 else -0.7
        # character trigrams give partial fuzzy matching offline
        padded = f"#{tok}#"
        for i in range(len(padded) - 2):
            gi = int.from_bytes(hashlib.md5(padded[i:i + 3].encode()).digest()[:4], "little") % dims
            vec[gi] += 0.3
    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [v / norm for v in vec]


def cosine(a: list[float], b: list[float]) -> float:
    if not a or not b or len(a) != len(b):
        return 0.0
    dot = sum(x * y for x, y in zip(a, b))
    na = math.sqrt(sum(x * x for x in a)) or 1.0
    nb = math.sqrt(sum(x * x for x in b)) or 1.0
    return dot / (na * nb)


class Llm:
    def __init__(self) -> None:
        self._model: str | None = None
        self._model_checked = False

    # -- local model discovery -------------------------------------------------
    def pick_model(self) -> str | None:
        if self._model_checked:
            return self._model
        self._model_checked = True
        try:
            r = httpx.get(f"{config.LLM_BASE_URL}/api/tags", timeout=2.0)
            names = [m.get("name", "") for m in r.json().get("models", [])]
        except Exception:
            return None
        if config.LLM_MODEL and config.LLM_MODEL in names:
            self._model = config.LLM_MODEL
        elif "qwen3:4b" in names:
            self._model = "qwen3:4b"
        else:
            chat = [n for n in names if not any(k in n.lower() for k in EMBED_NOT_CHAT)]
            self._model = (
                next((n for n in chat if "qwen" in n.lower()), None)
                or (chat[0] if chat else None)
            )
        return self._model

    def status(self) -> dict:
        model = self.pick_model()
        local = model is not None
        cloud = bool(config.CLOUD_LLM_BASE_URL and config.CLOUD_LLM_API_KEY and config.CLOUD_LLM_MODEL)
        return {
            "local_model": model,
            "local_available": local,
            "cloud_configured": cloud,
            "embed_model": config.EMBED_MODEL,
            "active": "local" if local else ("cloud" if cloud else "offline-rules"),
        }

    def available(self) -> bool:
        return self.pick_model() is not None or bool(
            config.CLOUD_LLM_BASE_URL and config.CLOUD_LLM_API_KEY and config.CLOUD_LLM_MODEL
        )

    # -- chat -------------------------------------------------------------------
    def chat(self, system: str, user: str) -> str | None:
        model = self.pick_model()
        if model:
            try:
                r = httpx.post(
                    f"{config.LLM_BASE_URL}/api/chat",
                    timeout=120.0,
                    json={
                        "model": model,
                        "stream": False,
                        "think": False,
                        "options": {"temperature": 0.3, "num_ctx": 8192},
                        "messages": [
                            {"role": "system", "content": system},
                            {"role": "user", "content": user},
                        ],
                    },
                )
                text = (r.json().get("message") or {}).get("content", "").strip()
                if text:
                    return text
            except Exception:
                pass
        if config.CLOUD_LLM_BASE_URL and config.CLOUD_LLM_API_KEY and config.CLOUD_LLM_MODEL:
            try:
                r = httpx.post(
                    f"{config.CLOUD_LLM_BASE_URL}/chat/completions",
                    timeout=120.0,
                    headers={"Authorization": f"Bearer {config.CLOUD_LLM_API_KEY}"},
                    json={
                        "model": config.CLOUD_LLM_MODEL,
                        "temperature": 0.3,
                        "messages": [
                            {"role": "system", "content": system},
                            {"role": "user", "content": user},
                        ],
                    },
                )
                text = (r.json().get("choices") or [{}])[0].get("message", {}).get("content", "")
                return text.strip() or None
            except Exception:
                return None
        return None

    def chat_json(self, system: str, user: str) -> dict | None:
        """Ask for a JSON object; null on any failure (caller falls back to rules)."""
        import json

        text = self.chat(system + "\nReply with ONLY a JSON object, no markdown.", user)
        if not text:
            return None
        try:
            start, end = text.index("{"), text.rindex("}") + 1
            parsed = json.loads(text[start:end])
            return parsed if isinstance(parsed, dict) else None
        except Exception:
            return None

    # -- embeddings ---------------------------------------------------------------
    def embed(self, texts: list[str]) -> tuple[list[list[float]], str]:
        """Returns (vectors, provider). Provider is 'bge-m3' or 'hash-fallback'."""
        try:
            r = httpx.post(
                f"{config.LLM_BASE_URL}/api/embed",
                timeout=60.0,
                json={"model": config.EMBED_MODEL, "input": texts},
            )
            vecs = r.json().get("embeddings") or []
            if vecs and len(vecs[0]) == config.EMBED_DIMS:
                return vecs, config.EMBED_MODEL
        except Exception:
            pass
        return [hash_embed(t) for t in texts], "hash-fallback"
