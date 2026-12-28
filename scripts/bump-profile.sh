#!/usr/bin/env bash
#
# Launcher. All logic lives in bump_profile.py, so this file and its .ps1
# counterpart carry nothing that could disagree with each other.
set -Eeuo pipefail

# Resolve Python by RUNNING it, not looking it up: on Windows `python3` is often
# the Store app-execution alias, present on PATH but not a working interpreter.
# The probe imports yaml too, so it picks one that can actually run the script.
for candidate in python3 python "py -3"; do
  if $candidate -c 'import sys, yaml; sys.exit(0 if sys.version_info >= (3, 10) else 1)' >/dev/null 2>&1; then
    exec $candidate "$(dirname "$0")/bump_profile.py" "$@"
  fi
done
echo "no Python 3.10+ with PyYAML found (tried python3, python, py -3)" >&2
exit 1
