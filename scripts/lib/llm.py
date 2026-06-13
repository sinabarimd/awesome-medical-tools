"""Minimal LLM client. Three backends, auto-detected by env:

  1. OpenRouter (preferred) — OPENROUTER_API_KEY set. OpenAI-format gateway,
     same provider routes to Anthropic. Production-ready for GitHub Actions.
  2. OpenClaw tunnel — USE_OPENCLAW=1. Dev-only, needs SSH tunnel to the
     project's server (port 18789).
  3. Anthropic direct — ANTHROPIC_API_KEY set. Native Messages API.

Default model: Claude Haiku 4.5 (cheap + fast + plenty smart for the
classifier tasks). Override with LLM_MODEL env var.

Why zero-dep urllib: the harness has no other external deps; keeps
GitHub Actions and local installs trivial.
"""

from __future__ import annotations

import json
import os
import sys
import urllib.request
import urllib.error
from typing import Any


ANTHROPIC_URL = "https://api.anthropic.com/v1/messages"
OPENROUTER_URL = "https://openrouter.ai/api/v1/chat/completions"

# Model IDs per backend.
DEFAULT_MODEL_ANTHROPIC = "claude-haiku-4-5-20251001"
DEFAULT_MODEL_OPENROUTER = "anthropic/claude-haiku-4.5"


def _post(url: str, headers: dict[str, str], body: dict[str, Any], timeout: int = 60) -> dict[str, Any]:
    req = urllib.request.Request(
        url,
        data=json.dumps(body).encode("utf-8"),
        headers={"Content-Type": "application/json", **headers},
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read())
    except urllib.error.HTTPError as e:
        body_txt = e.read().decode("utf-8", "replace")[:800]
        raise RuntimeError(f"LLM API {e.code}: {body_txt}") from e


def _extract_text(resp: dict[str, Any]) -> str:
    """Pull the assistant text out of an Anthropic-style or OpenAI-style response."""
    # Anthropic / OpenClaw: {"content": [{"type": "text", "text": "..."}]}
    text = ""
    for block in resp.get("content", []) or []:
        if isinstance(block, dict) and block.get("type") == "text":
            text += block.get("text", "")
    if text:
        return text
    # OpenRouter / OpenAI: {"choices": [{"message": {"content": "..."}}]}
    for choice in resp.get("choices", []) or []:
        msg = choice.get("message") or {}
        c = msg.get("content")
        if isinstance(c, str):
            return c
    return ""


def call_json(system: str, user: str, *, model: str | None = None, max_tokens: int = 1024) -> dict[str, Any]:
    """
    Send (system, user) to the LLM and parse a JSON object out of the response.
    The system prompt should instruct the model to respond ONLY with a JSON object.
    """
    openrouter_key = os.environ.get("OPENROUTER_API_KEY")
    use_openclaw = os.environ.get("USE_OPENCLAW") == "1"
    anthropic_key = os.environ.get("ANTHROPIC_API_KEY")

    if openrouter_key and not openrouter_key.startswith("sk-or-v1-YOUR"):
        model = model or os.environ.get("LLM_MODEL", DEFAULT_MODEL_OPENROUTER)
        resp = _post(
            OPENROUTER_URL,
            headers={
                "Authorization": f"Bearer {openrouter_key}",
                "HTTP-Referer": "https://github.com/sinabarimd/awesome-medical-tools",
                "X-Title": "awesome-medical-tools",
            },
            body={
                "model": model,
                "max_tokens": max_tokens,
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
            },
        )
    elif use_openclaw:
        base = os.environ.get("OPENCLAW_BASE", "http://localhost:18789")
        key = os.environ.get("OPENCLAW_KEY")
        if not key or key.startswith("YOUR_"):
            sys.exit("error: OPENCLAW_KEY not set (USE_OPENCLAW=1)")
        model = model or os.environ.get("LLM_MODEL", DEFAULT_MODEL_ANTHROPIC)
        # OpenClaw responses API mirrors Anthropic /v1/messages.
        resp = _post(
            f"{base}/v1/responses",
            headers={"Authorization": f"Bearer {key}"},
            body={
                "model": model,
                "max_tokens": max_tokens,
                "system": system,
                "messages": [{"role": "user", "content": user}],
            },
        )
    elif anthropic_key and not anthropic_key.startswith("sk-ant-YOUR_"):
        model = model or os.environ.get("LLM_MODEL", DEFAULT_MODEL_ANTHROPIC)
        resp = _post(
            ANTHROPIC_URL,
            headers={
                "x-api-key": anthropic_key,
                "anthropic-version": "2023-06-01",
            },
            body={
                "model": model,
                "max_tokens": max_tokens,
                "system": system,
                "messages": [{"role": "user", "content": user}],
            },
        )
    else:
        sys.exit(
            "error: no LLM credentials. Set one of:\n"
            "  OPENROUTER_API_KEY=sk-or-v1-...   (preferred)\n"
            "  ANTHROPIC_API_KEY=sk-ant-...\n"
            "  USE_OPENCLAW=1 + OPENCLAW_KEY=... (requires SSH tunnel)\n"
            "in github/awesome-medical-tools/.env"
        )

    text = _extract_text(resp).strip()

    # Strip code fences if the model wrapped JSON in them.
    if text.startswith("```"):
        text = text.split("\n", 1)[1] if "\n" in text else text
        if text.endswith("```"):
            text = text.rsplit("```", 1)[0]
        text = text.strip()

    try:
        return json.loads(text)
    except json.JSONDecodeError as e:
        raise RuntimeError(f"LLM did not return valid JSON. Raw text:\n{text[:500]}") from e
