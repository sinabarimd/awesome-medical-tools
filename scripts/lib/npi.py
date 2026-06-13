"""NPI Registry lookup. Free CMS API, no auth required.
https://npiregistry.cms.hhs.gov/api-page

Used for US-physician corroboration. Roughly 80% of US-trained MDs surface
in NPI (residency tracking captures most even if they don't bill).
"""

from __future__ import annotations

import json
import urllib.parse
import urllib.request
import urllib.error
from typing import Any


NPI_URL = "https://npiregistry.cms.hhs.gov/api/"


def lookup(first_name: str, last_name: str, state: str | None = None, *, limit: int = 5) -> list[dict[str, Any]]:
    """
    Returns a list of NPI records matching (first_name, last_name, state).
    Empty list if no match or API error (treat as 'no corroboration').
    """
    params = {
        "version": "2.1",
        "first_name": first_name,
        "last_name": last_name,
        "limit": str(limit),
    }
    if state:
        params["state"] = state
    url = NPI_URL + "?" + urllib.parse.urlencode(params)
    try:
        with urllib.request.urlopen(url, timeout=15) as resp:
            data = json.loads(resp.read())
    except (urllib.error.URLError, json.JSONDecodeError):
        return []
    return data.get("results", []) or []


def is_md_taxonomy(record: dict[str, Any]) -> bool:
    """True if the NPI record has at least one MD/DO taxonomy."""
    for tax in record.get("taxonomies", []) or []:
        desc = (tax.get("desc") or "").lower()
        code = (tax.get("code") or "")
        # MD/DO physicians have taxonomy codes starting with '20' (allopathic & osteopathic).
        if code.startswith("20") or "allopathic" in desc or "osteopathic" in desc:
            return True
    return False
