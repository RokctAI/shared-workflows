#!/usr/bin/env bash
# What a release tells people, in plain words (agent queue item 421).
#
#   plain_notes.sh notes v1.2.49       the text of docs/releases/v1.2.49.md, without its
#                                      title, its opening lines and the name under it;
#                                      fails when the repo has no such file
#   plain_notes.sh short < notes       the same for the Play Store: only the list, whole
#                                      lines, at most 500 characters
#   plain_notes.sh tidy < notes        notes a writer made: drops "No new features were
#                                      identified ..." and every heading left empty
#
# bash and awk only: the frappe release container has no python3.
set -euo pipefail

LIMIT=500

notes() {
  local version="${1#v}" file text
  version="${version%%-*}" # v1.2.49-rc1 reads v1.2.49.md
  file="docs/releases/v${version}.md"
  [ -f "$file" ] || return 1
  # From the first heading below the title, or the first point, to the last point.
  text=$(tr -d '\r' < "$file" | awk '
    !on && (/^##+ / || /^[-*] /) { on = 1 }
    on { line[++n] = $0; if (/^[-*] / || /^[ \t]+[^ \t]/) last = n }
    END { for (i = 1; i <= last; i++) print line[i] }')
  [ -n "$text" ] || return 1
  printf '%s\n' "$text"
}

short() {
  tr -d '\r' | awk '/^[-*] /' |
    sed -E 's/^[-*] +/- /; s/\*\*//g; s/`//g; s/ ?\(\[[0-9a-f]{7,40}\]\([^)]*\)\)//g; s/\[([^]]*)\]\([^)]*\)/\1/g' |
    awk -v limit="$LIMIT" -v more="- And more." '
      { line[++n] = $0; size += length($0) + 1 }
      END {
        if (size <= limit) { for (i = 1; i <= n; i++) print line[i]; exit }
        room = limit - length(more) - 1
        for (i = 1; i <= n && used + length(line[i]) + 1 <= room; i++) { print line[i]; used += length(line[i]) + 1 }
        if (i == 1) { s = substr(line[1], 1, room - 3); sub(/ [^ ]*$/, "", s); print s "..." }
        print more
      }'
}

tidy() {
  tr -d '\r' | awk '
    {
      said = tolower($0)
      if (said ~ /^[ \t*-]*no( new| notable| significant| user-facing)* (breaking changes?|features?|bug fixes|fixes|performance improvements?|improvements|changes)( or [a-z ]+)? (were|was|have been|are|in) /) next
    }
    /^###+ / { head = $0; next }
    /^(---|<details|\*\*(Authors|Reviewers):)/ { head = "" }
    head != "" && /[^ \t]/ { print head; print ""; head = "" }
    head == "" { print }'
}

case "${1:-}" in
  notes) notes "${2:?the version tag}" ;;
  short) short ;;
  tidy) tidy ;;
  *)
    echo "usage: plain_notes.sh notes <tag> | short | tidy" >&2
    exit 2
    ;;
esac
