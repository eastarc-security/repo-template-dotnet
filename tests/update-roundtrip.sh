#!/usr/bin/env bash
#
# Generate at template version A, change the template, update to version B —
# a real template delta, not an answer repoint (that is repoint-proof.sh).
#
# Asserts: the update succeeds, the change lands, untouched files stay untouched,
# a LOCAL edit far from the change survives, a deliberate DELETION stays deleted,
# and nothing is left half-merged.
# The local-edit one matters most: if update stopped re-applying them, developers
# would silently lose work on every update.
#
#   ./tests/update-roundtrip.sh
#
set -Eeuo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
command -v copier >/dev/null || { echo "copier not found: uv tool install copier (or pipx install copier)" >&2; exit 1; }

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

# Work from a CLONE, so the test can commit and tag freely without touching the
# real repository. The clone carries history and tags, which Copier needs.
TPL="$WORK/template"
git clone -q "$REPO_ROOT" "$TPL"
cd "$TPL"
git config user.email test@example.invalid
git config user.name "roundtrip test"

# Both versions get real tags: a repo generated from an untagged commit records
# a `git describe` string that is not a checkout-able ref, and can never update.
git tag -f roundtrip-a HEAD >/dev/null

APP="$WORK/app"
echo "==> generating at version A"
copier copy --quiet --vcs-ref roundtrip-a \
  --data project_name=roundtrip-probe \
  --data project_description="Update roundtrip fixture" \
  --data owning_team=@your-org/platform \
  --data dotnet_flavor=net \
  --data dotnet_toolchain=dotnet \
  --data packaging=none \
  --data scaffold_skeleton=true \
  --data-file "$TPL/profiles/example.yml" \
  "$TPL" "$APP" </dev/null

cd "$APP"
git init -q .
git config user.email test@example.invalid
git config user.name "roundtrip test"
git add -A && git commit -qm "generated at A"

# A developer's own work, deliberately far from what the template will change.
printf '\n## Local notes\n\nAdded by the team, not the template.\n' >> README.md
mkdir -p src/RoundtripProbe
printf 'namespace RoundtripProbe;\npublic static class Local { }\n' > src/RoundtripProbe/Local.cs

# A skeleton file the team deleted on purpose. Copier extracts deletions by
# diffing the project tree against a re-render of version A and unions them into
# `exclude` for the update, so a COMMITTED deletion must not come back. The
# comparison reads the index, which is why this stages rather than a bare `rm`.
# Were this to regress, every generated repo would pay a recurring cost to keep
# the skeleton gone, on every routine version bump.
git rm -q src/RoundtripProbe/ServiceInfo.cs

git add -A && git commit -qm "local work"

BEFORE_CI="$(sha1sum .github/workflows/ci.yml 2>/dev/null || shasum .github/workflows/ci.yml)"

echo "==> changing the template, tagging version B"
cd "$TPL"
MARKER="ROUNDTRIP-MARKER-$$"
printf '\n<!-- %s -->\n' "$MARKER" >> "template/.github/pull_request_template.md.jinja"
git add -A && git commit -qm "template change for B"
git tag -f roundtrip-b HEAD >/dev/null

echo "==> updating the generated repo to version B"
cd "$APP"
copier update --quiet --defaults --vcs-ref roundtrip-b \
  --data-file "$TPL/profiles/example.yml" </dev/null

fail() { echo; echo "FAIL: $1" >&2; git --no-pager diff >&2 || true; exit 1; }

# 1. the template change landed
grep -q "$MARKER" .github/pull_request_template.md \
  || fail "the version B template change did not reach .github/pull_request_template.md"

# 2. the local edits survived
grep -q "Added by the team, not the template." README.md \
  || fail "a local README edit was lost by the update"
[[ -f src/RoundtripProbe/Local.cs ]] \
  || fail "a locally added file was removed by the update"

# 2b. a deliberate deletion stayed deleted
[[ ! -e src/RoundtripProbe/ServiceInfo.cs ]] \
  || fail "a deliberately deleted skeleton file was resurrected by the update"

# 3. unrelated generated files did not move
AFTER_CI="$(sha1sum .github/workflows/ci.yml 2>/dev/null || shasum .github/workflows/ci.yml)"
[[ "${BEFORE_CI%% *}" == "${AFTER_CI%% *}" ]] \
  || fail "ci.yml changed, but version B only touched the pull request template"

# 4. nothing left half-merged — conflict markers are valid text and commit fine.
if grep -rIlq '^<<<<<<< ' . --exclude-dir=.git 2>/dev/null; then
  fail "conflict markers were left in the working tree"
fi
if find . -name '*.rej' -not -path './.git/*' | grep -q .; then
  fail ".rej files were left behind"
fi

# 5. the recorded version advanced
grep -q '^_commit: roundtrip-b$' .copier-answers.yml \
  || fail "_commit did not advance to roundtrip-b"

echo
echo "==> files changed by the update:"
git status --porcelain | sed 's/^/     /'
echo
echo "PASS: template change applied, local work preserved, nothing half-merged."
