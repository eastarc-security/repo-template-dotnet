#!/usr/bin/env bash
#
# THE REPOINT PROOF. Changing only workflow_repo / workflow_ref /
# workflow_version in a profile must repoint a generated repo's caller and change
# NOTHING ELSE — the basis of the split-later plan. Fails quietly if those stop
# being recorded answers, which is why it asserts on the diff.
#
#   ./tests/repoint-proof.sh
#
set -Eeuo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

command -v copier >/dev/null || { echo "copier not found: uv tool install copier (or pipx install copier)" >&2; exit 1; }

# Tags HEAD ephemerally because a repo generated from an untagged commit cannot
# be updated: Copier records `_commit` from `git describe`, and `v0.13.0-1-gabc`
# is not a checkout-able ref. Lets this test exercise THIS commit, not the last
# release.
WORK="$(mktemp -d)"
EPHEMERAL_TAG="repoint-proof-$$"
cleanup() {
  rm -rf "$WORK"
  git tag -d "$EPHEMERAL_TAG" >/dev/null 2>&1 || true
}
trap cleanup EXIT

if [[ -n "$(git status --porcelain)" ]]; then
  echo "note: working tree is dirty; the ephemeral tag captures committed state only." >&2
fi

git tag -f "$EPHEMERAL_TAG" HEAD >/dev/null
VCS_REF="${VCS_REF:-$EPHEMERAL_TAG}"

BEFORE_SHA=1111111111111111111111111111111111111111
AFTER_SHA=2222222222222222222222222222222222222222

# The two profiles differ ONLY in the repoint values. Everything else is held
# identical, so any other file that moves is a genuine failure rather than noise.
make_profile() { # $1 = output path, $2 = workflow_repo, $3 = workflow_ref, $4 = workflow_version
  sed -e "s|^workflow_repo:.*|workflow_repo: $2|" \
      -e "s|^workflow_ref:.*|workflow_ref: \"$3\"|" \
      -e "s|^workflow_version:.*|workflow_version: $4|" \
      profiles/example.yml > "$1"
}

make_profile "$WORK/before.yml" "before-org/platform-workflows" "$BEFORE_SHA" "workflows/v1.0.0"
make_profile "$WORK/after.yml"  "after-org/renamed-workflows"   "$AFTER_SHA"  "workflows/v2.0.0"

# ABSOLUTE template path, never ".": Copier records it verbatim as `_src_path`,
# and a relative one is later resolved against the GENERATED repo.
echo "==> generating at the BEFORE profile"
copier copy --quiet --vcs-ref "$VCS_REF" \
  --data project_name=repoint-probe \
  --data project_description="Repoint proof fixture" \
  --data owning_team=@your-org/platform \
  --data dotnet_flavor=net \
  --data dotnet_toolchain=dotnet \
  --data packaging=none \
  --data scaffold_skeleton=true \
  --data-file "$WORK/before.yml" \
  "$REPO_ROOT" "$WORK/app" </dev/null

git -C "$WORK/app" init -q
git -C "$WORK/app" add -A
git -C "$WORK/app" -c user.email=t@example.invalid -c user.name=test commit -qm generated

echo "==> repointing (profile change only, same template version)"
# The same ref on both sides holds the template version constant, so the only
# possible source of change is the answers.
( cd "$WORK/app" && copier update --quiet --defaults --vcs-ref "$VCS_REF" \
    --data-file "$WORK/after.yml" </dev/null )

CHANGED="$(git -C "$WORK/app" status --porcelain | awk '{print $2}' | sort)"
# Every file that legitimately references the workflow location, and no others.
# dependabot.yml is here because its ignore rule stops Dependabot bumping the
# pipeline pin, so it MUST follow a rename or it starts fighting `copier update`.
EXPECTED="$(printf '%s\n' \
  ".copier-answers.yml" \
  ".github/dependabot.yml" \
  ".github/workflows/ci.yml" \
  "README.md" | sort)"

echo
echo "==> files changed by the repoint:"
echo "$CHANGED" | sed 's/^/     /'

if [[ "$CHANGED" != "$EXPECTED" ]]; then
  echo
  echo "FAIL: the repoint changed a different set of files than expected." >&2
  echo "expected:" >&2; echo "$EXPECTED" | sed 's/^/     /' >&2
  echo >&2
  echo "A WIDER diff means the split is no longer a configuration change." >&2
  echo "A NARROWER diff is worse: it means the repoint silently did not apply." >&2
  echo >&2
  git -C "$WORK/app" --no-pager diff >&2
  exit 1
fi

# The file list being right is not enough — assert the caller actually points
# somewhere new. A no-op update would also touch zero unexpected files.
CALLER="$WORK/app/.github/workflows/ci.yml"
grep -q "after-org/renamed-workflows" "$CALLER" \
  || { echo "FAIL: caller does not reference the new workflow_repo" >&2; exit 1; }
grep -q "@${AFTER_SHA}" "$CALLER" \
  || { echo "FAIL: caller does not reference the new workflow_ref" >&2; exit 1; }
grep -q "# workflows/v2.0.0" "$CALLER" \
  || { echo "FAIL: caller comment does not show the new workflow_version" >&2; exit 1; }
grep -q "$BEFORE_SHA" "$CALLER" \
  && { echo "FAIL: caller still references the OLD ref" >&2; exit 1; }

echo
echo "==> caller now reads:"
grep 'uses:' "$CALLER" | sed 's/^/     /'
echo
echo "PASS: repoint changed exactly the 4 workflow-source files, and nothing else."
