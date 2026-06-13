"""Shared GitHub API client. Token via GITHUB_TOKEN env var. Public endpoints only."""

from __future__ import annotations

import base64
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from typing import Any


API = "https://api.github.com"


def token() -> str:
    t = os.environ.get("GITHUB_TOKEN")
    if not t or t.startswith("ghp_YOUR_"):
        sys.exit("error: GITHUB_TOKEN not set. Copy .env.example to .env and fill in.")
    return t


def _get(url: str, *, raw: bool = False) -> Any:
    req = urllib.request.Request(
        url,
        headers={
            "Authorization": f"Bearer {token()}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "awesome-medical-tools",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            remaining = resp.headers.get("X-RateLimit-Remaining")
            reset = resp.headers.get("X-RateLimit-Reset")
            data = resp.read()
            if remaining is not None and int(remaining) <= 2 and reset:
                wait = max(0, int(reset) - int(time.time())) + 2
                print(f"  rate limit near zero; sleeping {wait}s", file=sys.stderr)
                time.sleep(wait)
            return data if raw else json.loads(data)
    except urllib.error.HTTPError as e:
        # Treat "data not available" responses as None rather than raising,
        # so one blocked/missing repo doesn't crash a full sweep:
        #   404 = not found, 410 = gone, 451 = DMCA / unavailable for legal reasons,
        #   403 = access denied or abuse-detection block on the repo.
        if e.code in (404, 410, 451, 403):
            return None
        body = e.read().decode("utf-8", "replace")[:500]
        raise RuntimeError(f"GitHub API {e.code} on {url}: {body}") from e


def list_repos(login: str, *, max_repos: int = 30) -> list[dict[str, Any]]:
    """Public, non-fork repos sorted by pushed_at desc (most recent first)."""
    items = _get(f"{API}/users/{urllib.parse.quote(login)}/repos?type=owner&sort=pushed&per_page={min(100, max_repos)}") or []
    return [r for r in items if not r.get("fork")][:max_repos]


def get_readme(repo_full_name: str) -> str | None:
    """Return the decoded README markdown for the given owner/repo, or None."""
    payload = _get(f"{API}/repos/{repo_full_name}/readme")
    if not payload:
        return None
    content_b64 = payload.get("content", "").replace("\n", "")
    if not content_b64:
        return None
    try:
        return base64.b64decode(content_b64).decode("utf-8", "replace")
    except Exception:
        return None


def get_profile_readme(login: str) -> str | None:
    """The login/login special repo, often a profile README with credentials."""
    return get_readme(f"{login}/{login}")
