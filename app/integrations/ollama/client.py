"""Ollama client for embeddings (and generation, used later by retrieval)."""

from __future__ import annotations

from functools import lru_cache

import httpx

from app.core.config import settings


class OllamaClient:
    def __init__(self) -> None:
        self._base_url = settings.ollama_base_url.rstrip("/")
        self._timeout = settings.ollama_request_timeout

    def embed(self, texts: list[str], model: str | None = None) -> list[list[float]]:
        """Return one embedding vector per input text via /api/embed (batch)."""
        if not texts:
            return []
        model = model or settings.ollama_embedding_model
        with httpx.Client(timeout=self._timeout) as client:
            resp = client.post(
                f"{self._base_url}/api/embed",
                json={"model": model, "input": texts},
            )
            resp.raise_for_status()
            data = resp.json()
        return data["embeddings"]

    def generate(self, prompt: str, model: str | None = None, **options: object) -> str:
        model = model or settings.ollama_generation_model
        with httpx.Client(timeout=self._timeout) as client:
            resp = client.post(
                f"{self._base_url}/api/generate",
                json={"model": model, "prompt": prompt, "stream": False, "options": options},
            )
            resp.raise_for_status()
            return resp.json().get("response", "")


@lru_cache
def get_ollama() -> OllamaClient:
    return OllamaClient()
