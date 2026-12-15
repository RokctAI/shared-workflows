#!/usr/bin/env bash
# Scripted weekly app release. See .github/workflows/app-weekly-release.yml.
set -uo pipefail
REPO="$GITHUB_REPOSITORY"
VER="?"

status() { # $1 ok|FAILED, $2 why
  local line="$APP v$VER: $1 - $2"
  echo "$line" >>"$GITHUB_STEP_SUMMARY"
  echo "$line"
  local n
  n=$(gh api "repos/$REPO/issues?state=open&labels=release-status&per_page=1" --jq '.[0].number // empty' 2>/dev/null)
  if [ -z "$n" ]; then
    gh api "repos/$REPO/labels" -f name=release-status -f color=0e8a16 >/dev/null 2>&1 || true
    n=$(gh api "repos/$REPO/issues" -f title="Release status" -f 'labels[]=release-status' \
      -f body="One line per release run, newest last." --jq .number 2>/dev/null)
  fi
  [ -n "$n" ] && gh api "repos/$REPO/issues/$n/comments" -f body="$line" >/dev/null 2>&1 || true
  [ "$1" = ok ] || {
    echo "::error::$line"
    exit 1
  }
}

read_ver() {
  if [ -f version.json ]; then
    jq -r '.version // empty' version.json
  else grep -m1 '^version:' pubspec.yaml | awk '{print $2}' | cut -d+ -f1 | tr -d "\"'"; fi
}

if [ "$MODE" = report ]; then
  VER=$(read_ver)
  if [ "$RUN_CONCLUSION" = success ]; then
    status ok "$RUN_NAME passed $RUN_URL"
    exit 0
  fi
  failed=$(gh api "repos/$REPO/actions/runs/$RUN_ID/jobs?per_page=100" \
    --jq '[.jobs[] | select(.conclusion=="failure") | .name + " / " + ([.steps[]? | select(.conclusion=="failure") | .name][0] // "?")] | join("; ")' 2>/dev/null)
  status FAILED "$RUN_NAME $RUN_CONCLUSION at ${failed:-unknown step} $RUN_URL"
fi

# mode=bump
OLD=$(read_ver)
# Bump only when main has changes since the last release; never rebuild an
# existing version in place. No release yet counts as changes.
TAG=$(gh api "repos/$REPO/releases/latest" --jq .tag_name 2>/dev/null)
if [ -n "$TAG" ]; then
  CHANGES=$(gh api "repos/$REPO/compare/$TAG...main" \
    --jq '[.commits[] | select(.commit.message | startswith("chore(release)") | not)] | length' 2>/dev/null) ||
    status FAILED "cannot compare main with last release $TAG"
  if [ "$CHANGES" = 0 ]; then
    VER="$OLD"
    status ok "skipped, no changes since $TAG"
    exit 0
  fi
fi
[[ "$OLD" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || status FAILED "cannot read version (got '$OLD') from version.json or pubspec.yaml"
IFS=. read -r MA MI PA <<<"$OLD"
VER="$MA.$MI.$((PA + 1))"
if [ -f version.json ]; then
  jq --arg v "$VER" '.version=$v' version.json >version.json.tmp && mv version.json.tmp version.json
else
  printf '{\n  "version": "%s"\n}\n' "$VER" >version.json
fi
[ "$(jq -r .version version.json)" = "$VER" ] || status FAILED "version.json not written"

git config user.name "rokct-release"
git config user.email "41898282+github-actions[bot]@users.noreply.github.com"
git add version.json
git commit -qm "chore(release): bump version to $VER [skip ci]" || status FAILED "nothing to commit"
git push -q origin HEAD:main || status FAILED "push to main refused (branch protection or PAT)"

for wf in release.yml play-deploy.yml; do
  if [ -f ".github/workflows/$wf" ]; then
    gh workflow run "$wf" --repo "$REPO" --ref main || status FAILED "could not start $wf"
  fi
done
status ok "bumped $OLD -> $VER, release and Play deploy started"
