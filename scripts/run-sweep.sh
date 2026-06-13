#!/usr/bin/env bash
# End-to-end sweep driver: discover → verify → categorize → render.
#
# Reads credentials from .env (GITHUB_TOKEN, OPENROUTER_API_KEY).
# Customize the QUERIES array below to expand coverage.
#
# Usage:
#   bash scripts/run-sweep.sh                       # default query set
#   QUERIES_OVERRIDE='MD in:bio,DO in:bio' bash scripts/run-sweep.sh
#   MAX_PER_QUERY=200 bash scripts/run-sweep.sh    # cap higher per query

set -euo pipefail
cd "$(dirname "$0")/.."

if [ -f .env ]; then
  set -a; . ./.env; set +a
fi

if [ -z "${GITHUB_TOKEN:-}" ]; then
  if command -v gh >/dev/null 2>&1; then
    export GITHUB_TOKEN="$(gh auth token)"
  fi
fi

MAX_PER_QUERY="${MAX_PER_QUERY:-100}"

if [ -n "${QUERIES_OVERRIDE:-}" ]; then
  IFS=',' read -ra QUERIES <<< "$QUERIES_OVERRIDE"
else
  QUERIES=(
    'MD in:bio'
    'physician in:bio'
    'cardiologist in:bio'
    'radiologist in:bio'
    'pathologist in:bio'
  )
fi

echo "=== sweep start: $(date -u +%Y-%m-%dT%H:%M:%SZ) ==="
echo "queries: ${#QUERIES[@]}, max per query: $MAX_PER_QUERY"

for q in "${QUERIES[@]}"; do
  echo
  echo "=== discover: $q ==="
  python3 scripts/discover.py --query "$q" --max "$MAX_PER_QUERY" --profiles
done

echo
echo "=== verify ==="
python3 scripts/verify.py

echo
echo "=== categorize ==="
python3 scripts/categorize.py

echo
echo "=== render ==="
python3 scripts/render.py

echo
echo "=== sweep done: $(date -u +%Y-%m-%dT%H:%M:%SZ) ==="
echo "entries: $(python3 -c "import json; print(len(json.load(open('data/entries.json'))))")"
