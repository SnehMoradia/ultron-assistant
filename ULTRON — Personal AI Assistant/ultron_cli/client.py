"""Streaming Ollama /api/chat client for ULTRON."""

from __future__ import annotations

import json
from typing import Callable

import requests


def check_ollama_ready(host: str, model: str) -> tuple[bool, str]:
    """Verify Ollama server is reachable and the target model is present."""
    base = host.rstrip("/")
    try:
        resp = requests.get(f"{base}/api/tags", timeout=5)
        resp.raise_for_status()
        models = resp.json().get("models") or []
        names = {m.get("name", "") for m in models}
        short_names = {name.split(":")[0] for name in names}
        if model in names or model in short_names:
            return True, ""
        return (
            False,
            f"Model '{model}' not found in Ollama. Run `ollama create {model} -f Modelfile` first.",
        )
    except requests.RequestException as exc:
        return False, f"Cannot reach Ollama at {base} ({exc}). Start Ollama first."


def stream_chat(
    host: str,
    model: str,
    messages: list[dict[str, str]],
    on_token: Callable[[str], None] | None = None,
    on_first_token: Callable[[], None] | None = None,
    timeout: int = 180,
) -> str:
    """Send a chat request to Ollama with streaming enabled and return full reply."""
    url = f"{host.rstrip('/')}/api/chat"
    payload = {
        "model": model,
        "messages": messages,
        "stream": True,
    }
    full_chunks: list[str] = []
    first_seen = False

    with requests.post(url, json=payload, stream=True, timeout=timeout) as resp:
        resp.raise_for_status()
        for raw_line in resp.iter_lines(decode_unicode=True):
            if not raw_line:
                continue
            try:
                event = json.loads(raw_line)
            except json.JSONDecodeError:
                continue
            if event.get("error"):
                raise RuntimeError(str(event["error"]))
            msg = event.get("message") or {}
            token = msg.get("content", "")
            if token:
                if not first_seen:
                    first_seen = True
                    if on_first_token:
                        on_first_token()
                full_chunks.append(token)
                if on_token:
                    on_token(token)
            if event.get("done"):
                break

    return "".join(full_chunks).strip()
