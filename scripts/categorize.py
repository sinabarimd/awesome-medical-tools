#!/usr/bin/env python3
"""
Stage 3+4 — Repo filtering + categorization.

Reads data/candidates_verified.json. For each verified physician, walks
their public non-fork repos and asks the LLM:

  1. Is this repo a "medical tool" (Stage 3 clinical-utility gate added during
     the 2026-06-12 reframe)? A credentialed physician's hobby weather app
     gets dropped; their clinical/research/medical-education/patient-facing
     tool gets in.
  2. If yes, classify it by clinical domain + cross-cutting tag and write
     a one-line description (no AI tells, no em-dashes, ≤140 chars).

Output: data/entries.json — the source of truth that scripts/render.py
turns into README.md.

PILOT SCOPE: top 6 repos per physician (recent pushed first), no per-commit
recency check beyond GitHub's pushed_at, no cross-repo dedup.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone, timedelta
from pathlib import Path
from typing import Any

from lib import github as gh
from lib import llm


REPO_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = REPO_ROOT / "data"
VERIFIED_FILE = DATA_DIR / "candidates_verified.json"
ENTRIES_FILE = DATA_DIR / "entries.json"


CLINICAL_DOMAINS = [
    "Cardiology", "Radiology / Imaging", "Pathology", "Surgery",
    "Primary Care / Internal Medicine", "Pediatrics",
    "Psychiatry / Mental Health", "Neurology", "Anesthesiology",
    "Emergency Medicine", "Oncology", "Dermatology", "Ophthalmology",
    "Obstetrics / Gynecology", "Public Health / Epidemiology",
    "Cross-specialty",
]

CROSS_CUTTING = [
    "AI / ML", "Clinical decision support", "Patient-facing app",
    "Education / training", "Research tool", "EHR / interoperability",
    "Imaging analysis", "Genomics", "Telemedicine / remote",
    "Hardware / IoT", "Data analysis / statistics",
]


SYSTEM_PROMPT = f"""You are categorizing GitHub repositories for an awesome list of medical tools built by practicing physicians (MD/DO).

The list's inclusion gate is BOTH credentialed-physician authorship (already verified upstream) AND clinical/medical utility. A credentialed physician's weather app or generic linter does NOT belong on this list. Their clinical workflow tool, decision-support engine, imaging analyzer, telemedicine app, medical education resource, research tool, or patient-facing app DOES.

You will receive one repository's full name, description, language, stars, and the first 2000 chars of its README. Decide:

1. Does this repo have plausible clinical, research, medical-education, or patient-facing utility?

   IN SCOPE examples: clinical decision support, EHR/interoperability, medical imaging analysis (DICOM, MRI/CT), diagnostic models, clinical NLP, telemedicine platforms, genomics/bioinformatics for clinical use, patient education apps, medical training/simulation, REDCap-adjacent research tools, hospital operations, public-health/epidemiology tools, medical hardware/IoT, clinical-grade ML pipelines.

   OUT OF SCOPE examples (even if author is a verified MD): personal websites, blogs, dotfiles, generic developer tools (linters, frameworks), games unrelated to medicine, hobby projects with no medical motivation, generic data-science work without a medical application, forks with no original contribution.

   Edge cases get the benefit of the doubt only if the README explicitly names a medical motivation in the first few paragraphs.

2. If in scope, pick clinical domain(s) and cross-cutting tag(s) from these closed sets:

   Clinical domain (multi-label, primary axis):
     {CLINICAL_DOMAINS}

   Cross-cutting tag (multi-label, secondary axis):
     {CROSS_CUTTING}

3. Write a single-line plain-English description, max 140 characters, that describes what the repo does in concrete terms. RULES:
   - No marketing language ("revolutionary", "cutting-edge", "powerful", "seamless")
   - No em-dashes (—) — use commas or rephrase
   - No "X, not Y" antithetical pivots
   - First word should usually be a verb or a noun-phrase describing the thing
   - Should pass the byline test: a clinician should be able to read this and understand if the tool is useful to them

4. Quote one short passage (≤200 chars) from the README that drove your classification.

Respond ONLY with a JSON object, no prose, no code fences:

{{
  "in_scope": true | false,
  "out_of_scope_reason": "if false, brief reason — else null",
  "clinical_domains": [...],
  "cross_cutting": [...],
  "one_line_description": "...",
  "evidence_quote": "..."
}}
"""


def _is_recent_enough(repo: dict[str, Any], months: int = 18) -> bool:
    pushed = repo.get("pushed_at")
    if not pushed:
        return False
    try:
        dt = datetime.fromisoformat(pushed.replace("Z", "+00:00"))
    except ValueError:
        return False
    return dt >= datetime.now(timezone.utc) - timedelta(days=months * 30)


def _passes_early_filter(repo: dict[str, Any]) -> tuple[bool, str | None]:
    """Cheap filters before we spend LLM tokens."""
    if repo.get("fork"):
        return False, "fork"
    if repo.get("archived"):
        return False, "archived"
    if (repo.get("size") or 0) == 0:
        return False, "empty repo"
    if (repo.get("stargazers_count") or 0) == 0 and not _is_recent_enough(repo):
        return False, "no stars and no commits in last 18 months"
    return True, None


def _build_user_prompt(repo: dict[str, Any], readme: str) -> str:
    parts = [
        "# Repository",
        f"- full_name: {repo.get('full_name')}",
        f"- description: {repo.get('description')}",
        f"- language: {repo.get('language')}",
        f"- stars: {repo.get('stargazers_count')}",
        f"- last_pushed: {repo.get('pushed_at')}",
        f"- html_url: {repo.get('html_url')}",
        "",
        "# README (first 2000 chars)",
        readme[:2000],
    ]
    return "\n".join(parts)


def _display_name(physician: dict[str, Any]) -> str:
    name = (physician.get("name") or physician.get("login") or "").strip()
    if not name:
        return physician.get("login") or ""
    if name.lower().startswith("dr"):
        return name
    return f"Dr. {name}"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--max-repos-per-author", type=int, default=6)
    ap.add_argument("--include-needs-review", action="store_true",
                    help="Also categorize needs_review.json physicians (default: only verified)")
    args = ap.parse_args()

    if not VERIFIED_FILE.exists():
        sys.exit(f"error: {VERIFIED_FILE} not found. Run scripts/verify.py first.")

    physicians: list[dict[str, Any]] = json.loads(VERIFIED_FILE.read_text())
    if args.include_needs_review and (DATA_DIR / "needs_review.json").exists():
        physicians += json.loads((DATA_DIR / "needs_review.json").read_text())

    entries: list[dict[str, Any]] = []
    dropped: list[dict[str, Any]] = []

    for i, physician in enumerate(physicians, 1):
        login = physician["login"]
        verdict = physician.get("verdict", {}) or {}
        print(f"\n[{i}/{len(physicians)}] {login}", file=sys.stderr)

        try:
            repos = gh.list_repos(login, max_repos=args.max_repos_per_author)
        except RuntimeError as e:
            print(f"  [warn] repo list fetch failed: {e}", file=sys.stderr)
            continue
        for r in repos:
            ok, reason = _passes_early_filter(r)
            if not ok:
                dropped.append({"repo": r["full_name"], "reason": reason})
                print(f"  [filter] drop {r['full_name']} — {reason}", file=sys.stderr)
                continue

            try:
                readme = gh.get_readme(r["full_name"])
            except RuntimeError as e:
                print(f"  [warn] readme fetch failed for {r['full_name']}: {e}", file=sys.stderr)
                readme = None
            if not readme:
                dropped.append({"repo": r["full_name"], "reason": "no README"})
                print(f"  [filter] drop {r['full_name']} — no README", file=sys.stderr)
                continue

            try:
                cat = llm.call_json(SYSTEM_PROMPT, _build_user_prompt(r, readme))
            except RuntimeError as e:
                print(f"  [llm error] {r['full_name']}: {e}", file=sys.stderr)
                continue

            if not cat.get("in_scope"):
                dropped.append({"repo": r["full_name"], "reason": cat.get("out_of_scope_reason") or "LLM: out of scope"})
                print(f"  [drop] {r['full_name']} — {cat.get('out_of_scope_reason')}", file=sys.stderr)
                continue

            entry = {
                "repo": r["full_name"],
                "html_url": r["html_url"],
                "author_github": login,
                "author_display_name": _display_name(physician),
                "credential_evidence_quote": verdict.get("evidence"),
                "specialty": verdict.get("specialty"),
                "training_stage": verdict.get("training_stage"),
                "stars": r.get("stargazers_count") or 0,
                "language": r.get("language"),
                "pushed_at": r.get("pushed_at"),
                "clinical_domains": cat.get("clinical_domains") or [],
                "cross_cutting": cat.get("cross_cutting") or [],
                "one_line_description": cat.get("one_line_description") or "",
                "evidence_quote": cat.get("evidence_quote") or "",
                "categorized_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            }
            entries.append(entry)
            print(f"  [keep] {r['full_name']} → {entry['clinical_domains']} / {entry['cross_cutting']}", file=sys.stderr)

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    entries.sort(key=lambda e: (e["clinical_domains"][0] if e["clinical_domains"] else "zzz", e["repo"].lower()))
    ENTRIES_FILE.write_text(json.dumps(entries, indent=2, ensure_ascii=False) + "\n")

    print(f"\ncategorize: {len(entries)} entries written, {len(dropped)} repos dropped", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
