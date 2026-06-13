#!/usr/bin/env python3
"""
Stage 1 — Discovery.

Sweeps the GitHub Search API for candidates whose bio or profile suggests
a medical credential. Writes raw candidates to data/candidates_raw.json.

PILOT SCOPE (this file): single query at a time, no sweep dimensions.
  python scripts/discover.py --query 'MD in:bio location:"Stanford"' --max 50

FULL-SWEEP SCOPE (extension, documented but not yet wired):
  Iterate the spec's full query set (MD/M.D./physician/specialty terms),
  then sweep each by location, created-date buckets, and follower bands
  to get past GitHub's 1000-result-per-query cap. See spec_awesome_md_builders.md.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import urllib.request
import urllib.parse
import urllib.error


REPO_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = REPO_ROOT / "data"
CANDIDATES_FILE = DATA_DIR / "candidates_raw.json"

SEARCH_API = "https://api.github.com/search/users"
USERS_API = "https://api.github.com/users"


def _env_token() -> str:
    token = os.environ.get("GITHUB_TOKEN")
    if not token or token.startswith("ghp_YOUR_"):
        sys.exit("error: GITHUB_TOKEN not set. Copy .env.example to .env and fill in.")
    return token


def _request(url: str, token: str) -> dict[str, Any]:
    req = urllib.request.Request(
        url,
        headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": "2022-11-28",
            "User-Agent": "awesome-medical-tools/discover",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            remaining = resp.headers.get("X-RateLimit-Remaining")
            reset = resp.headers.get("X-RateLimit-Reset")
            data = json.loads(resp.read())
            return {"data": data, "remaining": remaining, "reset": reset}
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", "replace")[:500]
        sys.exit(f"error: GitHub API {e.code} on {url}\n{body}")


def _rate_limit_pause(remaining: str | None, reset: str | None) -> None:
    if remaining is None:
        return
    try:
        n = int(remaining)
    except ValueError:
        return
    if n <= 2 and reset:
        wait = max(0, int(reset) - int(time.time())) + 2
        print(f"  rate limit near zero; sleeping {wait}s", file=sys.stderr)
        time.sleep(wait)


def search_users(query: str, token: str, max_results: int) -> list[dict[str, Any]]:
    """Paginate the Search API for the given query, return raw search items."""
    items: list[dict[str, Any]] = []
    page = 1
    per_page = min(100, max_results)
    while len(items) < max_results:
        params = urllib.parse.urlencode({
            "q": query,
            "per_page": per_page,
            "page": page,
        })
        url = f"{SEARCH_API}?{params}"
        print(f"  GET search page {page}", file=sys.stderr)
        resp = _request(url, token)
        batch = resp["data"].get("items", [])
        items.extend(batch)
        _rate_limit_pause(resp["remaining"], resp["reset"])
        if len(batch) < per_page:
            break
        if page >= 10:
            break
        page += 1
    return items[:max_results]


def fetch_profile(login: str, token: str) -> dict[str, Any]:
    """Fetch full user profile for a single login. Returns a normalized dict."""
    resp = _request(f"{USERS_API}/{login}", token)
    p = resp["data"]
    _rate_limit_pause(resp["remaining"], resp["reset"])
    return {
        "login": p.get("login"),
        "name": p.get("name"),
        "bio": p.get("bio"),
        "email": p.get("email"),
        "blog": p.get("blog"),
        "twitter_username": p.get("twitter_username"),
        "location": p.get("location"),
        "company": p.get("company"),
        "followers": p.get("followers"),
        "following": p.get("following"),
        "public_repos": p.get("public_repos"),
        "created_at": p.get("created_at"),
        "html_url": p.get("html_url"),
    }


def merge_with_existing(new_candidates: list[dict[str, Any]], query: str) -> list[dict[str, Any]]:
    """
    Idempotent merge: if candidates_raw.json exists, preserve any prior
    discovered_via history and discovered_at timestamps for known logins;
    just append the new query to discovered_via.
    """
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    existing: dict[str, dict[str, Any]] = {}
    if CANDIDATES_FILE.exists():
        for c in json.loads(CANDIDATES_FILE.read_text()):
            existing[c["login"]] = c

    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    for c in new_candidates:
        login = c["login"]
        if login in existing:
            prev = existing[login]
            via = set(prev.get("discovered_via", [])) | {query}
            prev["discovered_via"] = sorted(via)
            prev["last_seen_at"] = now
            existing[login] = {**prev, **{k: v for k, v in c.items() if v is not None}}
        else:
            c["discovered_via"] = [query]
            c["discovered_at"] = now
            c["last_seen_at"] = now
            existing[login] = c

    return sorted(existing.values(), key=lambda x: x["login"].lower())


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument(
        "--query", default='MD in:bio location:"Stanford"',
        help="GitHub Search API query (default: pilot sanity-run query)",
    )
    ap.add_argument(
        "--max", type=int, default=50,
        help="Max candidates to collect from this query (default 50 for pilot, 1000 absolute ceiling per query)",
    )
    ap.add_argument(
        "--profiles", action="store_true",
        help="Also fetch full profile for each candidate (extra ~1 req per candidate). Recommended for pilot.",
    )
    args = ap.parse_args()

    token = _env_token()
    print(f"discover: query={args.query!r} max={args.max}", file=sys.stderr)
    items = search_users(args.query, token, args.max)
    print(f"discover: {len(items)} search results", file=sys.stderr)

    candidates: list[dict[str, Any]] = []
    for i, it in enumerate(items, 1):
        login = it["login"]
        base = {"login": login, "html_url": it.get("html_url")}
        if args.profiles:
            print(f"  [{i}/{len(items)}] profile {login}", file=sys.stderr)
            base = fetch_profile(login, token)
        candidates.append(base)

    merged = merge_with_existing(candidates, args.query)
    CANDIDATES_FILE.write_text(json.dumps(merged, indent=2, ensure_ascii=False) + "\n")
    print(f"discover: wrote {len(merged)} candidates to {CANDIDATES_FILE.relative_to(REPO_ROOT)}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
