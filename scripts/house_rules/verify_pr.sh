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
# Exit 0 = merge allowed; 1 = rejected (tell the PR's thread the printed how-to-fix lines);
# anything else = the PR could not be checked, so do not merge.
# In an SDK repo it also asks whether the server knows every call that the apps name (a few minutes).
set -euo pipefail
REPO="$1"
PR="$2"
HERE="$(cd "$(dirname "$0")" && pwd)"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
gh api "repos/$REPO/pulls/$PR" >"$WORK/pr.json"
HEAD_SHA="$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))["head"]["sha"])' "$WORK/pr.json")"
BASE="$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))["base"]["ref"])' "$WORK/pr.json")"
python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))["body"] or "")' "$WORK/pr.json" >"$WORK/body.md"
TITLE="$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1]))["title"])' "$WORK/pr.json")"
# The PR's Artifacts tab (a GitHub preview): a `renders` page there is the proof for a screen change.
gh api "repos/$REPO/pulls/$PR/artifacts" >"$WORK/artifacts.json" 2>/dev/null || echo '[]' >"$WORK/artifacts.json"
git init -q "$WORK/r"
git -C "$WORK/r" remote add origin "https://github.com/$REPO"
# Name each ref. A plain `fetch origin main pull/N/head` leaves FETCH_HEAD on main, so main was
# checked against itself and every PR came out "all clear" (agent queue item 345).
git -C "$WORK/r" fetch -q --depth=200 origin \
  "+refs/heads/$BASE:refs/remotes/origin/$BASE" "+refs/pull/$PR/head:refs/remotes/pr/head"
if ! git -C "$WORK/r" merge-base "origin/$BASE" pr/head >/dev/null; then
  git -C "$WORK/r" fetch -q --unshallow origin
fi
git -C "$WORK/r" checkout -q pr/head
GOT="$(git -C "$WORK/r" rev-parse HEAD)"
if [ "$GOT" != "$HEAD_SHA" ]; then
  echo "House rules: checked out $GOT, but PR #$PR is at $HEAD_SHA. Nothing was checked; run again."
  exit 2
fi
echo "House rules: checking $REPO#$PR at ${HEAD_SHA:0:8}, $(git -C "$WORK/r" diff --name-only "origin/$BASE...HEAD" | wc -l) changed file(s)."
GH_TOKEN="${GH_TOKEN:-$(gh auth token 2>/dev/null || true)}" python3 "$HERE/check.py" --repo "$WORK/r" --base "origin/$BASE" --head HEAD \
  --pr-body-file "$WORK/body.md" --pr-title "$TITLE" --pr-artifacts-file "$WORK/artifacts.json"

# No button without an answer: does the server know every call that the apps and websites name, once this PR is in?
# The same look says whether two SDKs of one app use one name, whether a page is missing from usesticks.com, and which
# apps can't be put together any more. The repos are looked at together, on GitHub, by RokctAI/The-Rokct-Protocol
# tools/sdk_tests/ask.py (a few minutes).
NAME="$(python3 -c '
import sys
known = "agent commerce control core corporate designer hardware pay plugins productivity Users zones".split()
print({r.lower(): r for r in known}.get(sys.argv[1].split("/")[-1].lower(), ""))' "$REPO")"
ASKS="$(git -C "$WORK/r" diff --name-only "origin/$BASE...HEAD" | grep -cE '\.(dart|tsx?)$|(^|/)(pulsar|templates)/|(^|/)manifest\.json$|/missing_calls' || true)"
if [ -z "$NAME" ] || [ "$BASE" != "main" ] || [ "$ASKS" = "0" ]; then
  exit 0
fi
if [ "$(python3 -c 'import json,sys;print(json.load(open(sys.argv[1])).get("mergeable"))' "$WORK/pr.json")" = "False" ]; then
  echo "Calls: PR #$PR clashes with $BASE, so what the apps would ask can't be looked at. Merge $BASE into it and run again."
  exit 2
fi
if ! gh api repos/RokctAI/The-Rokct-Protocol/contents/tools/sdk_tests/ask.py -H "Accept: application/vnd.github.raw" >"$WORK/ask.py"; then
  echo "Calls: nothing was looked at. This needs access to RokctAI/The-Rokct-Protocol; add it and run again."
  exit 2
fi
echo "Calls: asking GitHub whether the server knows every call with this PR in ..."
if python3 "$WORK/ask.py" --calls --ref "$NAME=refs/pull/$PR/merge" >"$WORK/calls.txt" 2>&1; then
  cat "$WORK/calls.txt"
  exit 0
fi
cat "$WORK/calls.txt"
sed -n 's/^  details: //p' "$WORK/calls.txt" | while read -r details; do cat "$details"; done
REJECT=0
if grep -q '^calls: failed' "$WORK/calls.txt"; then
  echo "[missing-call] An app or website asks for something the server doesn't have. How to fix: merge the server part first, or take the button out."
  REJECT=1
fi
if grep -q '^names: failed' "$WORK/calls.txt"; then
  echo "[same-name] Two SDKs of one app use one name for two things, so that app stops building. How to fix: give the newer one another name."
  REJECT=1
fi
if grep -q "^usesticks.com's pages: failed" "$WORK/calls.txt"; then
  echo "[missing-page] A page of an SDK is missing from usesticks.com and nobody said so. How to fix: as the details say."
  REJECT=1
fi
if [ "$REJECT" = "1" ]; then
  exit 1
fi
# An app that keeps an older copy of a native template is mended right AFTER the SDK's PR (core base/dart/AGENTS.md), so
# this alone doesn't stop the PR. It only counts when the other questions were answered.
if grep -q '^calls: passed' "$WORK/calls.txt" && grep -q '^names: passed' "$WORK/calls.txt" &&
  grep -q "^usesticks.com's pages: passed" "$WORK/calls.txt" && grep -qE "^apps: failed, [0-9]+ apps, [1-9][0-9]* can't be put together" "$WORK/calls.txt"; then
  echo "[apps-to-mend] With this PR in, the apps named above can't be put together. It may be merged ONLY when a branch in each of them is ready to go in right after it."
  exit 0
fi
echo "Calls: no answer from GitHub, so the PR could not be checked. Run again."
exit 2
