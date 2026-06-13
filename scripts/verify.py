#!/usr/bin/env python3
"""
Stage 2 — Verification.

Reads data/candidates_raw.json, runs each candidate through an LLM credential
classifier with cross-reference (NPI for US, institutional-domain/email heuristic
for non-US), and writes:

  data/candidates_verified.json  — auto-accept (LLM high confidence + corroboration)
  data/needs_review.json         — medium-confidence queue for operator review

Drops "low" confidence outright.

DO inclusion: DOs treated identically to MDs (both count as `is_physician=true`).

Non-US verification: this pilot accepts ORCID/PubMed/institutional signals
flagged BY THE LLM in the `corroboration_signals` field. Full ORCID + PubMed
API lookups are deferred to a later pass (the LLM seeing the bio + READMEs
already catches most signals).

PILOT SCOPE: 50 candidates, single pass, no caching, no retries. Hardening
(parallelism, retries, ORCID/PubMed API calls) is post-pilot.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from lib import github as gh
from lib import llm
from lib import npi


REPO_ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = REPO_ROOT / "data"
CANDIDATES_FILE = DATA_DIR / "candidates_raw.json"
VERIFIED_FILE = DATA_DIR / "candidates_verified.json"
NEEDS_REVIEW_FILE = DATA_DIR / "needs_review.json"
DELISTED_FILE = DATA_DIR / "delisted.json"


SYSTEM_PROMPT = """You are a credential verifier for an awesome list of medical tools built by physicians and physicians-in-training.

The list is restricted to people pursuing or holding an MD or DO degree. MDs and DOs count equally. Pre-clinical medical students (years 1-2) are NOT in scope; the list is meant for people with clinical exposure.

You will receive a GitHub user's profile (bio, name, location, company, blog, etc.) plus the first paragraphs of their pinned-repo READMEs and their profile-README repo if it exists.

Make two judgments:

1. Are they pursuing or have they completed an MD/DO degree?
2. What training stage are they at? One of:
   - "Attending"               (completed residency, practicing physician, typical "MD")
   - "Fellow"                  (in subspecialty fellowship after residency)
   - "Resident"                (post-MD/DO graduate, doing residency)
   - "MD-PhD Candidate"        (in an MD-PhD or MSTP program, research-phase counts)
   - "MD Student (clinical)"   (clinical years of medical school: clerkships, years 3-4)
   - "MD Student (pre-clinical)" (years 1-2, NOT in scope, but report accurately)
   - "Unknown"                 (clear they're a physician but stage is not stated)

The harness drops "MD Student (pre-clinical)" automatically. All other stages are kept.

Be precision-first on the physician judgment. False positives damage the credential moat. False-positive traps:
- "MD" can mean Maryland, Managing Director, Markdown, or the person's initials. "Md" is also a common Bengali honorific (short for Mohammed).
- "Dr." can mean PhD, EdD, dentist (DDS), pharmacist (PharmD), veterinarian, chiropractor.
- "Doctor" without "of Medicine" is ambiguous.
- A bio that says "physician-built" without naming a specific physician is just marketing copy.

Strong signals (good):
- Self-described MD/DO degree, "candidate", "resident", "fellow", or "attending" in bio or profile README
- Named medical school + residency + specialty
- "Practicing [specialty]" or "[specialty] physician" or "attending"
- NPI registration mentioned, board certification mentioned (do NOT restate board cert in the output)
- Hospital/health-system affiliation explicit in bio or company
- ORCID with "Doctor of Medicine" credential
- PubMed authorship with clinical affiliation
- Institutional email visible (.edu, .ac.uk, hospital domain)

Weak signals (treat as medium at best, often low):
- Just "Dr." with no degree specified
- Just "MD" as initials or location abbreviation
- "Healthcare AI engineer" without their own MD credential
- "Premed" or "pre-medical" (not yet in medical school, drop as low)

Respond ONLY with a JSON object, no prose, no code fences. Schema:

{
  "is_physician": true | false,
  "credential_type": "MD" | "DO" | "MD/PhD" | "MD/MBA" | null,
  "training_stage": "Attending" | "Fellow" | "Resident" | "MD-PhD Candidate" | "MD Student (clinical)" | "MD Student (pre-clinical)" | "Unknown",
  "confidence": "high" | "medium" | "low",
  "evidence": "exact short quote (≤200 chars) from the inputs that drives the verdict",
  "specialty": "the person's specialty if stated, else null",
  "country_hint": "two-letter ISO country code based on location/affiliation, else null",
  "academic_affiliation": "institution name if stated, else null",
  "corroboration_signals": ["ORCID linked", "PubMed authorship implied", "institutional email", "hospital affiliation explicit"],
  "concerns": ["any reasons to be unsure"]
}
"""

# Training stages that the harness drops after verification (everything else is kept).
EXCLUDED_TRAINING_STAGES = {"MD Student (pre-clinical)"}


def _trim_readme(md: str | None, *, paragraphs: int = 2, max_chars: int = 1200) -> str:
    if not md:
        return ""
    paras = [p.strip() for p in md.split("\n\n") if p.strip()][:paragraphs]
    joined = "\n\n".join(paras)
    return joined[:max_chars]


def _build_user_prompt(candidate: dict[str, Any], pinned_readmes: list[tuple[str, str]], profile_readme: str | None) -> str:
    parts = ["# GitHub profile\n"]
    for k in ("login", "name", "bio", "email", "blog", "twitter_username", "location", "company", "followers", "public_repos", "html_url"):
        v = candidate.get(k)
        if v not in (None, ""):
            parts.append(f"- {k}: {v}")

    if profile_readme:
        parts.append("\n# Profile README (login/login repo)\n")
        parts.append(_trim_readme(profile_readme, paragraphs=4, max_chars=2000))

    if pinned_readmes:
        parts.append("\n# Top recent repos (READMEs, first paragraphs)\n")
        for name, md in pinned_readmes:
            parts.append(f"\n## {name}\n")
            parts.append(_trim_readme(md))

    return "\n".join(parts)


def _infer_state(location: str | None) -> str | None:
    if not location:
        return None
    US_STATES = {
        "AL", "AK", "AZ", "AR", "CA", "CO", "CT", "DE", "FL", "GA", "HI", "ID",
        "IL", "IN", "IA", "KS", "KY", "LA", "ME", "MD", "MA", "MI", "MN", "MS",
        "MO", "MT", "NE", "NV", "NH", "NJ", "NM", "NY", "NC", "ND", "OH", "OK",
        "OR", "PA", "RI", "SC", "SD", "TN", "TX", "UT", "VT", "VA", "WA", "WV",
        "WI", "WY", "DC",
    }
    for tok in location.replace(",", " ").split():
        if tok.upper() in US_STATES:
            return tok.upper()
    return None


# Common post-nominal credential suffixes seen in GitHub display names.
# These get stripped before NPI name lookup so "Daniel Tawfik, MD, MS" yields
# first=Daniel, last=Tawfik (not last=MS).
_CREDENTIAL_SUFFIXES = {
    "MD", "DO", "PHD", "MS", "MSC", "MPH", "MBA", "MA", "BS", "BA",
    "RN", "NP", "PA", "PA-C", "DDS", "DMD", "PHARMD", "JD", "MSE",
    "FACS", "FAAP", "FACP", "FAAFP", "FACOG", "FACR", "FACC",
    "MRCP", "FRCS", "MBBS", "MBCHB", "MBBCH", "ESQ", "JR", "SR", "II", "III",
}


def _clean_name_parts(name: str) -> list[str]:
    """Tokenize a display name and strip post-nominal credential suffixes."""
    raw = name.replace(",", " ").split()
    return [p for p in raw if p.upper().rstrip(".") not in _CREDENTIAL_SUFFIXES]


def _npi_corroborate(candidate: dict[str, Any], country_hint: str | None) -> dict[str, Any] | None:
    """For likely-US candidates, look up NPI by first/last name + state.
    Tries multiple (first, last) combos when middle names are present.
    """
    if country_hint and country_hint != "US":
        return None
    name = candidate.get("name") or ""
    parts = _clean_name_parts(name)
    if len(parts) < 2:
        return None
    state = _infer_state(candidate.get("location"))

    # Try the most informative combinations first.
    candidates_to_try: list[tuple[str, str]] = []
    candidates_to_try.append((parts[0], parts[-1]))
    if len(parts) >= 3:
        # Middle-name initial may be embedded — try first+second-to-last too.
        candidates_to_try.append((parts[0], parts[-2]))

    seen: set[tuple[str, str]] = set()
    for first, last in candidates_to_try:
        if (first, last) in seen:
            continue
        seen.add((first, last))
        records = npi.lookup(first, last, state=state)
        md_records = [r for r in records if npi.is_md_taxonomy(r)]
        if md_records:
            rec = md_records[0]
            basic = rec.get("basic", {}) or {}
            return {
                "matched": True,
                "npi_number": rec.get("number"),
                "credential": basic.get("credential"),
                "first": basic.get("first_name"),
                "last": basic.get("last_name"),
                "state_searched": state,
                "match_count": len(md_records),
                "name_combo_tried": f"{first} {last}",
            }
    return None


def _load_delisted() -> set[str]:
    if not DELISTED_FILE.exists():
        return set()
    try:
        data = json.loads(DELISTED_FILE.read_text())
        return {e.get("login") for e in data if e.get("login")}
    except Exception:
        return set()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--max", type=int, default=None, help="Cap how many candidates to verify (debug)")
    ap.add_argument("--skip-npi", action="store_true", help="Skip NPI lookup (faster pilot iteration)")
    args = ap.parse_args()

    if not CANDIDATES_FILE.exists():
        sys.exit(f"error: {CANDIDATES_FILE} not found. Run scripts/discover.py first.")

    candidates: list[dict[str, Any]] = json.loads(CANDIDATES_FILE.read_text())
    if args.max:
        candidates = candidates[: args.max]

    delisted = _load_delisted()
    verified: list[dict[str, Any]] = []
    needs_review: list[dict[str, Any]] = []
    dropped: list[dict[str, Any]] = []

    for i, candidate in enumerate(candidates, 1):
        login = candidate["login"]
        if login in delisted:
            print(f"[{i}/{len(candidates)}] {login} — skipping (delisted)", file=sys.stderr)
            continue
        print(f"[{i}/{len(candidates)}] {login}", file=sys.stderr)

        # Gather context. Any GitHub API exception is non-fatal: skip the
        # missing piece, continue with whatever else loaded.
        try:
            profile_md = gh.get_profile_readme(login)
        except RuntimeError as e:
            print(f"  [warn] profile README fetch failed: {e}", file=sys.stderr)
            profile_md = None
        try:
            repos = gh.list_repos(login, max_repos=6)
        except RuntimeError as e:
            print(f"  [warn] repo list fetch failed: {e}", file=sys.stderr)
            repos = []
        pinned: list[tuple[str, str]] = []
        for r in repos[:4]:
            try:
                md = gh.get_readme(r["full_name"])
            except RuntimeError as e:
                print(f"  [warn] readme fetch failed for {r['full_name']}: {e}", file=sys.stderr)
                md = None
            if md:
                pinned.append((r["full_name"], md))

        # Classify.
        try:
            verdict = llm.call_json(SYSTEM_PROMPT, _build_user_prompt(candidate, pinned, profile_md))
        except RuntimeError as e:
            print(f"  LLM error: {e}", file=sys.stderr)
            verdict = {"is_physician": False, "confidence": "low", "concerns": [str(e)]}

        is_phys = bool(verdict.get("is_physician"))
        conf = (verdict.get("confidence") or "low").lower()

        # Cross-reference.
        corroboration = None
        if is_phys and not args.skip_npi:
            corroboration = _npi_corroborate(candidate, verdict.get("country_hint"))
            if corroboration and conf == "medium":
                conf = "high"  # NPI match promotes medium → high
                verdict["confidence"] = "high"
                verdict.setdefault("corroboration_signals", []).append(f"NPI:{corroboration['npi_number']}")

        record = {
            **candidate,
            "verdict": verdict,
            "npi": corroboration,
            "verified_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        }

        stage = verdict.get("training_stage")
        if not is_phys or conf == "low":
            dropped.append(record)
        elif stage in EXCLUDED_TRAINING_STAGES:
            record["dropped_reason"] = f"training_stage={stage}"
            dropped.append(record)
            print(f"  [drop] {login}: {stage} (pre-clinical, out of scope)", file=sys.stderr)
        elif conf == "high":
            verified.append(record)
        else:
            needs_review.append(record)

    DATA_DIR.mkdir(parents=True, exist_ok=True)
    VERIFIED_FILE.write_text(json.dumps(verified, indent=2, ensure_ascii=False) + "\n")
    NEEDS_REVIEW_FILE.write_text(json.dumps(needs_review, indent=2, ensure_ascii=False) + "\n")

    print(
        f"\nverify: {len(verified)} accepted, {len(needs_review)} need review, {len(dropped)} dropped",
        file=sys.stderr,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
