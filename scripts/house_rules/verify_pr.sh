#!/usr/bin/env bash
# Verifier's pre-merge gate. Run before EVERY merge, on any repo (private ones too: no Actions minutes).
#   bash verify_pr.sh RokctAI/agent 1190
# Exit 0 = merge allowed; 1 = rejected (tell the PR's thread the printed how-to-fix lines).
set -euo pipefail
REPO="$1"; PR="$2"
HERE="$(cd "$(dirname "$0")" && pwd)"
WORK="$(mktemp -d)"; trap 'rm -rf "$WORK"' EXIT
gh api "repos/$REPO/pulls/$PR" > "$WORK/pr.json"
read -r BASE HEADSHA HEADREPO < <(python3 -c 'import json,sys;p=json.load(open(sys.argv[1]));print(p["base"]["ref"],p["head"]["sha"],p["head"]["repo"]["full_name"])' "$WORK/pr.json")
python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))["body"] or "")' "$WORK/pr.json" > "$WORK/body.md"
TITLE="$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))["title"])' "$WORK/pr.json")"
git init -q "$WORK/r"
git -C "$WORK/r" remote add origin "https://github.com/$REPO"
git -C "$WORK/r" fetch -q --depth=200 origin "$BASE" "pull/$PR/head"
git -C "$WORK/r" checkout -q FETCH_HEAD
python3 "$HERE/check.py" --repo "$WORK/r" --base "origin/$BASE" --head HEAD \
  --pr-body-file "$WORK/body.md" --pr-title "$TITLE"
