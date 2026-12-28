#!/usr/bin/env python3
"""Check that every profile declares every Tier 2 answer.

Why this exists: Copier does not prompt for a question whose value is supplied,
which is what keeps Tier 2 answers invisible. A Tier 2 answer MISSING from the
example profile therefore does not fail loudly — it silently becomes a wizard
prompt, quietly breaking the "the wizard only asks Tier 1 questions" property.

Drift in this direction is easy and produces no symptom at generation time, so
it accumulates unnoticed: adding a Tier 2 question to copier.yml and forgetting
the profile costs nothing until someone runs the wizard. This check turns that
into a failed build.

Every profile is checked, not only the example. The example is the one kept
complete by habit; the real profile is the one that generates repositories.

Run locally:

    python3 tests/check_profiles.py
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

import yaml

# These scripts print em-dashes. On Windows sys.stdout falls back to the locale
# codepage (cp1252) whenever it is not a terminal, so redirecting or piping the
# output mangles them. Harmless everywhere else, since UTF-8 is already the default.
sys.stdout.reconfigure(encoding="utf-8")

REPO_ROOT = Path(__file__).resolve().parent.parent
COPIER_YML = REPO_ROOT / "copier.yml"
PROFILES_DIR = REPO_ROOT / "profiles"

# Which answers are Tier 2 is expressed only in copier.yml's section banners, so
# this parser has to read them. Matched loosely — the phrase anywhere in a comment
# line — so reformatting the banner does not break the check. A comment a tool
# parses is structure, not prose: reword the PHRASES below only together.
# "not Tier 1" excludes the file header, which names all three tiers in one
# line; a section banner names exactly one.
TIER2_START = re.compile(r"^#(?!.*Tier 1).*Tier 2\b.*$", re.M)
TIER2_END = re.compile(r"^#.*Computed values\b.*$", re.M)


def tier2_answers() -> list[str]:
    """Answer names declared in the Tier 2 section of copier.yml."""
    text = COPIER_YML.read_text(encoding="utf-8")
    start, end = TIER2_START.search(text), TIER2_END.search(text)
    if not start or not end:
        sys.exit(
            f"Could not locate the Tier 2 section in {COPIER_YML.name}.\n"
            f"This check keys off comment lines mentioning 'Tier 2' and "
            f"'Computed values' — if those phrases were dropped, update this script."
        )
    block = text[start.end():end.start()]
    return re.findall(r"^([a-z_][a-z0-9_]*):$", block, re.M)


def main() -> int:
    declared = tier2_answers()
    if not declared:
        sys.exit("No Tier 2 answers found — the parser is probably broken.")

    profiles = sorted(PROFILES_DIR.glob("*.yml"))
    if not profiles:
        # A glob matching nothing would otherwise report success having checked
        # nothing, which is the failure this whole script exists to prevent.
        sys.exit(f"No profiles found in {PROFILES_DIR.relative_to(REPO_ROOT)}/.")

    failed = False
    for path in profiles:
        rel = path.relative_to(REPO_ROOT).as_posix()
        profile = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        missing = [a for a in declared if a not in profile]
        extra = [k for k in profile if k not in declared]

        if missing:
            failed = True
            print(f"FAIL: {rel} is missing {len(missing)} of {len(declared)} "
                  f"Tier 2 answers:\n")
            for a in missing:
                print(f"  - {a}")
            print(
                "\nAn absent answer does not error — it becomes a wizard prompt, so a "
                "fresh `copier copy` starts asking questions that should be invisible.\n"
                "Add each one with a comment explaining the choice.\n"
            )

        if extra:
            failed = True
            print(f"FAIL: {rel} declares values that are not Tier 2 answers:\n")
            for k in extra:
                print(f"  - {k}")
            print(
                "\nCopier ignores unknown keys in a data file, so a typo here fails "
                "silently and the intended value never takes effect.\n"
            )

        if not missing and not extra:
            print(f"OK: all {len(declared)} Tier 2 answers present in {rel}")

    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
