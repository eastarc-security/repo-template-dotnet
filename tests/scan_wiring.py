#!/usr/bin/env python3
"""Assert the SAST and SCA workflows are wired to the shared scan action correctly,
and that _dotnet-ci.yml's lockfile check runs and re-resolves first.

Both delegate scanning to `eastarc-security/workflows/semgrep-scan`, which removed the
duplicated exit-code handling but introduced two new ways to be quietly wrong:

  step coverage   _semgrep.yml picks a step from the EVENT and the EDITION, which
                  are independent, so it needs one step per combination. A gap
                  means no scan runs and the job still reports success — the
                  check is present, green, and enforcing nothing. An overlap
                  means two scanners run under one check name.
  pin agreement   the action is pinned in six places. A bump that updates some of
                  them leaves SAST and SCA on different versions of the exit-code
                  table, which is the drift the shared action exists to end.

Neither shows up in generated output, in a lint, or in a passing CI run. They
show up as a repository nobody scanned.

    python3 tests/scan_wiring.py
"""

from __future__ import annotations

import itertools
import re
import sys
from pathlib import Path

import yaml

WORKFLOWS = Path(__file__).resolve().parent.parent / ".github" / "workflows"
ACTION = "eastarc-security/workflows/semgrep-scan@"

EVENTS = ["pull_request", "push", "schedule"]
EDITIONS = ["ci-platform", "ci-community"]

failures: list[str] = []


def check(label: str, ok: bool, detail: str = "") -> None:
    print(f"  {'OK  ' if ok else 'FAIL'}  {label}{'' if ok else f' — {detail}'}")
    if not ok:
        failures.append(label)


def scan_steps(path: Path) -> list[dict]:
    doc = yaml.safe_load(path.read_text(encoding="utf-8"))
    return [
        step
        for job in doc["jobs"].values()
        for step in job["steps"]
        if ACTION in (step.get("uses") or "")
    ]


def fires(condition: str, event: str, edition: str) -> bool:
    """Evaluate a step's `if:` for one combination.

    Only the two expressions these workflows actually use are substituted. A
    condition mentioning anything else is rejected rather than guessed at, so
    this cannot silently start reporting a pass it did not evaluate.
    """
    expr = condition.replace("github.event_name", repr(event)).replace(
        "inputs.edition", repr(edition)
    )
    if re.search(r"(github|inputs|secrets|env)\.", expr):
        sys.exit(f"unrecognised expression in `if:` — this test needs updating: {condition}")
    return bool(eval(expr.replace("&&", " and ").replace("||", " or ")))  # noqa: S307


# --- exactly one SAST step per (event, edition) ------------------------------
sast = scan_steps(WORKFLOWS / "_semgrep.yml")
check("_semgrep.yml has a step for every combination", len(sast) == len(EVENTS[:2]) * len(EDITIONS),
      f"{len(sast)} step(s)")

for event, edition in itertools.product(EVENTS, EDITIONS):
    hits = [s for s in sast if fires(s["if"], event, edition)]
    check(f"exactly one SAST step fires: {event} / {edition}", len(hits) == 1,
          f"{len(hits)} fired: {[s['name'] for s in hits]}")

# --- SCA splits on the event only; it has no edition ------------------------
sca = scan_steps(WORKFLOWS / "_semgrep-sca.yml")
check("_semgrep-sca.yml has two scan steps", len(sca) == 2, f"{len(sca)}")
for event in EVENTS:
    hits = [s for s in sca if fires(s["if"], event, "ci-platform")]
    check(f"exactly one SCA step fires: {event}", len(hits) == 1, f"{len(hits)} fired")

# --- every pin agrees --------------------------------------------------------
pins = {
    m.group(1)
    for path in WORKFLOWS.glob("_*.yml")
    for m in re.finditer(re.escape(ACTION) + r"([0-9a-f]{40})", path.read_text(encoding="utf-8"))
}
check("every semgrep-scan pin is the same SHA", len(pins) == 1, f"{len(pins)} distinct: {pins}")
check("the pin is a 40-hex SHA, not a tag", all(re.fullmatch(r"[0-9a-f]{40}", p) for p in pins))

# --- the blocking policy each step claims ------------------------------------
# The combination that matters most: a supply-chain scan that could not run must
# fail. It is the one this estate has actually hit, twice, on a missing token.
for step in sca:
    check(
        f"SCA fails closed on a tool error: {step['name'][:44]}",
        step["with"].get("fail-on-tool-error") == "true",
        str(step["with"].get("fail-on-tool-error")),
    )

# Blocking follows the EVENT, not the file: a pull request blocks on what it
# introduces, and the same scan on a push reports the backlog without blocking.
# Selected by evaluating the condition rather than by matching its text — the
# push steps read `!= 'pull_request'`, so a substring test matches all four and
# reports a pass for steps it never examined.
for event, expected in (("pull_request", "true"), ("push", "false")):
    for step in [s for s in sast + sca if fires(s["if"], event, "ci-platform")]:
        actual = step["with"].get("fail-on-findings")
        check(
            f"{event}: fail-on-findings={expected} — {step['name'][:38]}",
            actual == expected,
            str(actual),
        )

# --- resolution: the check an exit code cannot make --------------------------
# Semgrep exits 0 when a dependency source fails to resolve, so without this an
# SCA scan that read nothing reports clean. Measured on a legacy .NET project.
for step in sca:
    check(
        f"SCA requires resolution: {step['name'][:44]}",
        step["with"].get("require-resolution") == "true",
        str(step["with"].get("require-resolution")),
    )
# And SAST must NOT: a code scan resolves nothing, so it has no `subprojects`
# data, and the check fails closed on missing data — on every single run.
for step in sast:
    check(
        f"SAST does not require resolution: {step['name'][:40]}",
        "require-resolution" not in step["with"],
        str(step["with"].get("require-resolution")),
    )

# --- legacy repositories: lockfiles synthesized before anything resolves -----
sca_doc = yaml.safe_load((WORKFLOWS / "_semgrep-sca.yml").read_text(encoding="utf-8"))
steps = sca_doc["jobs"]["supply-chain"]["steps"]
names = [s.get("name", "") for s in steps]
conv = "Synthesize packages.lock.json from packages.config"
check("the lockfile converter step exists", conv in names, str(names))
if conv in names:
    at = names.index(conv)
    scan_at = [i for i, s in enumerate(steps) if ACTION in (s.get("uses") or "")]
    setup_at = [i for i, s in enumerate(steps) if "setup-dotnet" in (s.get("uses") or "")]
    check("it runs before every scan", all(at < i for i in scan_at), f"{at} vs {scan_at}")
    check("it runs before .NET setup", all(at < i for i in setup_at), f"{at} vs {setup_at}")
    check("it is ungated — a no-op without packages.config", "if" not in steps[at],
          str(steps[at].get("if")))

# setup-dotnet reads global.json, which the legacy flavor does not generate.
# Ungated, it fails before Semgrep ever runs.
for s_ in [s for s in steps if "setup-dotnet" in (s.get("uses") or "")]:
    check(
        f"setup is skipped without global.json: {s_.get('name', '')[:40]}",
        "hashFiles('global.json')" in str(s_.get("if", "")),
        str(s_.get("if")),
    )

# --- the lockfile check in _dotnet-ci.yml ---------------------------------
# Its behavior is tests/lockfile_check.py; this is whether it runs at all, and
# whether restore re-resolves first. Without --force-evaluate restore trusts the
# lockfiles it is checking, and the check compares a file with itself.
ci_doc = yaml.safe_load((WORKFLOWS / "_dotnet-ci.yml").read_text(encoding="utf-8"))
ci_steps = ci_doc["jobs"]["build"]["steps"]
ci_names = [s.get("name", "") for s in ci_steps]
# PyYAML reads the bare key `on` as the boolean True.
inputs = ci_doc.get(True, ci_doc.get("on"))["workflow_call"]["inputs"]
check("require-lockfiles is an optional input, off by default",
      inputs.get("require-lockfiles", {}).get("default") is False,
      str(inputs.get("require-lockfiles")))
lock_name = "Check packages.lock.json"
check("the lockfile check step exists", lock_name in ci_names, str(ci_names))
if lock_name in ci_names:
    cond = str(ci_steps[ci_names.index(lock_name)].get("if", ""))
    check("it runs only when require-lockfiles is on", "inputs.require-lockfiles" in cond, cond)
    check("it runs after either toolchain's restore succeeded",
          "steps.restore.outcome == 'success'" in cond
          and "steps.restore-nuget.outcome == 'success'" in cond, cond)
    check("it still reports when build or tests failed", "!cancelled()" in cond, cond)
    check("it is the last step", ci_names[-1] == lock_name, ci_names[-1])
for step_id, flag in (("restore", "--force-evaluate"), ("restore-nuget", "-ForceEvaluate")):
    step = next((s for s in ci_steps if s.get("id") == step_id), None)
    if step is None:
        check(f"a restore step has id {step_id}", False, "the check's if: would never be true")
        continue
    run = step.get("run", "")
    check(f"{step_id} re-resolves with {flag} when lockfiles are required",
          flag in run and "REQUIRE_LOCKFILES" in run
          and step.get("env", {}).get("REQUIRE_LOCKFILES") == "${{ inputs.require-lockfiles }}",
          run[-200:])

print()
if failures:
    print(f"{len(failures)} check(s) failed:")
    for f in failures:
        print(f"  - {f}")
    sys.exit(1)
print("scan wiring is correct")
