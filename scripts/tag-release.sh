#!/usr/bin/env bash
#
# Creates a release tag, and — when a release moves both streams — creates the
# template and workflows tags in the one order that keeps `_commit` meaningful.
#
#   ./scripts/tag-release.sh v0.13.0                      template only
#   ./scripts/tag-release.sh workflows/v0.12.0            workflows only
#   ./scripts/tag-release.sh v0.13.0 workflows/v0.12.0    both streams
#   ./scripts/tag-release.sh --dry-run v0.13.0 workflows/v0.12.0
#
# Either stream can move alone. A change under .github/workflows/_*.yml with no
# template change alters nothing a repository generates, so it takes a workflows
# tag and a profile bump, and no template tag: cutting one would advance every
# repository's `_commit` to claim a template change that did not happen.
#
# WHY THE ORDER MATTERS. Copier records `_commit` in every generated repository's
# .copier-answers.yml, and renders it into the generated README as the template
# version. It gets that string from `git describe --tags --always`. When two tags
# sit on one commit, git keeps ONE of them, and the survivor decides what every
# repository generated from that commit claims to be:
#
#   both annotated    the LATER tagger date wins, so whichever tag was typed
#                     second — a difference of seconds — becomes the label
#   mixed kinds       the ANNOTATED tag wins outright, whatever the order
#   both lightweight  refname order wins, so `v*` beats `workflows/*`
#
# So this script tags the workflows stream first and the template stream second,
# and forces both to be annotated. Both halves are load-bearing: a lightweight
# template tag loses to an annotated workflows tag no matter when it was created,
# which is the case an ordering rule on its own cannot close.
#
# It then runs the same `git describe` copier will and refuses to leave tags
# behind that would label a repository with the wrong stream.
#
# The tags are created locally and NOT pushed. The command printed at the end
# pushes them AND creates a GitHub Release for each, in one chain.
#
# WHY THE RELEASE MATTERS, AND WHY IT IS IN THE SAME COMMAND. A pushed tag is
# repointable; a tag carrying a Release is marked immutable and is not. That is
# the same threat the SHA pins address (CVE-2025-30066), closed one layer
# earlier. Releasing was a separate manual step until now, which is exactly why
# it was skipped on every tag after the first: this repository had 26 tags and
# zero releases.
#
# Still printed rather than run, and now more deliberately than before: an
# immutable release cannot be edited or deleted afterwards, so the human gate
# before it goes out is worth more, not less.
#
# Exit codes:
#   0  tags created and verified, or --dry-run found nothing to object to
#   1  could not run: bad arguments, dirty tree, tag exists, behind origin
#   2  verification failed — `git describe` did not return the template tag.
#      Any tag this run created has been deleted.
#
# 1 and 2 are deliberately separate, as in harden-repo-settings.sh: "I could not
# tag" and "I tagged and it labels the wrong stream" need different responses.
set -Eeuo pipefail

usage() { echo "usage: $0 [--dry-run] [<template-version>] [workflows/<version>]"; }

DRY_RUN=0
TEMPLATE_TAG=""
WORKFLOWS_TAG=""

# Parsed without arrays: macOS still ships bash 3.2, where expanding an empty
# array under `set -u` is itself an error.
for arg in "$@"; do
  case "$arg" in
    --dry-run|-n) DRY_RUN=1 ;;
    -h|--help)    usage; exit 0 ;;
    -*)           echo "unknown option: $arg" >&2; usage >&2; exit 1 ;;
    *)
      # Sorted by NAME, not by position, so a workflows-only release does not
      # have to be passed as an empty first argument.
      case "$arg" in
        workflows/*)
          if [ -z "$WORKFLOWS_TAG" ]; then WORKFLOWS_TAG="$arg"; else
            echo "two workflows versions given: $arg" >&2; usage >&2; exit 1
          fi ;;
        *)
          if [ -z "$TEMPLATE_TAG" ]; then TEMPLATE_TAG="$arg"; else
            echo "two template versions given: $arg" >&2; usage >&2; exit 1
          fi ;;
      esac
      if false; then
        :
      fi
      ;;
  esac
done

if [ -z "$TEMPLATE_TAG" ] && [ -z "$WORKFLOWS_TAG" ]; then usage >&2; exit 1; fi

# The two streams are told apart by name, and the whole ordering rule assumes the
# arguments are in the streams the names claim. Swapping them would tag correctly
# and label backwards, with nothing downstream noticing.
if [ -n "$TEMPLATE_TAG" ]; then
  case "$TEMPLATE_TAG" in
    v[0-9]*) ;;
    *) echo "template version must look like v1.2.3, got '$TEMPLATE_TAG'" >&2; exit 1 ;;
  esac
fi
if [ -n "$WORKFLOWS_TAG" ]; then
  case "$WORKFLOWS_TAG" in
    workflows/v[0-9]*) ;;
    *) echo "workflows version must look like workflows/v1.2.3, got '$WORKFLOWS_TAG'" >&2; exit 1 ;;
  esac
fi

git rev-parse --git-dir >/dev/null 2>&1 || { echo "not a git repository" >&2; exit 1; }

# A tag naming a commit whose tree is not what was reviewed is worse than no tag:
# it is pinned, immutable by convention, and wrong.
if [ -n "$(git status --porcelain)" ]; then
  echo "working tree is dirty — commit or stash before tagging" >&2
  exit 1
fi

BRANCH="$(git rev-parse --abbrev-ref HEAD)"
HEAD_SHA="$(git rev-parse HEAD)"

# Tagging a commit that is not the merge you think it is produces a release built
# from a stale base, and every repository generated from it inherits that.
if git rev-parse --verify -q origin/main >/dev/null; then
  BEHIND="$(git rev-list --count HEAD..origin/main)"
  if [ "$BEHIND" -ne 0 ]; then
    echo "HEAD is $BEHIND commit(s) behind origin/main — pull before tagging" >&2
    exit 1
  fi
fi

for t in "$WORKFLOWS_TAG" "$TEMPLATE_TAG"; do
  [ -n "$t" ] || continue
  if git rev-parse --verify -q "refs/tags/$t" >/dev/null; then
    echo "tag already exists: $t" >&2
    echo "a published tag must never be repointed — pick the next version" >&2
    exit 1
  fi
done

# A workflows tag created onto a commit that ALREADY carries a template tag
# wins `git describe`: both annotated, and this one is newer. Every repository
# generated from that commit would then record the workflows tag as its template
# version — the bug the ordering rule exists to prevent, arriving by a different
# route because the template tag was cut in an earlier run.
if [ -z "$TEMPLATE_TAG" ]; then
  EXISTING_TEMPLATE="$(git tag --points-at "$HEAD_SHA" | grep -v '^workflows/' | head -1 || true)"
  if [ -n "$EXISTING_TEMPLATE" ]; then
    echo "refusing: $EXISTING_TEMPLATE already tags this commit" >&2
    echo "adding $WORKFLOWS_TAG now would win \`git describe\` and relabel it." >&2
    echo "tag both in one run instead, so the ordering holds." >&2
    exit 1
  fi
fi

# Derived BEFORE anything is created. This parsing failed once on BSD sed and
# exited after the tags existed, leaving them behind with no rollback: the
# rollback only covers verification. Everything that can fail belongs above the
# first mutation.
#
# `gh` with no host silently addresses github.com, so the printed command carries
# the host this repository's origin actually uses — see harden-repo-settings.sh,
# where the same assumption produced a 404 naming neither the host nor the cause.
ORIGIN_URL="$(git remote get-url origin 2>/dev/null || true)"
# No non-greedy operators: macOS ships BSD sed, which rejects `+?` outright.
HOST="$(printf '%s' "$ORIGIN_URL" | sed -E 's#^(https?://|ssh://)?([^@/]+@)?([^/:]+).*#\3#')"
SLUG="$(printf '%s' "${ORIGIN_URL%.git}" | sed -E 's#^.*[:/]([^/]+/[^/]+)$#\1#')"
if [ -z "$HOST" ] || [ -z "$SLUG" ]; then
  echo "could not read owner/repo and host from origin: '${ORIGIN_URL}'" >&2
  echo "the release command below would address the wrong server" >&2
  exit 1
fi

echo "branch:  $BRANCH"
echo "commit:  $(git log -1 --format='%h %s' "$HEAD_SHA")"
echo

if [ "$DRY_RUN" -eq 1 ]; then
  [ -n "$WORKFLOWS_TAG" ] && echo "would create (first):  $WORKFLOWS_TAG"
  [ -n "$TEMPLATE_TAG" ]  && echo "would create (last):   $TEMPLATE_TAG"
  echo
  echo "would then verify \`git describe --tags --always\` == ${TEMPLATE_TAG:-$WORKFLOWS_TAG}"
  exit 0
fi

CREATED=""
rollback() {
  for t in $CREATED; do
    git tag -d "$t" >/dev/null
    echo "rolled back: $t" >&2
  done
}

# Workflows first, template last — see the header. Both annotated, which the -a
# flag is not enough to guarantee on its own: `git tag -a` without -m opens an
# editor, and an empty message aborts the tag while this script carries on.
if [ -n "$WORKFLOWS_TAG" ]; then
  git tag -a "$WORKFLOWS_TAG" -m "$WORKFLOWS_TAG" "$HEAD_SHA"
  CREATED="$WORKFLOWS_TAG"
  echo "created: $WORKFLOWS_TAG (annotated)"
fi

if [ -n "$TEMPLATE_TAG" ]; then
  git tag -a "$TEMPLATE_TAG" -m "$TEMPLATE_TAG" "$HEAD_SHA"
  CREATED="$CREATED $TEMPLATE_TAG"
  echo "created: $TEMPLATE_TAG (annotated)"
fi
echo

# The check that makes the ordering a guarantee rather than a habit. This is the
# exact command copier runs to populate `_commit`.
# Whichever stream this release claims. For a workflows-only release that IS the
# workflows tag: nothing generates from this commit, because copier resolves to
# the latest tag parsing as PEP 440 and `workflows/vX.Y.Z` does not.
EXPECTED="${TEMPLATE_TAG:-$WORKFLOWS_TAG}"
DESCRIBED="$(git describe --tags --always "$HEAD_SHA")"
if [ "$DESCRIBED" != "$EXPECTED" ]; then
  echo "VERIFY FAILED: git describe returned '$DESCRIBED', expected '$EXPECTED'" >&2
  echo "generated repositories would record that as their template version." >&2
  rollback
  exit 2
fi
echo "verified: git describe --tags --always -> $DESCRIBED"
echo

# Built with `if`, not `$(test && echo)`. Under `set -e` a command substitution
# that exits non-zero inside an ASSIGNMENT takes the shell with it, so the
# convenient one-liner aborted every release that moved only one stream — after
# the tags were created and before the command to push them was printed.
PUSH="git push origin"
if [ -n "$WORKFLOWS_TAG" ]; then PUSH="$PUSH $WORKFLOWS_TAG"; fi
if [ -n "$TEMPLATE_TAG" ]; then PUSH="$PUSH $TEMPLATE_TAG"; fi

# One command per line, written to paste unchanged into bash or PowerShell: no
# `&&` or `\` continuations, no `VAR=x cmd` prefix (gh's -R HOST/OWNER/REPO and
# --hostname address the host instead), and no double quotes, which Windows
# PowerShell 5.1 splits apart when passing an argument to a native command.
echo "push and release - run each line in order, and stop if one fails:"
echo
echo "  ${PUSH}"
for t in "$WORKFLOWS_TAG" "$TEMPLATE_TAG"; do
  [ -n "$t" ] || continue
  # --verify-tag refuses if the tag is not on the remote, so running this before
  # the push fails cleanly instead of creating a release pointing at nothing.
  echo "  gh release create ${t} -R ${HOST}/${SLUG} --title ${t} --generate-notes --verify-tag"
done
echo "  gh api --hostname ${HOST} repos/${SLUG}/releases --jq '.[] | {tag_name, immutable}'"
echo
echo "the last line reports immutability; a release that is not immutable leaves"
echo "the tag repointable, which is the thing the release is for."
