#!/usr/bin/env bash
#
# Applies the Actions settings that have no file representation, to THIS
# repository. Nothing in the repo reveals whether they are on, which is why they
# are easy to forget and worth scripting. Run before going public:
#
#   ./scripts/harden-repo-settings.sh your-org/your-repo
#   ./scripts/harden-repo-settings.sh eastarc-security/repo-template-dotnet
#   ./scripts/harden-repo-settings.sh --dry-run eastarc-security/workflows
#
# --dry-run (-n) writes nothing. It reads each setting, prints what it is and
# what it should be, and exits 2 if any of them differ — so it can gate a
# pipeline, not just inform a human. Needs read access only.
#
# The host argument matters. WITHOUT IT `gh` uses its default, which is
# github.com — so on an Enterprise instance every call silently addresses the
# wrong server. It fails on a 404 rather than changing anything, but only
# because no repository of that name happens to exist there.
#
# Exit codes:
#   0  compliant (--dry-run), or applied (normal run)
#   1  could not run: bad arguments, gh missing, repository unreachable
#   2  --dry-run only: at least one setting differs
#
# 1 and 2 are deliberately separate. A single failure code would make "I could
# not check" and "it is not hardened" indistinguishable, and in a pipeline the
# wrong one of those gets ignored.
#
# Requires gh — admin rights to apply, read access to --dry-run. Settings for
# GENERATED repositories belong in Terraform instead, see "What this cannot do"
# in README.md.
set -Eeuo pipefail

usage() { echo "usage: $0 [--dry-run] <owner/repo> [host]"; }

DRY_RUN=0
REPO=""
HOST=""

# Parsed without arrays: macOS still ships bash 3.2, where expanding an empty
# array under `set -u` is itself an error.
for arg in "$@"; do
  case "$arg" in
    --dry-run|-n) DRY_RUN=1 ;;
    -h|--help)    usage; exit 0 ;;
    -*)           echo "unknown option: $arg" >&2; usage >&2; exit 1 ;;
    *)
      if   [[ -z "$REPO" ]]; then REPO="$arg"
      elif [[ -z "$HOST" ]]; then HOST="$arg"
      else echo "unexpected argument: $arg" >&2; usage >&2; exit 1
      fi
      ;;
  esac
done

if [[ -z "$REPO" ]]; then usage >&2; exit 1; fi

# Explicit argument wins; otherwise honour an exported GH_HOST; otherwise gh's
# own default. Exported so every `gh api` below inherits it.
if [[ -n "$HOST" ]]; then
  export GH_HOST="$HOST"
fi

command -v gh >/dev/null || { echo "gh not found" >&2; exit 1; }

# Resolve the repository before doing anything else. A wrong host reaches this
# line as a 404 on an unrelated server, and the error `gh` prints names neither
# the host nor the reason.
if ! gh api "repos/${REPO}" --jq .full_name >/dev/null 2>&1; then
  echo "cannot read ${REPO} on host '${GH_HOST:-github.com}'." >&2
  echo "Check the name, your admin rights, and the host argument." >&2
  exit 1
fi

VISIBILITY="$(gh api "repos/${REPO}" --jq .visibility)"

if [[ "$DRY_RUN" -eq 1 ]]; then
  echo "==> checking ${REPO} on ${GH_HOST:-github.com} (${VISIBILITY}, read-only)"
else
  echo "==> hardening ${REPO} on ${GH_HOST:-github.com} (${VISIBILITY})"
fi
echo

DRIFT=0

# Reports one setting and records whether it differs. Every caller goes through
# this rather than echoing directly, so a setting cannot be printed without its
# result being counted.
compare() {
  local name="$1" current="$2" desired="$3"
  if [[ "$current" == "$desired" ]]; then
    printf '  ok      %-34s %s\n' "$name" "$current"
  else
    DRIFT=1
    printf '  DRIFT   %-34s %s -> %s\n' "$name" "$current" "$desired"
  fi
}

# 1. GITHUB_TOKEN defaults to read-only. Protects any workflow added later that
# forgets a `permissions:` block — including one added by a pull request.
# can_approve_pull_request_reviews=false stops Actions satisfying its own review
# requirement.
read -r CUR_PERMS CUR_APPROVE <<<"$(gh api "repos/${REPO}/actions/permissions/workflow" \
  --jq '.default_workflow_permissions + " " + (.can_approve_pull_request_reviews|tostring)')"
compare "default_workflow_permissions"     "$CUR_PERMS"   "read"
compare "can_approve_pull_request_reviews" "$CUR_APPROVE" "false"

# 2. Fork pull requests require approval from ALL external contributors. The
# default gates only first-time ones, and this repo's CI executes scripts from
# the PR's own checkout.
#
# Applied ONLY to a public repository. Nothing else can be forked by an outside
# contributor, so the setting has no meaning — and the API returns 422 rather
# than ignoring it, which aborts this script under `set -e`.
#
# Tested as "is public" rather than "is not private": the 422 says "not allowed
# for private repositories" but INTERNAL repositories are refused by it too, so
# excluding only `private` still fails on every internal repo. Public is the one
# state where forking by outsiders is possible, and it is the condition that
# stays correct if another visibility is ever added.
if [[ "$VISIBILITY" != "public" ]]; then
  printf '  n/a     %-34s not forkable while %s\n' "fork_pr_approval_policy" "$VISIBILITY"
else
  CUR_FORK="$(gh api "repos/${REPO}/actions/permissions/fork-pr-contributor-approval" \
    --jq '.approval_policy')"
  compare "fork_pr_approval_policy" "$CUR_FORK" "all_external_contributors"
fi

echo
if [[ "$DRY_RUN" -eq 1 ]]; then
  if [[ "$DRIFT" -eq 1 ]]; then
    echo "==> NOT hardened. Re-run without --dry-run to apply."
    exit 2
  fi
  echo "==> hardened. Nothing to change."
  exit 0
fi

# Applied unconditionally rather than only where drift was reported: every call
# here is idempotent, and re-asserting a value costs nothing next to the chance
# of skipping one because a read misparsed.
echo "==> applying"
gh api -X PUT "repos/${REPO}/actions/permissions/workflow" \
  -F default_workflow_permissions=read \
  -F can_approve_pull_request_reviews=false >/dev/null
echo "  default GITHUB_TOKEN permissions: read-only"

if [[ "$VISIBILITY" != "public" ]]; then
  echo "  fork PR approval: SKIPPED (repository is ${VISIBILITY})"
  echo "    Not applicable until the repository is public. RE-RUN THIS SCRIPT"
  echo "    immediately after changing visibility, or forks run CI unapproved."
else
  gh api -X PUT "repos/${REPO}/actions/permissions/fork-pr-contributor-approval" \
    -f approval_policy=all_external_contributors >/dev/null
  echo "  fork PR approval: all external contributors"
fi

# Verify — never trust a write without reading it back.
echo
echo "==> resulting settings"
gh api "repos/${REPO}/actions/permissions/workflow" \
  --jq '"  default_workflow_permissions: " + .default_workflow_permissions
        + "\n  can_approve_pull_request_reviews: " + (.can_approve_pull_request_reviews|tostring)'
if [[ "$VISIBILITY" != "public" ]]; then
  echo "  fork_pr_approval_policy: n/a while ${VISIBILITY}"
else
  gh api "repos/${REPO}/actions/permissions/fork-pr-contributor-approval" \
    --jq '"  fork_pr_approval_policy: " + .approval_policy'
fi

cat <<'EOF'

==> still manual (no API, or deliberately a human decision)

  - Visibility. Making this repository public exposes its FULL history, not just
    the current tree. Verified clean of secrets and client identifiers, but that
    is a point-in-time check — re-run it before flipping.
  - Branch protection / required status checks: an organization ruleset.
  - Secret scanning + push protection: an organization security configuration.

  Do NOT add GASA as a workflow here once public — its findings report would be
  public too, disclosing weaknesses before they are fixed. Run it from a
  workstation instead.
EOF
