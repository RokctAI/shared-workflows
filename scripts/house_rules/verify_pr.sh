#!/usr/bin/env bash
# Copyright (c) 2026 ROKCT INTELLIGENCE (PTY) LTD
#
# Permission is hereby granted, free of charge, to any person obtaining a copy
# of this software and associated documentation files (the "Software"), to deal
# in the Software without restriction, including without limitation the rights
# to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
# copies of the Software, and to permit persons to whom the Software is
# furnished to do so, subject to the following conditions:
#
# The above copyright notice and this permission notice shall be included in all
# copies or substantial portions of the Software.
#
# THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
# IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
# FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
# AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
# LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
# OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
# SOFTWARE.
#
# Structured failure record for consumer build / verify / emulator jobs.
#
#   write   collects what the run knows into failure-record.json
#   render  turns a record (plus optional overlay fields) into Markdown for
#           failure PRs, the central build-failure issue and the SDK poller
#
# The record is additive: unknown fields stay null. Nothing here may ever
# fail the calling step - every error is swallowed and the script exits 0.
#
# Usage:
#   python3 failure_record.py write --out failure-record.json --stage build \
#       [--log build_log.txt] [--class build] [--screenshot-artifact NAME]
#   python3 failure_record.py render failure-record.json [--overlay JSON] \
#       [--out file.md]
# Verifier's pre-merge gate. Run before EVERY merge, on any repo (private ones too: no Actions minutes).
#   bash verify_pr.sh RokctAI/agent 1190
# Exit 0 = merge allowed; 1 = rejected (tell the PR's thread the printed how-to-fix lines).
set -euo pipefail
REPO="$1"; PR="$2"
HERE="$(cd "$(dirname "$0")" && pwd)"
WORK="$(mktemp -d)"; trap 'rm -rf "$WORK"' EXIT
gh api "repos/$REPO/pulls/$PR" > "$WORK/pr.json"
BASE="$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))["base"]["ref"])' "$WORK/pr.json")"
python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))["body"] or "")' "$WORK/pr.json" > "$WORK/body.md"
TITLE="$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))["title"])' "$WORK/pr.json")"
git init -q "$WORK/r"
git -C "$WORK/r" remote add origin "https://github.com/$REPO"
git -C "$WORK/r" fetch -q --depth=200 origin "$BASE" "pull/$PR/head"
git -C "$WORK/r" checkout -q FETCH_HEAD
gh api -H "Accept: application/vnd.github.raw" repos/RokctAI/agent/contents/.rokct/approvals/renders.jsonl > "$WORK/renders.jsonl" 2>/dev/null || rm -f "$WORK/renders.jsonl"
python3 "$HERE/check.py" --approvals "$WORK/renders.jsonl" --repo "$WORK/r" --base "origin/$BASE" --head HEAD \
  --pr-body-file "$WORK/body.md" --pr-title "$TITLE"
