#!/usr/bin/env python3
"""Assert that generation REFUSES invalid answers.

Validators are the only place the template enforces rather than advises, and
they fail in the quietest possible way: a broken validator does not error, it
simply stops refusing. Generation keeps working, output still looks right, and
the control is gone with nothing to notice.

Two of these guard real hazards rather than tidiness:

  workflow_ref   a mutable tag can be repointed, silently changing what every
                 generated repository executes (CVE-2025-30066)
  owning_team    CODEOWNERS resolves @user and @org/team. A bare name without @
                 assigns no reviewers while the rule still looks configured.

Note that validators are RETROACTIVE — Copier re-checks recorded answers on every
update, so a repository generated before a rule existed fails its next update
until the answer is corrected. That is why these should stay stable once the
fleet grows: tightening one turns every existing repository's next update into
an error.

    python3 tests/validators.py
"""

from __future__ import annotations

import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import yaml

# These scripts print em-dashes. On Windows sys.stdout falls back to the locale
# codepage (cp1252) whenever it is not a terminal, so redirecting or piping the
# output mangles them. Harmless everywhere else, since UTF-8 is already the default.
sys.stdout.reconfigure(encoding="utf-8")

REPO_ROOT = Path(__file__).resolve().parent.parent
EXAMPLE_PROFILE = REPO_ROOT / "profiles" / "example.yml"

VALID = {
    "project_name": "matrix-probe",
    "project_description": "Validator fixture",
    "owning_team": "@your-org/platform",
    "dotnet_flavor": "net",
    "dotnet_toolchain": "dotnet",
    "packaging": "none",
    "scaffold_skeleton": "true",
}

# (answer, value, should_be_accepted, why)
CASES: list[tuple[str, str, bool, str]] = [
    # ---- project_name ------------------------------------------------------
    ("project_name", "my-service",            True,  "lowercase, hyphenated"),
    ("project_name", "valid-name-9",          True,  "digits allowed after the first character"),
    ("project_name", "My-Service",            False, "uppercase"),
    ("project_name", "my service",            False, "space"),
    ("project_name", "ab",                    False, "shorter than 3 characters"),
    ("project_name", "9lives",                False, "leading digit"),
    ("project_name", "-leading",              False, "leading hyphen"),
    # Dots separate namespace segments, so each one becomes a C# identifier.
    ("project_name", "acme.sample-library",    True,  "dots separate namespace segments"),
    ("project_name", "lib.logging",           True,  "two segments, no hyphens"),
    ("project_name", "acme..lib",              False, "consecutive dots — empty segment"),
    ("project_name", ".leading",              False, "leading dot"),
    ("project_name", "trailing.",             False, "trailing dot — empty final segment"),
    ("project_name", "acme.9lives",            False, "segment starting with a digit — not a C# identifier"),

    # ---- owning_team -------------------------------------------------------
    ("owning_team", "@your-org/platform",     True,  "@org/team"),
    ("owning_team", "@acme-corp/app-sec", True,  "hyphens in both halves"),
    ("owning_team", "your-org",               False, "bare org — CODEOWNERS assigns nobody"),
    ("owning_team", "@your-org",              True,  "a user or org handle — valid in CODEOWNERS"),
    ("owning_team", "your-org/platform",      False, "missing the leading @"),
    ("owning_team", "@some-user",             True,  "a username — the personal-account form"),
    ("owning_team", "@some-user/",            False, "trailing slash with no team"),
]

SHA = "81d194111c248371901bb2d6053e4e8fb053a77f"

# workflow_ref interacts with allow_mutable_workflow_ref, so it needs profile
# overrides rather than a single answer. (value, allow_mutable, accepted, why)
REF_CASES: list[tuple[str, bool, bool, str]] = [
    (SHA,                          False, True,  "full 40-character SHA"),
    (SHA.upper(),                  False, True,  "uppercase SHA — case does not affect immutability"),
    ("workflows/v0.3.0",           False, False, "tag — mutable, can be repointed"),
    ("main",                       False, False, "branch — moves with every merge"),
    ("81d1941",                    False, False, "short SHA — ambiguous as a repo grows"),
    ("workflows/v0.3.0",           True,  True,  "tag accepted when the risk is explicitly recorded"),
]

# The only validator over a *combination* rather than a single value, so it needs
# its own table: CASES overrides one answer at a time.
#
# netframework-legacy generates a non-SDK project, which `dotnet build` cannot
# build at all. The pair renders perfectly and then fails in CI, which is the
# class of defect this repository keeps having to design against.
# (flavor, toolchain, accepted, why)
FLAVOR_TOOLCHAIN_CASES: list[tuple[str, str, bool, str]] = [
    ("net",                 "dotnet",  True,  "modern .NET on the CLI — the default shape"),
    ("net",                 "msbuild", True,  "modern skeleton in a repo that also holds non-SDK projects"),
    ("netframework",        "dotnet",  True,  "SDK-style Framework builds fine with the CLI"),
    ("netframework",        "msbuild", True,  "SDK-style Framework may still sit beside non-SDK projects"),
    ("netframework-legacy", "msbuild", True,  "the only toolchain that can build a non-SDK project"),
    ("netframework-legacy", "dotnet",  False, "non-SDK project the .NET CLI cannot open — refused"),
]

# semgrep_deployment_slug is only required under `semgrep_mode: managed`, which
# makes this a COMBINATION rather than a value check. An empty slug there
# generates a workflow that runs nightly against an API it cannot name — a
# failure at 06:17 in a repository nobody is watching, rather than here.
# The slug is also interpolated into a URL path unescaped.
# (mode, slug, accepted, why)
SEMGREP_SLUG_CASES: list[tuple[str, str, bool, str]] = [
    ("ci-community", "",          True,  "a CI edition pulls nothing, so no slug is needed"),
    ("ci-community", "some-org",  True,  "harmless when unused — no reason to refuse it"),
    ("managed", "my-deployment", True,  "managed with a slug — the shape that works"),
    ("managed", "acme_corp.1", True, "underscores, dots and digits are all legal in a slug"),
    ("managed", "",           False, "managed with no slug — the workflow cannot name a deployment"),
    ("managed", "bad slug",   False, "space — goes into a URL path unescaped"),
    ("managed", "-leading",   False, "leading hyphen is not a slug"),
    ("managed", "a/../b",     False, "path traversal into the API URL"),
]

# semgrep_sca_mode: managed means Semgrep's managed scan is the only Supply Chain
# scanner, and it reads committed lockfiles and nothing else. Without
# nuget_lockfiles it sees no dependencies in a packages.config project and only
# direct ones in an SDK project, and reports the repository clean.
# (sca_mode, nuget_lockfiles, accepted, why)
SCA_LOCKFILE_CASES: list[tuple[str, bool, bool, str]] = [
    ("managed",     True,  True,  "managed with committed lockfiles — the shape that works"),
    ("managed",     False, False, "managed with no lockfiles — a scan that reads nothing"),
    ("ci-platform", False, True,  "the CI scan resolves dependencies itself"),
    ("none",        False, True,  "no Semgrep Supply Chain at all"),
]

# internal_package_prefixes is a LIST, and getting that wrong fails silently:
# Jinja iterates a bare string character by character, emitting one pattern per
# letter — a mapping that looks configured and routes nothing.
# (value, accepted, why)
PREFIX_CASES: list[tuple[object, bool, str]] = [
    ([],                          True,  "empty — mapping disabled entirely"),
    (["Contoso."],                True,  "one convention"),
    (["Contoso.", "Fabrikam."],   True,  "two conventions, both mapped"),
    ("Contoso.",                  False, "bare string — would emit C*, o*, n*, ..."),
    (["Contoso.", ""],            False, "empty entry renders `*`, claiming every package"),
    (["Contoso.*"],               False, "already ends in `*` — would render `Contoso.**`"),
]

def try_generate(work: Path, answers: dict, profile_over: dict) -> bool:
    """True if generation succeeded."""
    profile = yaml.safe_load(EXAMPLE_PROFILE.read_text(encoding="utf-8")) or {}
    profile.update(profile_over)
    pf = work / "profile.yml"
    pf.write_text(yaml.safe_dump(profile), encoding="utf-8")
    dest = work / "out"
    shutil.rmtree(dest, ignore_errors=True)

    cmd = ["copier", "copy", "--quiet", "--vcs-ref", "HEAD"]
    for k, v in answers.items():
        cmd += ["--data", f"{k}={v}"]
    cmd += ["--data-file", str(pf), str(REPO_ROOT), str(dest)]
    # encoding is explicit because text=True otherwise decodes with the locale
    # codepage — cp1252 on Windows, which has undefined bytes and would raise
    # UnicodeDecodeError on copier's output instead of reporting the real result.
    r = subprocess.run(cmd, stdin=subprocess.DEVNULL, capture_output=True,
                       text=True, encoding="utf-8", errors="replace")
    return r.returncode == 0


def main() -> int:
    if not shutil.which("copier"):
        sys.exit("copier not found: uv tool install copier (or pipx install copier)")

    work = Path(tempfile.mkdtemp())
    failures: list[str] = []

    try:
        for answer, value, want_ok, why in CASES:
            got_ok = try_generate(work, {**VALID, answer: value}, {})
            ok = got_ok == want_ok
            verb = "accepted" if got_ok else "refused"
            label = f"{answer}={value!r}"
            if ok:
                print(f"  ok    {label:44} {verb:8} ({why})")
            else:
                expected = "accepted" if want_ok else "refused"
                print(f"  FAIL  {label:44} {verb:8} — expected {expected} ({why})")
                failures.append(f"{label}: {verb}, expected {expected}")

        for value, allow_mutable, want_ok, why in REF_CASES:
            got_ok = try_generate(
                work, VALID,
                {"workflow_ref": value, "allow_mutable_workflow_ref": allow_mutable},
            )
            ok = got_ok == want_ok
            verb = "accepted" if got_ok else "refused"
            label = f"workflow_ref={value!r}" + (" +optout" if allow_mutable else "")
            if ok:
                print(f"  ok    {label:44} {verb:8} ({why})")
            else:
                expected = "accepted" if want_ok else "refused"
                print(f"  FAIL  {label:44} {verb:8} — expected {expected} ({why})")
                failures.append(f"{label}: {verb}, expected {expected}")
        for flavor, toolchain, want_ok, why in FLAVOR_TOOLCHAIN_CASES:
            got_ok = try_generate(
                work,
                {**VALID, "dotnet_flavor": flavor, "dotnet_toolchain": toolchain},
                {},
            )
            ok = got_ok == want_ok
            verb = "accepted" if got_ok else "refused"
            label = f"{flavor}+{toolchain}"
            if ok:
                print(f"  ok    {label:44} {verb:8} ({why})")
            else:
                expected = "accepted" if want_ok else "refused"
                print(f"  FAIL  {label:44} {verb:8} — expected {expected} ({why})")
                failures.append(f"{label}: {verb}, expected {expected}")

        for mode, slug, want_ok, why in SEMGREP_SLUG_CASES:
            got_ok = try_generate(
                work, VALID,
                {"semgrep_mode": mode, "semgrep_deployment_slug": slug},
            )
            ok = got_ok == want_ok
            verb = "accepted" if got_ok else "refused"
            label = f"semgrep_mode={mode} slug={slug!r}"
            if ok:
                print(f"  ok    {label:44} {verb:8} ({why})")
            else:
                expected = "accepted" if want_ok else "refused"
                print(f"  FAIL  {label:44} {verb:8} — expected {expected} ({why})")
                failures.append(f"{label}: {verb}, expected {expected}")

        for sca_mode, lockfiles, want_ok, why in SCA_LOCKFILE_CASES:
            got_ok = try_generate(
                work, VALID,
                {"semgrep_sca_mode": sca_mode, "nuget_lockfiles": lockfiles},
            )
            ok = got_ok == want_ok
            verb = "accepted" if got_ok else "refused"
            label = f"semgrep_sca_mode={sca_mode} lockfiles={lockfiles}"
            if ok:
                print(f"  ok    {label:44} {verb:8} ({why})")
            else:
                expected = "accepted" if want_ok else "refused"
                print(f"  FAIL  {label:44} {verb:8} — expected {expected} ({why})")
                failures.append(f"{label}: {verb}, expected {expected}")

        for value, want_ok, why in PREFIX_CASES:
            got_ok = try_generate(
                work, VALID,
                {"consume_org_packages": True, "internal_package_prefixes": value},
            )
            ok = got_ok == want_ok
            verb = "accepted" if got_ok else "refused"
            label = f"prefixes={value!r}"
            if ok:
                print(f"  ok    {label:44} {verb:8} ({why})")
            else:
                expected = "accepted" if want_ok else "refused"
                print(f"  FAIL  {label:44} {verb:8} — expected {expected} ({why})")
                failures.append(f"{label}: {verb}, expected {expected}")
    finally:
        shutil.rmtree(work, ignore_errors=True)

    total = (len(CASES) + len(REF_CASES) + len(FLAVOR_TOOLCHAIN_CASES)
             + len(SEMGREP_SLUG_CASES) + len(PREFIX_CASES))
    print()
    if failures:
        print(f"{len(failures)} of {total} validator cases behaved unexpectedly:")
        for f in failures:
            print(f"  - {f}")
        print("\nA validator that stops refusing does not error. It just stops being a control.")
        return 1
    print(f"all {total} validator cases behaved as specified")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
