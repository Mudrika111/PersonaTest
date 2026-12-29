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


# Models that can "think" before answering -> whether they should. Filled in by check_ollama; other models are not listed.
THINK: dict[str, bool] = {}


class OllamaError(RuntimeError):
    pass


def ollama_chat(model: str, messages: list[dict], schema: dict | None = None, num_ctx: int = 16384,
                temperature: float = 0.4, timeout: int = 900, max_tokens: int = 4096) -> dict:
    """POST /api/chat (non-streaming). `schema` constrains the reply to JSON
    matching that JSON schema (Ollama structured outputs)."""
    body = {"model": model, "messages": messages, "stream": False, "keep_alive": "15m",
            "options": {"num_ctx": num_ctx, "temperature": temperature,
                        # Without a cap, a model stuck in a repetition fills the whole context before it stops.
                        "num_predict": 8192 if THINK.get(model) else max_tokens}}
    if model in THINK:
        body["think"] = THINK[model]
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


def check_ollama(model: str, think: bool = False) -> None:
    """Fails early, with a helpful message, before any browser opens. Also finds out whether the
    model can think, and records whether it should."""
    try:
        with urllib.request.urlopen(f"{OLLAMA_URL}/api/tags", timeout=5) as resp:
            names = {m["name"] for m in json.loads(resp.read()).get("models", [])}
    except urllib.error.URLError:
        raise OllamaError(f"Ollama is not running at {OLLAMA_URL}. Start the Ollama app (or run: ollama serve).") from None
    if model not in names and f"{model}:latest" not in names:
        raise OllamaError(f"Ollama does not have the model '{model}'. Run: ollama pull {model}")
    req = urllib.request.Request(f"{OLLAMA_URL}/api/show", data=json.dumps({"model": model}).encode(),
                                 headers={"content-type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        can_think = "thinking" in (json.loads(resp.read()).get("capabilities") or [])
    if can_think:
        THINK[model] = think
    elif think:
        raise OllamaError(f"The model '{model}' cannot think. Leave out --think.")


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
                       num_ctx=32768, temperature=0.2, max_tokens=8192)
    return schema.model_validate_json(data["message"]["content"])
