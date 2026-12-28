#!/usr/bin/env bash
#
# Regenerate the committed examples under examples/ — generated output, checked
# in so someone can read what the paved road produces without installing
# anything. CI fails if the result differs from what is committed.
#
# If CI reports drift: run this and commit the result. The diff IS the fix.
#
#   ./scripts/regenerate-examples.sh
#
set -Eeuo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$REPO_ROOT"

command -v copier >/dev/null || { echo "copier not found: uv tool install copier (or pipx install copier)" >&2; exit 1; }

# Resolve Python by RUNNING it, not looking it up: on Windows `python3` is often
# the Store app-execution alias, present on PATH but not a working interpreter.
PY=""
for candidate in python3 python "py -3"; do
  if $candidate -c 'import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)' >/dev/null 2>&1; then
    PY="$candidate"; break
  fi
done
[ -n "$PY" ] || { echo "no Python 3.9+ interpreter found (tried python3, python, py -3)" >&2; exit 1; }

# Generate from the WORKING TREE state, not the latest tag. On a pull request the
# point is to see what the proposed template change produces; --vcs-ref HEAD is
# what makes the check test the change rather than the last release.
VCS_REF="${VCS_REF:-HEAD}"

# name:flavor:toolchain — add a row to cover another generation shape.
#
# Keep names short. The non-SDK example builds into
# <name>/tests/<Namespace>.Tests/bin/Release/, and one NUnit support assembly has
# a 31-character filename; on a deep checkout that can cross the 260-character
# MAX_PATH, at which point test discovery silently finds nothing.
EXAMPLES=(
  "dotnet-minimal:net:dotnet"
  "dotnet-legacy:netframework-legacy:msbuild"
)

for entry in "${EXAMPLES[@]}"; do
  name="${entry%%:*}"
  rest="${entry#*:}"
  flavor="${rest%%:*}"
  toolchain="${rest##*:}"
  dest="examples/${name}"

  echo "==> regenerating ${dest} (flavor=${flavor}, toolchain=${toolchain})"
  rm -rf "${dest}"

  copier copy --quiet --vcs-ref "${VCS_REF}" \
    --data project_name="${name}" \
    --data project_description="Example output of the paved-road template" \
    --data owning_team=@your-org/platform \
    --data dotnet_flavor="${flavor}" \
    --data dotnet_toolchain="${toolchain}" \
    --data packaging=none \
    --data scaffold_skeleton=true \
    --data-file profiles/example.yml \
    "$REPO_ROOT" "${dest}" </dev/null

  # Normalize the two values that vary by environment and commit, rather than by
  # template content. Without this the check fails on every pull request:
  #
  #   _src_path  absolute path of the template checkout — differs per machine
  #   _commit    `v0.12.0` when HEAD is tagged, but `v0.12.0-1-gabc1234` on any
  #              later commit, and on a DIRTY tree Copier snapshots into a
  #              throwaway commit whose hash changes on every single run
  #
  # Neither value is confined to the answers file — the generated README embeds
  # both — so replace each literal everywhere it appears. That keeps this robust
  # as more files come to report where they came from.
  $PY - "${dest}" <<'PY'
import pathlib, re, sys

dest = pathlib.Path(sys.argv[1])
answers = dest / ".copier-answers.yml"
PLACEHOLDER = "<normalized for the committed example>"

answers_text = answers.read_text(encoding="utf-8")


def recorded(key):
    m = re.search(rf"^{key}:\s*(.+)$", answers_text, re.M)
    return m.group(1).strip() if m else None


commit = recorded("_commit")
src_path = recorded("_src_path")

for path in sorted(p for p in dest.rglob("*") if p.is_file()):
    # open(..., newline="") rather than read_text/write_text, for two reasons:
    # it disables universal-newline translation, and Path.read_text() only grew a
    # newline argument in Python 3.13. Without it a Windows run reads \r\n as \n and
    # writes \n back as os.linesep, so every file touched here silently becomes CRLF
    # while untouched files keep whatever copier wrote — a mixed-line-ending diff that
    # fails the drift check for reasons unrelated to the template.
    try:
        with path.open("r", encoding="utf-8", newline="") as fh:
            text = fh.read()
    except UnicodeDecodeError:
        continue  # binary file; nothing to normalize
    original = text
    for value in (commit, src_path):
        if value:
            text = text.replace(value, PLACEHOLDER)
    if path == answers:
        # [^\r\n]* rather than .*$ — with newline="" a CRLF file would otherwise have
        # its \r eaten by `.` and the line terminator rewritten.
        text = re.sub(r"^_src_path:[^\r\n]*", f"_src_path: {PLACEHOLDER}", text, flags=re.M)
    if text != original:
        with path.open("w", encoding="utf-8", newline="") as fh:
            fh.write(text)
PY
done

echo "==> done"
