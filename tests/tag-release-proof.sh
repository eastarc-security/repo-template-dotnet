#!/usr/bin/env bash
#
# Proves the tag ordering tag-release.sh enforces actually decides what copier
# records, and that the script refuses the orders that get it wrong.
#
# WHY THIS NEEDS A TEST RATHER THAN A COMMENT. `git describe` picks ONE tag when
# two sit on a commit, and which one depends on the tagger DATE — so a manual
# check run in a single second sees the tie broken by refname instead, where `v*`
# beats `workflows/*` and everything looks correct. The failure only appears when
# the tags are minutes or days apart, which is every real release.
#
# What is recorded is not cosmetic: copier writes `git describe` into
# .copier-answers.yml as `_commit` and renders it into the generated README, so
# the losing stream becomes what every repository generated from that commit
# claims to be.
#
#   ./tests/tag-release-proof.sh
set -Eeuo pipefail

SCRIPT="$(cd "$(dirname "$0")/.." && pwd)/scripts/tag-release.sh"
WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

failures=0
check() {
  if [ "$2" = "$3" ]; then
    printf '  OK    %s\n' "$1"
  else
    printf '  FAIL  %s — expected %s, got %s\n' "$1" "$3" "$2"
    failures=$((failures + 1))
  fi
}

fresh() {
  rm -rf "$WORK/r"; mkdir -p "$WORK/r"; cd "$WORK/r"
  git init -q .; git config user.email t@t; git config user.name t
  # The printed release command carries the host and owner/repo taken from
  # origin, so the fixture needs one.
  git remote add origin https://github.com/eastarc-security/repo-template-dotnet.git
  mkdir -p scripts; cp "$SCRIPT" scripts/; chmod +x scripts/tag-release.sh
  echo a > f; git add -A; git commit -qm base
}

# --- the tie-break itself ----------------------------------------------------
# Dates set explicitly: the whole point is that same-second tags do NOT show it.
fresh
GIT_COMMITTER_DATE="2026-01-01T00:00:00" git tag -a v1.0.0 -m v1.0.0
GIT_COMMITTER_DATE="2026-01-02T00:00:00" git tag -a workflows/v1.0.0 -m workflows/v1.0.0
check "template first loses to a later workflows tag" \
  "$(git describe --tags --always HEAD)" "workflows/v1.0.0"

fresh
GIT_COMMITTER_DATE="2026-01-01T00:00:00" git tag -a workflows/v1.0.0 -m workflows/v1.0.0
GIT_COMMITTER_DATE="2026-01-02T00:00:00" git tag -a v1.0.0 -m v1.0.0
check "workflows first, template last — template wins" \
  "$(git describe --tags --always HEAD)" "v1.0.0"

# A lightweight template tag loses to an annotated workflows tag whatever the
# order, which is why the script forces -a rather than only sequencing.
fresh
GIT_COMMITTER_DATE="2026-01-01T00:00:00" git tag -a workflows/v1.0.0 -m workflows/v1.0.0
git tag v1.0.0   # lightweight, created LAST
check "a lightweight template tag loses even created last" \
  "$(git describe --tags --always HEAD)" "workflows/v1.0.0"

# --- what the script does about it -------------------------------------------
fresh
./scripts/tag-release.sh v1.0.0 workflows/v1.0.0 >/dev/null
check "both streams in one run: template wins" \
  "$(git describe --tags --always HEAD)" "v1.0.0"
check "the workflows tag is annotated" \
  "$(git cat-file -t "$(git rev-parse workflows/v1.0.0)")" "tag"
check "the template tag is annotated" \
  "$(git cat-file -t "$(git rev-parse v1.0.0)")" "tag"

fresh
./scripts/tag-release.sh workflows/v1.0.0 >/dev/null
check "workflows-only release succeeds" "$(git describe --tags --always HEAD)" "workflows/v1.0.0"

# The order that would relabel an already-released commit.
fresh
git tag -a v1.0.0 -m v1.0.0
set +e; ./scripts/tag-release.sh workflows/v1.0.0 >/dev/null 2>&1; rc=$?; set -e
check "refuses a workflows tag onto an already-template-tagged commit" "$rc" "1"
check "and creates nothing" "$(git tag -l 'workflows/*' | wc -l | tr -d ' ')" "0"

# --- the release step, for every shape ---------------------------------------
# A pushed tag is repointable; a tag carrying a Release is immutable. Releasing
# was a separate manual step until it was wired in here, which is why this
# repository reached 26 tags and zero releases. Asserted per shape because the
# one-stream shapes broke once while the two-stream shape kept working: a
# command substitution that exits non-zero inside an assignment takes `set -e`
# with it, and only the shape with an empty tag hits that.
for shape in "v1.0.0" "workflows/v1.0.0" "v1.0.0 workflows/v1.0.0"; do
  fresh
  # shellcheck disable=SC2086 -- deliberate word splitting: the shape IS the arguments
  out="$(./scripts/tag-release.sh $shape 2>&1)" || out="SCRIPT FAILED: $out"
  for tag in $shape; do
    # Host and command asserted TOGETHER. Checking for the host anywhere in the
    # output passes on the trailing `gh api` line even when the release command
    # has lost it — and `gh` with no host silently addresses github.com.
    case "$out" in
      *"gh release create $tag -R github.com/eastarc-security/repo-template-dotnet "*) ok=0 ;;
      *) ok=1 ;;
    esac
    check "[$shape] releases $tag against the host from origin" "$ok" "0"
  done
  case "$out" in
    *"--verify-tag"*) ok=0 ;;
    *) ok=1 ;;
  esac
  check "[$shape] the release refuses an unpushed tag" "$ok" "0"

  # The commands are pasted into PowerShell as often as bash. Each of these
  # broke a real release there: `&&` and `\` do not continue a line in Windows
  # PowerShell, `VAR=x cmd` is not a command at all, and 5.1 splits an argument
  # that contains double quotes before the native command sees it.
  cmds="$(printf '%s\n' "$out" | sed -n '/^push and release/,$p' | grep '^  ' || true)"
  bad="$(printf '%s\n' "$cmds" | grep -E '&&|\\$|(^|[[:space:]])[A-Z_]+=|"' || true)"
  check "[$shape] prints commands that paste into PowerShell" "${bad:-none}" "none"
done

# --- arguments are read by name, not position --------------------------------
fresh
./scripts/tag-release.sh workflows/v1.0.0 v1.0.0 >/dev/null
check "arguments in either order still tag correctly" \
  "$(git describe --tags --always HEAD)" "v1.0.0"

echo
if [ "$failures" -ne 0 ]; then
  echo "$failures check(s) failed"
  exit 1
fi
echo "tag ordering behaves as the script claims"
