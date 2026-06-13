#!/usr/bin/env python3
"""
Stage 5 — Render.

Reads data/entries.json, regenerates README.md grouped by clinical domain
then cross-cutting tag, alphabetical by repo within. Preserves the static
README header (everything above the auto-generated section).

Static/dynamic boundary in README.md:
  Everything up to and including the line `<!-- ENTRIES:START -->` is preserved.
  Everything between `<!-- ENTRIES:START -->` and `<!-- ENTRIES:END -->` is regenerated.
  Everything after `<!-- ENTRIES:END -->` is preserved.

PILOT SCOPE: rebuilds the entries section only. CHANGELOG diff vs. previous
state is appended as a sweep-summary entry; rich add/remove diffs come in the
monthly Actions cron with git diff against prior commit.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import date
from pathlib import Path
from typing import Any


REPO_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = REPO_ROOT / "data"
ENTRIES_FILE = DATA_DIR / "entries.json"
README_FILE = REPO_ROOT / "README.md"
CHANGELOG_FILE = REPO_ROOT / "CHANGELOG.md"

START_MARK = "<!-- ENTRIES:START -->"
END_MARK = "<!-- ENTRIES:END -->"


def _slug(s: str) -> str:
    """Match GitHub-flavored markdown anchor slugging.

    GitHub's slugger lowercases, strips characters outside `[a-z0-9_\\- ]`,
    then replaces each individual space with a single hyphen. Crucially, a
    sequence of multiple spaces (or a stripped punctuation char between
    spaces, like "X / Y") produces multiple consecutive hyphens, not one.
    awesome-lint validates ToC anchors against this exact algorithm, so the
    render must reproduce it.
    """
    out = s.lower()
    out = re.sub(r"[^a-z0-9_\s-]", "", out)
    out = out.strip()
    out = out.replace(" ", "-")
    return out


def _group_entries(entries: list[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    """awesome-lint compliant: one section per primary clinical_domain,
    entries sorted alphabetically by repo within. Cross-cutting tags live in
    `data/entries.json` and surface on the dashboard, not in the README, where
    the lint expects a flat bullet list directly under each H2.
    """
    grouped: dict[str, list[dict[str, Any]]] = {}
    for e in entries:
        domains = e.get("clinical_domains") or ["Cross-specialty"]
        primary_domain = domains[0]
        grouped.setdefault(primary_domain, []).append(e)
    for d in grouped:
        grouped[d].sort(key=lambda e: e["repo"].lower())
    return grouped


def _entry_line(e: dict[str, Any]) -> str:
    """awesome-lint compliant bullet: `- [Name](URL) - Description. By [Author](url), specialty.`

    Lint requirements honored:
      - Single dash between link and description
      - Description starts with capital letter (LLM already complies)
      - Trailing period
      - No inline images
      - No backtick spans
    """
    repo = e["repo"]
    desc = (e.get("one_line_description") or "Repository without a maintained description").strip()
    if not desc.endswith((".", "!", "?")):
        desc += "."

    author_display = (e.get("author_display_name") or e["author_github"]).strip()
    author_url = f"https://github.com/{e['author_github']}"

    specialty = e.get("specialty")
    stage = e.get("training_stage")
    parts = []
    if specialty:
        parts.append(specialty)
    if stage and stage not in ("Attending", "Unknown", None):
        parts.append(stage)
    suffix = f", {', '.join(parts)}" if parts else ""

    return f"- [{repo}](https://github.com/{repo}) - {desc} By [{author_display}]({author_url}){suffix}."


def render_entries_section(entries: list[dict[str, Any]]) -> str:
    """Returns the markdown body to splice between START_MARK and END_MARK.

    Layout: `## Contents` with one bullet per primary clinical domain,
    then each `## Domain` heading followed by an alphabetical bullet list.
    """
    grouped = _group_entries(entries)
    domain_order = sorted(grouped.keys(), key=str.lower)

    lines: list[str] = []

    # Contents table.
    lines.append("## Contents")
    lines.append("")
    for d in domain_order:
        anchor = _slug(d)
        count = len(grouped[d])
        lines.append(f"- [{d}](#{anchor}) ({count})")
    lines.append("")

    # Body, one heading per domain.
    for d in domain_order:
        lines.append(f"## {d}")
        lines.append("")
        for entry in grouped[d]:
            lines.append(_entry_line(entry))
        lines.append("")

    return "\n".join(lines).rstrip() + "\n"


def update_readme(entries: list[dict[str, Any]]) -> None:
    text = README_FILE.read_text()
    body = render_entries_section(entries)

    if START_MARK in text and END_MARK in text:
        pre = text.split(START_MARK)[0]
        post = text.split(END_MARK, 1)[1]
        new_text = pre + START_MARK + "\n\n" + body + "\n" + END_MARK + post
    else:
        # First-time install: replace the placeholder Contents block.
        marker = "## Contents"
        if marker in text:
            pre = text.split(marker)[0].rstrip() + "\n\n"
            new_text = pre + START_MARK + "\n\n" + body + "\n" + END_MARK + "\n"
        else:
            new_text = text.rstrip() + "\n\n" + START_MARK + "\n\n" + body + "\n" + END_MARK + "\n"

    README_FILE.write_text(new_text)


def append_changelog(count: int) -> None:
    if not CHANGELOG_FILE.exists():
        return
    today = date.today().isoformat()
    text = CHANGELOG_FILE.read_text()
    line = f"- {today}: sweep completed, {count} entries in the rendered list."
    # Insert under "## Unreleased" if present; otherwise prepend.
    if "## Unreleased" in text:
        new = re.sub(
            r"(## Unreleased\s*\n(?:_.*_\s*\n)?)",
            r"\1\n" + line + "\n",
            text,
            count=1,
        )
    else:
        new = "## Unreleased\n\n" + line + "\n\n" + text
    CHANGELOG_FILE.write_text(new)


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--no-changelog", action="store_true", help="Skip CHANGELOG update (for repeated dev renders)")
    args = ap.parse_args()

    if not ENTRIES_FILE.exists():
        sys.exit(f"error: {ENTRIES_FILE} not found. Run scripts/categorize.py first.")

    entries: list[dict[str, Any]] = json.loads(ENTRIES_FILE.read_text())
    update_readme(entries)
    if not args.no_changelog:
        append_changelog(len(entries))

    print(f"render: {len(entries)} entries → {README_FILE.relative_to(REPO_ROOT)}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
