# Contributing

Thanks for your interest. This list has narrow inclusion criteria and a privacy-respecting policy on additions and removals. Please read before opening a PR.

## What counts as a "medical tool" for this list

**Author criterion.** Every listed project must be authored (primary author or major contributor) by a person who self-declares medical credentials (MD or DO) in their GitHub bio, profile README, or linked website. We do not infer credentials from names or domains; the credential must be self-declared.

**Project criterion.** Every listed project must have plausible clinical, research, medical-education, or patient-facing utility:

- **In scope:** clinical decision support, EHR/interoperability tools, medical imaging analysis, diagnostic tools, telemedicine/remote-care platforms, genomics/bioinformatics for clinical use, clinical NLP, patient education apps, medical training/simulation, clinical research tools (REDCap-adjacent, trial management), hospital operations, public-health/epidemiology tools, medical hardware/IoT.
- **Out of scope (even from credentialed physicians):** general developer tools (linters, frameworks, language tooling), games unrelated to medicine, personal websites/blogs, hobby projects with no medical relevance, generic data-science work without a medical application.

Edge cases get the benefit of the doubt if the README explains a medical motivation.

## Suggesting an addition

Open a PR titled `add: owner/repo` and include the following in `data/entries.json`:

```json
{
  "repo": "owner/repo",
  "author_github": "owner",
  "author_display_name": "Dr. Jane Doe",
  "credential_evidence_quote": "exact quote from the author's GitHub bio or linked website that establishes the MD/DO credential",
  "credential_evidence_url": "https://github.com/owner or other source URL",
  "clinical_domains": ["Cardiology"],
  "cross_cutting": ["AI / ML"],
  "one_line_description": "short, plain-English description, ≤140 chars, no marketing language",
  "specialty": "interventional cardiology"
}
```

The maintainer will verify the credential and the repo's medical relevance before merging. Time to review is typically within the next monthly cycle.

## Requesting removal

If you are listed on this site and would like to be removed, you have two options:

1. **PR removal.** Open a PR titled `remove: owner/repo` that deletes your entry from `data/entries.json` and adds a line to `data/delisted.json` with the date. The maintainer will merge promptly without requiring a reason.
2. **Email.** Send a message to `awesome-medical-tools@sinabarimd.com` from the email associated with your GitHub account (or any address you can demonstrate ownership of). The maintainer will process the removal within 7 days. No reason required.

Removals are recorded in `data/delisted.json` with the date but never the reason, so future automated sweeps don't re-add the same person. The `delisted.json` file is committed to the repo (visible privacy practice) but contains only GitHub usernames and dates, no contact information, no rationale.

## Privacy posture

This is a public list curated from public GitHub data. We respect that public data + public curation deserves visible, low-friction controls:

- **Self-declared credentials only.** No inferring "MD" from names like "Dr. Smith" without a bio confirmation.
- **Visible provenance.** Each entry's `credential_evidence_quote` is part of the data file, so anyone can audit why someone was included.
- **No additional contact info.** We do not record NPI numbers, license numbers, hospital affiliations, or photos beyond what the author has chosen to display on their GitHub profile.
- **No board-certification claims.** Even when an author's bio claims board certification, this list does not restate it. The inclusion floor is "MD or DO." This is consistent with the maintainer's own [editorial posture on credentials](https://sinabarimd.com/about).
- **No ranking or rating.** Categorization is descriptive, not evaluative. No "top physician engineer" lists, no star ratings beyond GitHub's own.

## Automated discovery

This list is maintained partly via an automated pipeline that sweeps the GitHub Search API for credential keywords and runs an LLM classifier with cross-references against NPI, ORCID, PubMed, and institutional domains. Manually-submitted PR entries are also welcome and go through the same verification before merge. If you would like to opt out of being included in future automated sweeps, the email and PR routes above both work. The username gets added to `data/delisted.json` and the discovery harness skips it on future runs.
