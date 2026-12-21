"""Small helpers shared by both model providers: talking to a local Ollama
server, and getting a Pydantic-validated answer from either provider."""

from __future__ import annotations

import json
import os
import urllib.error
import urllib.request
from typing import TypeVar

from pydantic import BaseModel

T = TypeVar("T", bound=BaseModel)

DEFAULT_MODELS = {"claude": "claude-opus-5-5", "ollama": "qwen2.5vl:3b"}
OLLAMA_URL = os.environ.get("OLLAMA_HOST", "http://localhost:11434").rstrip("/")
if not OLLAMA_URL.startswith("http"):
    OLLAMA_URL = "http://" + OLLAMA_URL


class OllamaError(RuntimeError):
    pass


def ollama_chat(model: str, messages: list[dict], schema: dict | None = None, num_ctx: int = 16384,
                temperature: float = 0.4, timeout: int = 900) -> dict:
    """POST /api/chat (non-streaming). `schema` constrains the reply to JSON
    matching that JSON schema (Ollama structured outputs)."""
    body = {"model": model, "messages": messages, "stream": False, "keep_alive": "15m",
            "options": {"num_ctx": num_ctx, "temperature": temperature}}
    if schema is not None:
        body["format"] = schema
    req = urllib.request.Request(f"{OLLAMA_URL}/api/chat", data=json.dumps(body).encode(),
                                 headers={"content-type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read())
    except urllib.error.HTTPError as e:
        detail = e.read().decode(errors="replace")[:300]
        if e.code == 404:
            raise OllamaError(f"Ollama does not have the model '{model}'. Run: ollama pull {model}") from None
        raise OllamaError(f"Ollama error {e.code}: {detail}") from None
    except urllib.error.URLError:
        raise OllamaError(f"Ollama is not running at {OLLAMA_URL}. Start the Ollama app (or run: ollama serve).") from None


def check_ollama(model: str) -> None:
    """Fails early, with a helpful message, before any browser opens."""
    try:
        with urllib.request.urlopen(f"{OLLAMA_URL}/api/tags", timeout=5) as resp:
            names = {m["name"] for m in json.loads(resp.read()).get("models", [])}
    except urllib.error.URLError:
        raise OllamaError(f"Ollama is not running at {OLLAMA_URL}. Start the Ollama app (or run: ollama serve).") from None
    if model not in names and f"{model}:latest" not in names:
        raise OllamaError(f"Ollama does not have the model '{model}'. Run: ollama pull {model}")


def structured(provider: str, model: str, prompt: str, schema: type[T], client=None) -> T:
    """One prompt in, one validated Pydantic object out."""
    if provider == "claude":
        resp = client.messages.parse(
            model=model, max_tokens=16000, output_config={"effort": "high"},
            messages=[{"role": "user", "content": prompt}], output_format=schema)
        if resp.parsed_output is None:
            raise RuntimeError(f"No structured result (stop reason: {resp.stop_reason}).")
        return resp.parsed_output
    data = ollama_chat(model, [{"role": "user", "content": prompt}], schema=schema.model_json_schema(),
                       num_ctx=32768, temperature=0.2)
    return schema.model_validate_json(data["message"]["content"])
