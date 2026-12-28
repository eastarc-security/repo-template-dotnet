#!/usr/bin/env python3
"""Exercises scripts/bump_profile.py's rewrite against fixture text.

`rewrite` is pure so this needs no network and no `gh`. What it has to get
right is narrow but easy to break: change exactly two values, leave every
comment alone, quote the SHA, and never touch a key mentioned inside a comment.

The real profiles are more comment than value, so a rewrite that discarded
comments — which any YAML round-trip does — would pass a naive "the value
changed" assertion while destroying the reasoning the files exist to carry.
"""

from __future__ import annotations

import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "scripts"))

from bump_profile import rewrite  # noqa: E402

OLD_SHA = "1c59a31bc3b34376509474773f6589e0419039c1"
NEW_SHA = "9c67c0138b39e53ba6b0f5c5be6ec9edf9bd7c0d"
NEW_TAG = "workflows/v0.11.0"

FIXTURE = f'''# A comment that must survive.
workflow_repo: FlyS3c/example-template

# A SHA, not the tag. Mentions workflow_ref: in prose deliberately.
workflow_ref: "{OLD_SHA}"
allow_mutable_workflow_ref: false
# Also mentions workflow_version: in prose.
workflow_version: workflows/v0.5.0

ci_oidc: false
internal_package_prefixes:
  - "ACME."
'''


def main() -> int:
    failures: list[str] = []

    def check(label: str, ok: bool, detail: str = "") -> None:
        print(f"  {'OK  ' if ok else 'FAIL'}  {label}{'' if ok else f' — {detail}'}")
        if not ok:
            failures.append(label)

    out = rewrite(FIXTURE, NEW_SHA, NEW_TAG)

    check("workflow_ref repinned and quoted",
          f'workflow_ref: "{NEW_SHA}"' in out, "quoted form absent")
    check("workflow_version repinned",
          f"workflow_version: {NEW_TAG}" in out, "new tag absent")
    check("old SHA fully gone", OLD_SHA not in out, "old SHA still present")
    check("old version fully gone", "workflows/v0.5.0" not in out, "old tag still present")

    # The failure a value-only assertion would miss.
    for comment in ("# A comment that must survive.",
                    "# A SHA, not the tag. Mentions workflow_ref: in prose deliberately.",
                    "# Also mentions workflow_version: in prose."):
        check(f"comment preserved: {comment[:38]}…", comment in out, "comment lost")

    check("unrelated keys untouched",
          "ci_oidc: false" in out and '- "ACME."' in out, "other values changed")
    check("line count unchanged",
          len(out.splitlines()) == len(FIXTURE.splitlines()),
          f"{len(FIXTURE.splitlines())} -> {len(out.splitlines())}")

    # Only the two intended lines may differ.
    changed = [(a, b) for a, b in zip(FIXTURE.splitlines(), out.splitlines()) if a != b]
    check("exactly two lines changed", len(changed) == 2,
          f"{len(changed)} changed: {[b for _, b in changed]}")

    # A profile missing either key must raise, not silently no-op: a bump that
    # reports success while changing nothing is how a fleet stays on an old pin.
    for missing in ("workflow_ref", "workflow_version"):
        stripped = "\n".join(
            ln for ln in FIXTURE.splitlines() if not ln.startswith(f"{missing}:")
        )
        try:
            rewrite(stripped, NEW_SHA, NEW_TAG)
            check(f"missing {missing} raises", False, "returned instead of raising")
        except KeyError as exc:
            check(f"missing {missing} raises", exc.args[0] == missing, f"named {exc.args[0]}")

    print()
    if failures:
        print(f"{len(failures)} case(s) failed:")
        for f in failures:
            print(f"  - {f}")
        return 1
    print("all profile-bump rewrite cases behaved as specified")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
