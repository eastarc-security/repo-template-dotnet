#!/usr/bin/env python3
"""Generate every meaningful answer combination and assert what comes out.

Everything else in this repository exercises the template in one shape only:
modern .NET. Every other combination — the .NET Framework flavors, adopt mode,
packaging, pre-commit, each Semgrep mode — is otherwise never generated, so a regression in one of them would first surface in
a client repository rather than here.

Each scenario asserts on files that must be PRESENT and files that must be
ABSENT. Absence is the half that rots quietly: a gate that stops working emits
extra files, and nothing complains — the repository simply carries a config for
a tool nobody runs.

    python3 tests/generation-matrix.py
"""

from __future__ import annotations

import re
import shutil
import subprocess
import xml.etree.ElementTree as ET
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

# Answers common to every scenario; each scenario overrides a slice of them.
BASE_TIER1 = {
    "project_name": "matrix-probe",
    "project_description": "Generation matrix fixture",
    "owning_team": "@your-org/platform",
    "dotnet_flavor": "net",
    "dotnet_toolchain": "dotnet",
    "packaging": "none",
    "scaffold_skeleton": "true",
    # Supplied though empty: the question is asked whenever scaffold_skeleton is
    # false, and there is no terminal here to prompt on.
    "solution_path": "",
}


SCENARIOS: list[dict] = [
    {
        "name": "default",
        "why": "the shape everything else is compared against",
        "tier1": {},
        "tier2": {},
        "present": [".github/workflows/ci.yml",
                    ".pre-commit-config.yaml", ".github/CODEOWNERS",
                    ".github/dependabot.yml", ".github/pull_request_template.md"],
        "absent": ["ADOPTION.md",
                   # Semgrep runs IN this pipeline here, so there is nothing to
                   # import from the platform and no workflow to do it.
                   ".github/workflows/semgrep-to-ghas.yml",
                   # And SCA is off by default, so nothing resolves dependencies.
                   ".github/workflows/semgrep-sca.yml"],
        "expect": {"tfm": "net10.0", "ci_runs_on": "ubuntu-24.04",
                   "toolchain": "dotnet"},
    },
    {
        "name": "framework",
        "why": "Windows-only flavor; nothing else here generates it",
        "tier1": {"dotnet_flavor": "netframework"},
        "tier2": {},
        "present": [".github/workflows/ci.yml"],
        "absent": [],
        # Framework cannot build on Linux, so the caller must select Windows.
        "expect": {"tfm": "net48", "ci_runs_on": "windows-latest",
                   "toolchain": "dotnet"},
    },
    {
        "name": "no-dependabot",
        "why": "dependencies updated elsewhere — no updater config rather than a second one",
        "tier1": {},
        "tier2": {"dependabot_enabled": False},
        "present": [".github/CODEOWNERS", ".github/workflows/ci.yml"],
        "absent": [".github/dependabot.yml"],
        "expect": {"codeowners_no_dependabot": True},
    },
    {
        "name": "everything-off",
        "why": "the minimal shape a fork could ask for; nothing should dangle",
        "tier1": {},
        "tier2": {
            "precommit_enabled": False,
            "secret_scanner": "none",
        },
        "present": [".github/workflows/ci.yml",
                    ".github/CODEOWNERS", ".github/dependabot.yml"],
        "absent": [".pre-commit-config.yaml"],
        # A dependabot pre-commit ecosystem with no pre-commit config would point
        # at a file that does not exist.
        "expect": {"no_precommit_ecosystem": True},
    },
    {
        "name": "mixed-toolchain",
        "why": "modern .NET skeleton, but the repo also holds non-SDK projects — MSBuild forces Windows",
        "tier1": {"dotnet_toolchain": "msbuild"},
        "tier2": {},
        "present": [".github/workflows/ci.yml"],
        "absent": [],
        # The point of splitting toolchain from flavor: a modern skeleton that
        # would otherwise build on Linux must move to Windows because MSBuild
        # lives only there. Getting the toolchain right and the runner wrong
        # renders fine and fails in CI.
        "expect": {"tfm": "net10.0", "ci_runs_on": "windows-latest",
                   "toolchain": "msbuild"},
    },
    {
        "name": "framework-legacy",
        "why": "non-SDK csproj — the only shape the .NET CLI cannot build at all",
        "tier1": {"dotnet_flavor": "netframework-legacy"},
        # Deliberately NOT supplying dotnet_toolchain. This flavor is the reason
        # the toolchain default became computed, so the scenario has to leave it
        # unset or it tests the answer we passed rather than the rule we wrote.
        "omit": ("dotnet_toolchain",),
        "tier2": {},
        "present": [
            "src/MatrixProbe/MatrixProbe.csproj",
            "src/MatrixProbe/Properties/AssemblyInfo.cs",
            "tests/MatrixProbe.Tests/packages.config",
            "tests/MatrixProbe.Tests/Properties/AssemblyInfo.cs",
        ],
        # global.json pins an SDK band, and no SDK takes part in a non-SDK build.
        # Absence is the half that rots quietly, so it is asserted explicitly.
        "absent": ["global.json"],
        "expect": {"tfv": "v4.8", "ci_runs_on": "windows-latest",
                   "toolchain": "msbuild",
                   "non_sdk_projects": True},
    },
    {
        "name": "packaging-nuget",
        "why": "the CD caller is emitted only when the repo publishes a package",
        "tier1": {"packaging": "nuget"},
        "tier2": {},
        "present": [".github/workflows/cd.yml"],
        "absent": [],
        "expect": {"cd_publishes": True},
    },
    {
        "name": "packaging-nuget-no-attestations",
        "why": ("the escape hatch for a plan that cannot attest: both steps skip, "
                "the grants stay, and the README stops promising either attestation"),
        "tier1": {"packaging": "nuget"},
        "tier2": {"provenance_attestation": False, "sbom_attestation": False},
        "present": [".github/workflows/cd.yml"],
        "absent": [],
        "expect": {"cd_publishes": True, "attestations": False},
    },
    {
        "name": "packaging-nuget-legacy",
        "why": "the only shape that cannot be packed by the .NET CLI — needs a .nuspec",
        "tier1": {"packaging": "nuget", "dotnet_flavor": "netframework-legacy",
                  "dotnet_toolchain": "msbuild"},
        "tier2": {},
        "present": [".github/workflows/cd.yml",
                    "src/MatrixProbe/MatrixProbe.nuspec"],
        "absent": [],
        "expect": {"cd_publishes": True, "packs_legacy": True,
                   "tfv": "v4.8", "ci_runs_on": "windows-latest",
                   "toolchain": "msbuild", "non_sdk_projects": True},
    },
    {
        "name": "dotted-namespace",
        "why": ("a dotted project name is what makes the package ACME.SampleLibrary "
                "rather than AcmeSampleLibrary — the only form a prefix like `ACME.` "
                "can match, and Jinja's `title` does not split on dots"),
        "tier1": {"project_name": "acme.sample-library", "packaging": "nuget"},
        "tier2": {},
        "present": ["acme.sample-library.sln",
                    "src/Acme.SampleLibrary/Acme.SampleLibrary.csproj",
                    "tests/Acme.SampleLibrary.Tests/Acme.SampleLibrary.Tests.csproj"],
        # AcmeSampleLibrary is what dropping the dot would produce. The
        # wrong-CASE variant (Acme.sampleLibrary) is deliberately NOT listed here:
        # Windows paths are case-insensitive, so an absence check cannot see it.
        # `namespace_dir` below reads the real on-disk name instead.
        "absent": ["src/AcmeSampleLibrary"],
        "expect": {"cd_publishes": True, "package_id": "Acme.SampleLibrary",
                   "namespace_dir": "Acme.SampleLibrary"},
    },
    {
        "name": "ghe-data-residency",
        "why": "GHE.com's registry is not github.com's, and nothing derives it",
        "tier1": {"packaging": "nuget"},
        "tier2": {"consume_org_packages": True,
                  "package_registry_host": "nuget.octocorp.ghe.com"},
        "present": ["nuget.config", ".github/workflows/cd.yml"],
        "absent": [],
        "expect": {"registry_host": "nuget.octocorp.ghe.com",
                   "consumes_org_feed": True, "cd_publishes": True,
                   "gh_host": "octocorp.ghe.com"},
    },
    {
        "name": "github-dot-com-host",
        "why": ("github.com's registry is nuget.pkg.github.com, so the gh host is "
                "not just the registry host minus `nuget.`"),
        "tier1": {"packaging": "nuget"},
        "tier2": {"package_registry_host": "nuget.pkg.github.com"},
        "present": [".github/workflows/cd.yml"],
        "absent": [],
        "expect": {"cd_publishes": True, "gh_host": "github.com"},
    },
    {
        "name": "source-mapping",
        "why": "an internal package ID must not be resolvable from nuget.org",
        "tier1": {},
        "tier2": {"consume_org_packages": True,
                  "internal_package_prefixes": ["Contoso."]},
        "present": ["nuget.config"],
        "absent": [],
        "expect": {"consumes_org_feed": True, "source_mapping": ["Contoso."]},
    },
    {
        "name": "source-mapping-multi",
        "why": ("an org with two package conventions must map BOTH — one left out "
                "matches `*` and is sought on nuget.org alone, where a public "
                "package with that ID is restored instead"),
        "tier1": {},
        "tier2": {"consume_org_packages": True,
                  "internal_package_prefixes": ["Contoso.", "Fabrikam."]},
        "present": ["nuget.config"],
        "absent": [],
        "expect": {"consumes_org_feed": True,
                   "source_mapping": ["Contoso.", "Fabrikam."]},
    },
    {
        "name": "semgrep-managed",
        "why": ("Semgrep managed outside the pipeline emits NO sast job at all — "
                "gating one with `if:` would report skipped, which GitHub counts "
                "as a passing required check"),
        "tier1": {},
        "tier2": {"semgrep_mode": "managed", "semgrep_deployment_slug": "example-deployment"},
        "present": [".github/workflows/ci.yml",
                    ".github/workflows/semgrep-to-ghas.yml"],
        "absent": [],
        "expect": {},
    },
    {
        "name": "semgrep-ci-platform",
        "why": ("the platform edition must TELL the called workflow which scanner to "
                "run and pair the token with it - inferring it from token presence is "
                "what let a deleted secret silently downgrade the scan"),
        "tier1": {},
        "tier2": {"semgrep_mode": "ci-platform"},
        "present": [".github/workflows/ci.yml"],
        "absent": [".github/workflows/semgrep-sca.yml"],
        "expect": {"forwarded_secrets": ["SEMGREP_APP_TOKEN"]},
    },
    {
        "name": "semgrep-sca",
        "why": ("SCA resolves dependencies by building the project, so it gets its own "
                "workflow and job, isolated from the build and with narrower permissions"),
        "tier1": {},
        "tier2": {"semgrep_mode": "managed",
                  "semgrep_deployment_slug": "example-deployment",
                  "semgrep_sca_mode": "ci-platform"},
        "present": [".github/workflows/semgrep-sca.yml"],
        "absent": [],
        "expect": {},
    },
    {
        "name": "semgrep-sca-legacy",
        "why": ("a non-SDK project declares packages in packages.config, which Semgrep "
                "cannot read and which never produces a lockfile; the SCA workflow "
                "synthesizes one, and skips .NET setup because there is no global.json "
                "to pin an SDK to. Unscanned, it reports clean at exit 0"),
        "tier1": {"dotnet_flavor": "netframework-legacy", "dotnet_toolchain": "msbuild"},
        "tier2": {"semgrep_mode": "managed",
                  "semgrep_deployment_slug": "example-deployment",
                  "semgrep_sca_mode": "ci-platform",
                  "consume_org_packages": True},
        "present": [".github/workflows/semgrep-sca.yml", "nuget.config"],
        "absent": ["global.json"],
        "expect": {},
    },
    {
        "name": "lockfiles-sdk",
        "why": ("managed Supply Chain reads committed lockfiles only: restore writes them "
                "and CI enforces them"),
        "tier1": {},
        "tier2": {"nuget_lockfiles": True},
        "present": [".github/workflows/ci.yml", "Directory.Build.props"],
        "absent": [],
        "expect": {},
    },
    {
        "name": "lockfiles-legacy",
        "why": ("packages.config lockfiles come from nuget restore, which the .NET CLI "
                "cannot run and Visual Studio will not do for a first lockfile"),
        "tier1": {"dotnet_flavor": "netframework-legacy", "dotnet_toolchain": "msbuild"},
        "tier2": {"nuget_lockfiles": True},
        "present": [".github/workflows/ci.yml", "Directory.Build.props"],
        "absent": [],
        "expect": {},
    },
    {
        "name": "lockfiles-adopt",
        "why": ("an adopted repository may hold packages.config projects of any flavor, and "
                "its own Directory.Build.props is told to turn lockfiles on"),
        "tier1": {"scaffold_skeleton": "false"},
        "tier2": {"nuget_lockfiles": True},
        "present": ["ADOPTION.md"],
        "absent": [],
        "expect": {"adoption_note": "nuget restore"},
    },
    {
        "name": "semgrep-sca-managed",
        "why": ("Semgrep's managed scan is the only Supply Chain scanner: no CI scan, the "
                "app's check is the gate, findings still reach code scanning, and it needs "
                "committed lockfiles to see anything"),
        "tier1": {},
        "tier2": {"semgrep_sca_mode": "managed", "nuget_lockfiles": True},
        "present": [".github/workflows/semgrep-sca-to-ghas.yml"],
        "absent": [".github/workflows/semgrep-sca.yml"],
        "expect": {},
    },
    {
        "name": "semgrep-sca-org-feed",
        "why": ("resolution restores internal packages, so without packages: read their "
                "transitive dependencies vanish from the inventory and the scan still "
                "reports success"),
        "tier1": {},
        "tier2": {"semgrep_mode": "ci-platform",
                  "semgrep_sca_mode": "ci-platform",
                  "consume_org_packages": True},
        "present": [".github/workflows/semgrep-sca.yml", "nuget.config"],
        "absent": [],
        "expect": {"forwarded_secrets": ["SEMGREP_APP_TOKEN"]},
    },
    {
        "name": "consume-org-packages",
        "why": "restoring from the org feed adds a config file, a grant and an input",
        "tier1": {},
        "tier2": {"consume_org_packages": True},
        "present": ["nuget.config"],
        "absent": [],
        "expect": {"consumes_org_feed": True},
    },
    {
        "name": "oidc-and-secrets",
        "why": "both auth mechanisms at once — a forwarded secret and OIDC",
        "tier1": {},
        # ci-platform is what makes the caller forward the token at all: the
        # edition decides, so a repository cannot end up on a weaker scanner by
        # losing a secret.
        "tier2": {"ci_oidc": True,
                  "semgrep_mode": "ci-platform"},
        "present": [".github/workflows/ci.yml"],
        "absent": [],
        # Only SEMGREP_APP_TOKEN is forwarded: it is the one secret any reusable
        # workflow here declares, and forwarding an undeclared one makes GitHub
        # reject the caller outright.
        "expect": {"id_token_write": True,
                   "forwarded_secrets": ["SEMGREP_APP_TOKEN"]},
    },
    {
        "name": "adopt",
        "why": "adopt mode: every paved-road file, and no skeleton to land on real code",
        "tier1": {"scaffold_skeleton": "false"},
        "tier2": {},
        # The whole point of the feature is what is NOT here, but asserting only
        # that would pass just as well if generation had emitted nothing at all.
        "present": [".github/workflows/ci.yml",
                    ".pre-commit-config.yaml", ".github/CODEOWNERS",
                    ".github/dependabot.yml", ".github/pull_request_template.md",
                    "Directory.Build.props", ".gitignore", "README.md",
                    # The adopter's to-do list. It must NOT live in README.md,
                    # which adopt mode skips — the guidance would never arrive.
                    "ADOPTION.md"],
        # src/ and tests/ are listed as bare directories deliberately: an empty
        # directory beside the repository's real one is the failure mode that a
        # file-only assertion would miss.
        "absent": ["src", "tests", "matrix-probe.sln"],
        "expect": {"ci_runs_on": "ubuntu-24.04", "toolchain": "dotnet",
                   "lenient_props": True,
                   "adoption_note_absent": "Before the first release"},
    },
    {
        "name": "adopt-legacy-nuget",
        "why": "the first real adoption: one non-SDK project that already publishes",
        "tier1": {"scaffold_skeleton": "false", "packaging": "nuget",
                  "dotnet_flavor": "netframework-legacy",
                  "dotnet_toolchain": "msbuild"},
        "tier2": {},
        "present": [".github/workflows/cd.yml", "Directory.Build.props",
                    "ADOPTION.md"],
        # No .nuspec: the adopting repository owns its own packaging metadata,
        # and a generated one would be a second manifest competing with it.
        # global.json stays absent for the same reason it does greenfield.
        "absent": ["src", "tests", "matrix-probe.sln", "global.json"],
        "expect": {"cd_publishes": True, "ci_runs_on": "windows-latest",
                   "toolchain": "msbuild", "lenient_props": True,
                   "adoption_note": ".nuspec"},
    },
    {
        "name": "adopt-legacy-org-feed",
        "why": ("a non-SDK repo that both publishes and restores internally — "
                "legacy and the org feed were never exercised together, and it "
                "is the shape the first real adoption lands in"),
        "tier1": {"scaffold_skeleton": "false", "packaging": "nuget",
                  "dotnet_flavor": "netframework-legacy",
                  "dotnet_toolchain": "msbuild"},
        "tier2": {"consume_org_packages": True,
                  "internal_package_prefixes": ["Contoso.", "Fabrikam."]},
        "present": ["nuget.config", ".github/workflows/cd.yml", "ADOPTION.md"],
        "absent": ["src", "tests", "matrix-probe.sln", "global.json"],
        "expect": {"consumes_org_feed": True,
                   "source_mapping": ["Contoso.", "Fabrikam."],
                   "cd_publishes": True, "ci_runs_on": "windows-latest",
                   "toolchain": "msbuild", "lenient_props": True},
    },
    {
        "name": "adopt-framework-sdk",
        "why": "adopting an SDK-style Framework repo — the flavor that injects a package",
        "tier1": {"scaffold_skeleton": "false", "dotnet_flavor": "netframework",
                  "dotnet_toolchain": "dotnet"},
        "tier2": {},
        # global.json is NOT suppressed here, unlike the skeleton: the CI caller
        # passes `global-json-file: global.json` to setup-dotnet on this
        # toolchain, so removing it would break the pipeline it is meant to
        # deliver. A repository that already has one keeps it.
        "present": ["Directory.Build.props", "global.json", "ADOPTION.md"],
        "absent": ["src", "tests", "matrix-probe.sln"],
        "expect": {"ci_runs_on": "windows-latest", "toolchain": "dotnet",
                   "lenient_props": True},
    },
    {
        "name": "adopt-flat-layout",
        "why": "an existing repo with no src/ or tests/ at all — layout is not a convention",
        "tier1": {"scaffold_skeleton": "false"},
        "tier2": {},
        # No src/, no tests/, the project and its sources in the root. Nothing in
        # the pipeline names a directory, so this must adopt exactly like any
        # other shape — and the skeleton must not appear beside it.
        "preexisting": {
            "App.csproj": "<Project Sdk=\"Microsoft.NET.Sdk\" />\n",
            "App.sln": "Microsoft Visual Studio Solution File, Format Version 12.00\n",
            "Program.cs": "class Program { static void Main() { } }\n",
        },
        "survives": ["App.csproj", "App.sln", "Program.cs"],
        "present": [".github/workflows/ci.yml", "ADOPTION.md",
                    ".github/pull_request_template.md"],
        "absent": ["src", "tests", "matrix-probe.sln"],
        "expect": {},
    },
    {
        "name": "adopt-nested-solution",
        "why": "the solution is not at the root, so the build has to be told where it is",
        "tier1": {"scaffold_skeleton": "false", "packaging": "nuget",
                  "dotnet_flavor": "netframework-legacy",
                  "dotnet_toolchain": "msbuild",
                  "solution_path": "legacy/App.sln"},
        "tier2": {},
        # The shape of the first real adoption: one non-SDK project that
        # publishes, with nothing at the repository root to discover.
        "preexisting": {
            "legacy/App.sln": "Microsoft Visual Studio Solution File, Format Version 12.00\n",
            "legacy/App.csproj": "<Project ToolsVersion=\"15.0\" />\n",
        },
        "survives": ["legacy/App.sln", "legacy/App.csproj"],
        "present": [".github/workflows/ci.yml", ".github/workflows/cd.yml",
                    "ADOPTION.md"],
        "absent": ["src", "tests", "matrix-probe.sln"],
        "expect": {"solution_path": "legacy/App.sln"},
    },
    {
        "name": "adopt-preserves",
        "why": "adoption must not destroy what the repository already had",
        "tier1": {"scaffold_skeleton": "false"},
        "tier2": {},
        "preexisting": {
            "README.md": "# their real docs\n",
            ".gitignore": "bin/\nobj/\ntheir-own-entry/\n",
            "Directory.Build.props":
                "<Project><PropertyGroup><LangVersion>9.0</LangVersion>"
                "</PropertyGroup></Project>\n",
            "global.json": '{ "sdk": { "version": "8.0.100" } }\n',
            ".github/CODEOWNERS": "* @their-org/their-team\n",
            ".github/copilot-instructions.md": "# their review guidance\n",
        },
        # Their content, kept. Directory.Build.props is the sharpest of these: the
        # template's would impose settings their projects were never built under.
        "survives": ["README.md", ".gitignore", "Directory.Build.props",
                     "global.json", ".github/copilot-instructions.md"],
        # CODEOWNERS is imposed, not skipped. It self-owns the workflow callers and
        # the answers file, so a repository keeping its own would lose those
        # controls with nothing reporting it.
        "replaces": [".github/CODEOWNERS"],
        "present": [".github/workflows/ci.yml", ".github/pull_request_template.md",
                    "ADOPTION.md"],
        "absent": ["src", "tests", "matrix-probe.sln"],
        "expect": {},
    },
]


def generate(dest: Path, tier1: dict, tier2: dict, omit: tuple = (),
             preexisting: dict | None = None) -> None:
    # Files the destination already has before generation — the whole point of
    # adopt mode. Their presence also forces --overwrite, which is how adoption is
    # actually run and is exactly what makes _skip_if_exists load-bearing: without
    # it, --overwrite replaces a real README with the template's starter.
    if preexisting:
        for rel, body in preexisting.items():
            f = dest / rel
            f.parent.mkdir(parents=True, exist_ok=True)
            f.write_text(body, encoding="utf-8")

    profile = yaml.safe_load(EXAMPLE_PROFILE.read_text(encoding="utf-8")) or {}
    profile.update(tier2)
    profile_path = dest.parent / f"{dest.name}-profile.yml"
    profile_path.write_text(yaml.safe_dump(profile), encoding="utf-8")

    answers = {k: v for k, v in {**BASE_TIER1, **tier1}.items() if k not in omit}
    cmd = ["copier", "copy", "--quiet", "--vcs-ref", "HEAD"]
    if preexisting:
        cmd.append("--overwrite")
    # An omitted answer must fall back to its default rather than prompt, which is
    # the only way to exercise a *computed* default: copier prompts for anything
    # not supplied, and a scripted run has no terminal to prompt on.
    if omit:
        cmd.append("--defaults")
    for k, v in answers.items():
        cmd += ["--data", f"{k}={v}"]
    # Absolute template path. A relative one is recorded verbatim as _src_path
    # and later resolved against the GENERATED repo, so update clones the wrong
    # place and fails with a pathspec error naming a tag that does exist.
    cmd += ["--data-file", str(profile_path), str(REPO_ROOT), str(dest)]
    # encoding is explicit because text=True otherwise decodes with the locale
    # codepage — cp1252 on Windows, which has undefined bytes and would raise
    # UnicodeDecodeError on copier's output instead of reporting the real result.
    subprocess.run(cmd, check=True, stdin=subprocess.DEVNULL,
                   capture_output=True, text=True,
                   encoding="utf-8", errors="replace")


def scaffolds(sc: dict) -> bool:
    """Whether a scenario asked for the skeleton. Tier 1 answers travel as
    `--data` strings, so the recorded value is "false", not False — which is
    truthy, and would have quietly disabled every check that reads it."""
    return str(sc["tier1"].get("scaffold_skeleton", "true")).lower() != "false"


def check_expectations(out: Path, expect: dict, fail) -> None:
    """`fail` collects and returns; it never raises. After failing on a value,
    do not touch that value again — use an else branch or return."""
    # Every repository, every scenario, both directions: nuget_lockfiles on means
    # lockfiles are generated, enforced and documented; off means none of it.
    # Read from the repository's own answers, so no scenario can forget to ask.
    answers = yaml.safe_load((out / ".copier-answers.yml").read_text(encoding="utf-8"))
    lockfiles = answers.get("nuget_lockfiles") is True
    takes_config = (answers.get("dotnet_flavor") == "netframework-legacy"
                    or answers.get("scaffold_skeleton") is False)
    props = out / "Directory.Build.props"
    if props.exists() and "<Deterministic>true</Deterministic>" in props.read_text(encoding="utf-8"):
        # The template's own props; an adopted repository's kept file is not ours to check.
        has = "<RestorePackagesWithLockFile>true</RestorePackagesWithLockFile>" in \
            props.read_text(encoding="utf-8")
        if has != lockfiles:
            fail(f"Directory.Build.props RestorePackagesWithLockFile is {has}, "
                 f"nuget_lockfiles is {lockfiles}")
    ci_job = yaml.safe_load((out / ".github/workflows/ci.yml").read_text(encoding="utf-8")) \
        ["jobs"]["dotnet"]
    if ((ci_job.get("with") or {}).get("require-lockfiles") is True) != lockfiles:
        fail(f"ci.yml require-lockfiles does not follow nuget_lockfiles ({lockfiles})")
    readme = out / "README.md"
    if readme.exists() and ("## Lockfiles" in readme.read_text(encoding="utf-8")) != lockfiles \
            and answers.get("scaffold_skeleton") is not False:
        fail(f"README.md Lockfiles section does not follow nuget_lockfiles ({lockfiles})")
    # packages.config lockfiles come from nuget.exe alone: the .NET CLI cannot
    # restore those projects, MSBuild's restore writes no lockfile for them, and
    # Visual Studio never writes the first one. A README that told a legacy
    # repository to run `dotnet restore` would send developers somewhere useless.
    if (lockfiles and takes_config and readme.exists()
            and answers.get("scaffold_skeleton") is not False):
        body = readme.read_text(encoding="utf-8")
        section = body[body.find("## Lockfiles"):]
        section = section[:section.find("\n## ", 3)] if "\n## " in section[3:] else section
        if "nuget restore" not in section:
            fail("README.md Lockfiles section gives packages.config projects no nuget restore")

    # Every repository, every scenario: wherever a generated file tells a reader
    # how to update, it must give the form that works. Bare `copier update`
    # re-prompts, finds no terminal and leaves an empty diff that reads as
    # "already up to date"; without --data-file the workflow pin never moves.
    for name in (".copier-answers.yml", "README.md"):
        path = out / name
        if not path.exists():
            continue
        # A command, not prose: `copier update` and its flags end the line.
        # "`copier update` can never change it" is a sentence and is left alone.
        for line in path.read_text(encoding="utf-8").splitlines():
            m = re.search(r"copier update(?P<flags>[^`]*)`?\s*$", line)
            if m and not {"--defaults", "--data-file"} <= set(m["flags"].split()):
                fail(f"{name} gives an update command without --defaults and "
                     f"--data-file: {line.strip()!r}")

    if tfm := expect.get("tfm"):
        props = (out / "Directory.Build.props").read_text(encoding="utf-8")
        if f"<TargetFramework>{tfm}</TargetFramework>" not in props:
            fail(f"expected TargetFramework {tfm}")

    # Non-SDK projects spell the framework <TargetFrameworkVersion>v4.8</> in the
    # .csproj, and must NOT carry the SDK-style property in Directory.Build.props:
    # that property is ignored rather than rejected there, so emitting it would
    # look like the framework was pinned while doing nothing.
    if tfv := expect.get("tfv"):
        csproj = next((out / "src").rglob("*.csproj"))
        text = csproj.read_text(encoding="utf-8")
        if f"<TargetFrameworkVersion>{tfv}</TargetFrameworkVersion>" not in text:
            fail(f"expected TargetFrameworkVersion {tfv} in {csproj.name}")
        props = (out / "Directory.Build.props").read_text(encoding="utf-8")
        # Strip XML comments first. The legacy branch deliberately *explains* in a
        # comment why <TargetFramework> is absent, and a substring search over the
        # raw text matches that prose — the check would fail on the file that is
        # doing the right thing.
        props_live = re.sub(r"<!--.*?-->", "", props, flags=re.S)
        if "<TargetFramework>" in props_live:
            fail("Directory.Build.props sets <TargetFramework> for a non-SDK flavor, "
                 "which is silently ignored by the project format")

    # Both callers: a path reaching the build but not the pack would look correct
    # until a release, which is the expensive place to learn it.
    if sol := expect.get("solution_path"):
        for wf in ("ci.yml", "cd.yml"):
            path = out / ".github/workflows" / wf
            if not path.exists():
                continue
            job = yaml.safe_load(path.read_text(encoding="utf-8"))["jobs"]["dotnet"]
            if (job.get("with") or {}).get("solution-path") != sol:
                fail(f"{wf} does not pass solution-path {sol!r} to the reusable workflow")

    # A CODEOWNERS rule for a file that does not exist is not an error, it simply
    # never matches — the same quiet shape a rule naming a missing check has.
    if expect.get("codeowners_no_dependabot"):
        owners = (out / ".github/CODEOWNERS").read_text(encoding="utf-8")
        if "dependabot" in owners:
            fail("CODEOWNERS owns .github/dependabot.yml, which was not emitted")

    # The release job discovers missing packaging metadata at PUBLISH time, and
    # the explanation of it lives in the generated README — which adopt mode
    # skips, so an adopted repo never receives it. ADOPTION.md is the only copy
    # that actually arrives, which is why its content is asserted rather than
    # just its existence.
    if note := expect.get("adoption_note"):
        body = (out / "ADOPTION.md").read_text(encoding="utf-8")
        if note not in body:
            fail(f"ADOPTION.md does not mention {note!r}; an adopted repo would "
                 f"meet that failure at release time with no warning")
    if note := expect.get("adoption_note_absent"):
        body = (out / "ADOPTION.md").read_text(encoding="utf-8")
        if note in body:
            fail(f"ADOPTION.md mentions {note!r} for a repo that publishes "
                 f"nothing — advice for a release that never happens")

    # Adopt mode inherits a repository's existing warning backlog. Pinning a TFM
    # would retarget every project it already has, and warnings-as-errors would
    # fail its first build — the same adoption risk the legacy flavor documents.
    # The CA properties must be ABSENT rather than permissive: they are SDK
    # properties, so setting them reads as configured while enforcing nothing.
    # Comments are stripped first for the reason given just above.
    if expect.get("lenient_props"):
        props_live = re.sub(r"<!--.*?-->", "",
                            (out / "Directory.Build.props").read_text(encoding="utf-8"),
                            flags=re.S)
        if "<TargetFramework>" in props_live:
            fail("adopt mode pinned <TargetFramework>, retargeting the "
                 "repository's existing projects")
        if "<TreatWarningsAsErrors>true</TreatWarningsAsErrors>" in props_live:
            fail("adopt mode set TreatWarningsAsErrors, which fails the first "
                 "build on a pre-existing warning backlog")
        for prop in ("EnableNETAnalyzers", "AnalysisMode", "AnalysisLevel"):
            if prop in props_live:
                fail(f"adopt mode set {prop}; the CA properties must be absent, "
                     f"not permissive")
        # A PackageReference in Directory.Build.props reaches every project at
        # once. In a repository that already exists, one that already declares it
        # turns the duplicate into a restore error — the paved road breaking a
        # build that worked.
        if "Microsoft.NETFramework.ReferenceAssemblies" in props_live:
            fail("adopt mode injected a PackageReference into every existing "
                 "project; a project already declaring it fails to restore")

    # The legacy skeleton must be a genuine non-SDK project. An SDK-style csproj
    # renders fine and would still build here, so assert on the format itself.
    if expect.get("non_sdk_projects"):
        for csproj in out.rglob("*.csproj"):
            text = csproj.read_text(encoding="utf-8")
            if 'Sdk="Microsoft.NET.Sdk"' in text:
                fail(f"{csproj.name} is SDK-style, expected non-SDK")
            if "Microsoft.Common.props" not in text:
                fail(f"{csproj.name} does not import Microsoft.Common.props, so "
                     "Directory.Build.props would silently not apply")

    if runs_on := expect.get("ci_runs_on"):
        ci = yaml.safe_load((out / ".github/workflows/ci.yml").read_text(encoding="utf-8"))
        actual = ci["jobs"]["dotnet"]["with"]["runs-on"]
        if actual != runs_on:
            fail(f"caller runs-on is {actual!r}, expected {runs_on!r}")

    if toolchain := expect.get("toolchain"):
        ci = yaml.safe_load((out / ".github/workflows/ci.yml").read_text(encoding="utf-8"))
        actual = ci["jobs"]["dotnet"]["with"].get("dotnet-toolchain")
        if actual != toolchain:
            fail(f"caller dotnet-toolchain is {actual!r}, expected {toolchain!r}")

    if expect.get("id_token_write"):
        ci = yaml.safe_load((out / ".github/workflows/ci.yml").read_text(encoding="utf-8"))
        # Job level, deliberately — see the caller template. Workflow level would
        # hand the capability to every job added later.
        if ci["jobs"]["dotnet"].get("permissions", {}).get("id-token") != "write":
            fail("ci_oidc did not grant id-token: write on the caller job")
        if ci.get("permissions") not in ({}, None):
            fail(f"workflow-level permissions should be empty, got {ci.get('permissions')!r}")

    # Deliberately unguarded: a repo that requested no secrets must forward none.
    #
    # Read from the SECURITY job. _dotnet-ci.yml declares no secrets at all, so
    # the dotnet job must forward none — forwarding an undeclared secret to a
    # reusable workflow is a validation error rather than something ignored.
    ci = yaml.safe_load((out / ".github/workflows/ci.yml").read_text(encoding="utf-8"))
    if ci["jobs"]["dotnet"].get("secrets") is not None:
        fail("the dotnet job forwards secrets, but _dotnet-ci.yml declares none — "
             "GitHub rejects the workflow rather than ignoring them")
    declared = (ci["jobs"].get("security") or {}).get("secrets")
    if declared == "inherit":
        fail("caller uses `secrets: inherit`, handing the reusable workflow every "
             "secret the repository can see; secrets must be forwarded by name")
    else:
        wanted = sorted(expect.get("forwarded_secrets") or [])
        got = sorted((declared or {}).keys())
        if got != wanted:
            fail(f"forwarded secrets {got}, expected {wanted}")

    if expect.get("cd_publishes"):
        cd = yaml.safe_load((out / ".github/workflows/cd.yml").read_text(encoding="utf-8"))
        # Publishing must be release-triggered, never on push: the tag IS the
        # version, and a package version can never be withdrawn once pushed.
        # `True` is what PyYAML makes of the bare `on:` key.
        trigger = cd.get("on", cd.get(True))
        if list(trigger or {}) != ["release"]:
            fail(f"cd.yml triggers on {list(trigger or {})}, expected only 'release'")
        job = cd["jobs"]["dotnet"]
        if job.get("permissions", {}).get("packages") != "write":
            fail("cd.yml does not grant packages: write on the caller job")
        if cd.get("permissions") not in ({}, None):
            fail(f"cd.yml workflow-level permissions should be empty, got {cd.get('permissions')!r}")
        if "release-tag" not in (job.get("with") or {}):
            fail("cd.yml does not pass release-tag to the reusable workflow")
        # The publish job's grants are an invariant, not a scenario choice: job
        # permissions cannot be conditional, so the caller must name every one the
        # reusable workflow declares or the difference is silently discarded (D21).
        # id-token is what Sigstore signs the provenance with; without it the
        # attestation step fails on an identity error rather than a permission one.
        want = {"contents": "read", "packages": "write",
                "id-token": "write", "attestations": "write"}
        got = job.get("permissions", {})
        if got != want:
            fail(f"cd.yml grants {got!r}, expected exactly {want!r}")
        # Both attestations follow their answers, and the README promises only
        # what the release produces. The grants above stay either way: turning
        # an attestation off skips its steps, it does not change the job.
        attest = expect.get("attestations", True)
        for key in ("attest-provenance", "attest-sbom"):
            if (job.get("with") or {}).get(key) is not attest:
                fail(f"cd.yml passes {key}={(job.get('with') or {}).get(key)!r}, expected {attest!r}")
        readme = (out / "README.md").read_text(encoding="utf-8")
        for claim in ("signed SLSA build provenance", "signed CycloneDX SBOM",
                      "Verify the `.nupkg` file itself"):
            if (claim in readme) is not attest:
                fail(f"README {'omits' if attest else 'still claims'} '{claim}'")
        # Without --hostname, gh addresses github.com, and on any other instance
        # every documented command fails with a 404 naming neither the host nor
        # the cause. The example profile's registry is nuget.pkg.github.com.
        host = expect.get("gh_host", "github.com")
        verify = [ln for ln in readme.splitlines() if ln.startswith("gh attestation verify ")]
        if attest and not verify:
            fail("README has no `gh attestation verify` command")
        for ln in verify:
            if f" --hostname {host} " not in f"{ln} ":
                fail(f"README verify command lacks --hostname {host}: {ln}")

    if expect.get("packs_legacy"):
        nuspec = out / "src/MatrixProbe/MatrixProbe.nuspec"
        root = ET.parse(nuspec).getroot()
        ns = {"n": "http://schemas.microsoft.com/packaging/2013/05/nuspec.xsd"}
        meta = root.find("n:metadata", ns)
        if meta is None:
            fail(".nuspec has no <metadata> element")
            return
        found = {el.tag.split("}")[-1]: (el.text or "") for el in meta}

        # Tokens, not literals. `nuget pack <project>.csproj` fills these from the
        # project and AssemblyInfo; a literal here is a second copy of a value that
        # already exists in the assembly, with nothing checking the two agree.
        for element, token in (("id", "$id$"), ("version", "$version$"),
                               ("title", "$title$"), ("authors", "$author$"),
                               ("description", "$description$")):
            if found.get(element) != token:
                fail(f".nuspec <{element}> is {found.get(element)!r}, expected the token {token}")

        # $author$ resolves from AssemblyCompany. Without the attribute nuget pack
        # fails on a required element, and the failure names the manifest rather
        # than the assembly it actually came from.
        info = (out / "src/MatrixProbe/Properties/AssemblyInfo.cs").read_text(encoding="utf-8")
        for attr in ("AssemblyCompany", "AssemblyTitle", "AssemblyDescription"):
            if attr not in info:
                fail(f"AssemblyInfo.cs has no {attr}; the .nuspec token that reads it cannot resolve")

        # Supplied by CI via -Properties, because the URL is knowable only at run
        # time and GitHub Packages uses it to associate the package with a repo.
        repo = meta.find("n:repository", ns)
        if repo is None or repo.get("url") != "$repositoryUrl$":
            fail(".nuspec <repository url> is not the $repositoryUrl$ token")

    if host := expect.get("registry_host"):
        # A repo-wide sweep, not a per-file check: the bug this guards against was
        # four hardcoded copies of github.com's registry, and the fourth would have
        # been missed by anything narrower. github.com and a data-residency tenant
        # differ by more than the domain, so no substitution recovers a stale one.
        stale = sorted(
            str(f.relative_to(out)) for f in out.rglob("*")
            if f.is_file() and "nuget.pkg.github.com" in
            f.read_text(encoding="utf-8", errors="ignore")
        )
        if stale:
            fail(f"github.com's registry survives in {stale} despite host {host}")

        cfg = (out / "nuget.config").read_text(encoding="utf-8")
        if host not in cfg:
            fail(f"nuget.config does not use the configured registry {host}")

        cd = yaml.safe_load((out / ".github/workflows/cd.yml").read_text(encoding="utf-8"))
        if (cd["jobs"]["dotnet"].get("with") or {}).get("package-registry-host") != host:
            fail("cd.yml does not pass package-registry-host to the reusable workflow")

    if prefixes := expect.get("source_mapping"):
        ns = {"n": ""}
        root = ET.parse(out / "nuget.config").getroot()
        m = root.find("packageSourceMapping")
        if m is None:
            fail("nuget.config has no <packageSourceMapping>")
            return
        got = {ps.get("key"): [p.get("pattern") for p in ps.findall("package")]
               for ps in m.findall("packageSource")}

        # `*` on the public source is required, not stylistic: mapping is
        # all-or-nothing, so without a default every transitive package fails to
        # resolve with NU1100.
        if got.get("nuget.org") != ["*"]:
            fail(f"nuget.org must map exactly ['*'], got {got.get('nuget.org')!r}")

        # Longest prefix wins, so each of these beats `*` and pins those IDs to
        # the internal feed alone. Compared as a whole list: a missing pattern is
        # the failure mode, and it is invisible if only the first is checked.
        want = [f"{p}*" for p in prefixes]
        if got.get("github") != want:
            fail(f"github must map {want!r}, got {got.get('github')!r}")

    if want_dir := expect.get("namespace_dir"):
        # Compared against the directory listing, not a path test: `Path.exists()`
        # is case-insensitive on Windows and would pass on a wrongly-cased name.
        got = sorted(d.name for d in (out / "src").iterdir() if d.is_dir())
        if want_dir not in got:
            fail(f"src/ must contain a directory named exactly {want_dir!r}, got {got}")

    if pkg_id := expect.get("package_id"):
        # The PackageId is what an internal_package_prefixes entry matches, so a
        # dotted project name only buys anything if the dots survive to here.
        csproj = next(iter(sorted((out / "src").rglob("*.csproj"))), None)
        if csproj is None:
            fail("no csproj under src/ to check PackageId on")
        elif f"<PackageId>{pkg_id}</PackageId>" not in csproj.read_text(encoding="utf-8"):
            fail(f"csproj does not declare <PackageId>{pkg_id}</PackageId>")

    if expect.get("consumes_org_feed"):
        # The msbuild path in _dotnet-ci.yml credentials the feed with
        # `nuget sources update -Name github`, which matches this key by name.
        # Rename it here and the reusable workflow stops authenticating — it does
        # not error, it restores anonymously and 401s somewhere else entirely.
        srcs = {a.get("key") for a in
                ET.parse(out / "nuget.config").getroot()
                  .find("packageSources").findall("add")}
        if "github" not in srcs:
            fail(f"nuget.config must define a source keyed 'github' — the "
                 f"reusable workflow credentials it by that name; got {sorted(srcs)}")

        # Dependabot gets no GITHUB_TOKEN for private registries. Without this it
        # 401s weekly and silently, which reads as "dependencies are fine".
        db = yaml.safe_load((out / ".github/dependabot.yml").read_text(encoding="utf-8"))
        reg = (db.get("registries") or {}).get("org-packages")
        if not reg or reg.get("type") != "nuget-feed":
            fail("dependabot.yml has no org-packages nuget-feed registry")
        elif "DEPENDABOT_PACKAGES_TOKEN" not in str(reg.get("token")):
            fail(f"registry token is {reg.get('token')!r}, expected the Dependabot secret")
        nuget = [u for u in db["updates"] if u["package-ecosystem"] == "nuget"]
        if not nuget or "org-packages" not in (nuget[0].get("registries") or []):
            fail("the nuget ecosystem does not reference the org-packages registry")

        ci = yaml.safe_load((out / ".github/workflows/ci.yml").read_text(encoding="utf-8"))
        job = ci["jobs"]["dotnet"]
        if job.get("permissions", {}).get("packages") != "read":
            fail("consuming repo does not grant packages: read")
        if (job.get("with") or {}).get("consume-org-packages") is not True:
            fail("consuming repo does not pass consume-org-packages to the workflow")
        # No credential may ever be committed; CI supplies one at run time.
        cfg = (out / "nuget.config").read_text(encoding="utf-8")
        for leak in ("password", "ClearTextPassword", "apikey"):
            if leak.lower() in cfg.lower().replace("--password", ""):
                fail(f"nuget.config appears to carry a credential ({leak})")

    if expect.get("no_precommit_ecosystem"):
        db = yaml.safe_load((out / ".github/dependabot.yml").read_text(encoding="utf-8"))
        # Guarded by the caller: this expectation is only set where the updater
        # is on. Asserting it with no file would be asserting nothing.
        ecos = [u["package-ecosystem"] for u in db["updates"]]
        if "pre-commit" in ecos:
            fail("dependabot declares a pre-commit ecosystem with no config file")


def check_reusable_workflows() -> list[str]:
    """The scenario sweep only sees generated repositories, and the reusable
    workflows are not copied into one. Two of the four places that hardcoded
    github.com's registry lived here, so they need their own check."""
    errs = []
    # `_*.yml`, not `_dotnet-*.yml`: the glob is the definition of "reusable
    # workflow" here, and _semgrep.yml would otherwise go unchecked entirely.
    workflows = sorted((REPO_ROOT / ".github/workflows").glob("_*.yml"))
    if not workflows:
        # A glob matching nothing would otherwise report success having checked
        # nothing — the failure this whole function exists to prevent.
        return ["no reusable workflows found: .github/workflows/_*.yml matched nothing"]
    for wf in workflows:
        for n, line in enumerate(wf.read_text(encoding="utf-8").splitlines(), 1):
            # Every consumer of this template is on github.com, so a GHE.com
            # registry left as an input default is wrong everywhere it is used.
            # Descriptions may still mention the GHE.com shape; defaults may not.
            stripped = line.strip()
            if stripped.startswith("default:") and ".ghe.com" in stripped:
                errs.append(f"{wf.name}:{n}: a GHE.com registry cannot resolve "
                            f"on github.com: {stripped}")
    return errs


def main() -> int:
    if not shutil.which("copier"):
        sys.exit("copier not found: uv tool install copier (or pipx install copier)")
    have_zizmor = shutil.which("zizmor") is not None
    if not have_zizmor:
        print("note: zizmor not installed — skipping workflow analysis\n")

    failures: list[str] = []
    failures += check_reusable_workflows()
    work = Path(tempfile.mkdtemp())

    try:
        for sc in SCENARIOS:
            name = sc["name"]
            errs: list[str] = []
            fail = lambda msg, _n=name, _e=errs: _e.append(msg)  # noqa: E731
            out = work / name

            try:
                generate(out, sc["tier1"], sc["tier2"], sc.get("omit", ()),
                         sc.get("preexisting"))
            except subprocess.CalledProcessError as e:
                failures.append(f"{name}: generation failed\n{e.stderr}")
                print(f"  FAIL  {name} — generation failed")
                continue

            for rel in sc["present"]:
                if not (out / rel).exists():
                    fail(f"missing {rel}")
            for rel in sc["absent"]:
                if (out / rel).exists():
                    fail(f"should not exist: {rel}")
            # A file the repository already owned must come through adoption byte
            # for byte. Anything less is data loss in someone's real repository,
            # and --overwrite means it happens without a prompt.
            for rel in sc.get("survives", []):
                body = sc["preexisting"][rel]
                if not (out / rel).exists():
                    fail(f"adoption deleted a file the repository already had: {rel}")
                elif (out / rel).read_text(encoding="utf-8") != body:
                    fail(f"adoption overwrote a file the repository already had: {rel}")
            # ...and one the repository owned that is NOT in the skip list must be
            # imposed, or the skip list has quietly grown.
            for rel in sc.get("replaces", []):
                body = sc["preexisting"][rel]
                if (out / rel).read_text(encoding="utf-8") == body:
                    fail(f"adoption left {rel} untouched; it is a control the "
                         f"paved road must impose")

            # Packaging is opt-in. Any scenario that did not ask for it must emit no CD
            # caller — an unrequested publishing workflow is worse than a missing one.
            if sc["tier1"].get("packaging", "none") == "none":
                if (out / ".github/workflows/cd.yml").exists():
                    fail("cd.yml emitted for a repo that does not publish packages")

            # The mirror of the sweep below, and the more important half: adopt
            # mode's gating is a NEGATED condition, and a negated condition on an
            # answer missing from the render context evaluates true — switching
            # suppression on for a repository that asked for a skeleton. That
            # failure produces a repo that is merely emptier than expected, which
            # no per-scenario "present" list of paved-road files would notice.
            if scaffolds(sc):
                if not list(out.rglob("*.sln")):
                    fail("a greenfield repo got no .sln — skeleton suppression "
                         "leaked into a scenario that asked for a skeleton")
                if not list(out.rglob("*.csproj")):
                    fail("a greenfield repo got no project file")
                for d in ("src", "tests"):
                    if not (out / d).is_dir():
                        fail(f"a greenfield repo got no {d}/ directory")

            # Adopt mode's whole contract is an absence, so it is asserted as a
            # sweep rather than a per-scenario list: a skeleton file added later
            # OUTSIDE src/ or tests/ would slip past a hand-maintained "absent"
            # entry, land on a real repository's code, and nothing would say so.
            if not scaffolds(sc):
                # Files the scenario planted are the repository's own. Judging on
                # "none exist" would fail a repository that keeps its projects in
                # the root, which is a layout the pipeline explicitly allows.
                theirs = set(sc.get("preexisting", {}))
                strays = sorted(
                    rel for rel in (
                        str(f.relative_to(out)).replace("\\", "/")
                        for pat in ("*.csproj", "*.sln", "*.nuspec", "packages.config")
                        for f in out.rglob(pat)
                    ) if rel not in theirs
                )
                if strays:
                    fail(f"adopt mode emitted project files onto an existing "
                         f"repository: {strays}")
                for d in ("src", "tests"):
                    if (out / d).exists():
                        fail(f"adopt mode created {d}/ beside the repository's own")

            # Consuming is opt-in. An unrequested nuget.config would point at a feed
            # the repo cannot reach, invisible until someone reads the generated output.
            if not sc["tier2"].get("consume_org_packages"):
                if (out / "nuget.config").exists():
                    fail("nuget.config emitted for a repo that consumes no org packages")

            if (not sc["tier2"].get("consume_org_packages")
                    and sc["tier2"].get("dependabot_enabled", True)):
                db = yaml.safe_load(
                    (out / ".github/dependabot.yml").read_text(encoding="utf-8"))
                if db.get("registries"):
                    fail("dependabot registries emitted for a repo that consumes "
                         "no org packages — it names a secret that will not exist")

            if not sc["tier2"].get("consume_org_packages"):
                pass
            elif not sc["tier2"].get("internal_package_prefixes"):
                cfg = (out / "nuget.config").read_text(encoding="utf-8")
                if "packageSourceMapping" in cfg:
                    fail("source mapping emitted with no prefix to map — every "
                         "package would need a pattern and restore would fail")

            # Swept over EVERY scenario, not just ones that opt in: a SAST job
            # appearing when Semgrep is managed externally, or vanishing when it
            # is not, is precisely the silent change this split exists to make
            # visible — and neither would show up in a "present" list.
            # Copilot review guidance in every repository. Checked rendered, not
            # just present: a leaked Jinja delimiter, or a project line that names
            # no flavor, steers every review with nonsense. Skipped when the
            # scenario brought its own (adopt mode keeps theirs).
            guide = out / ".github/copilot-instructions.md"
            if ".github/copilot-instructions.md" in (sc.get("preexisting") or {}):
                pass
            elif not guide.exists():
                fail("no .github/copilot-instructions.md generated")
            else:
                g = guide.read_text(encoding="utf-8")
                if "{%" in g or "{{" in g.replace("${{ github.event.* }}", ""):
                    fail("copilot-instructions.md contains unrendered Jinja")
                if ".NET" not in g.split("## What to prioritize")[0]:
                    fail("copilot-instructions.md project line names no .NET flavor")

            ci_path = out / ".github/workflows/ci.yml"
            ci_text = ci_path.read_text(encoding="utf-8")
            ci_jobs = yaml.safe_load(ci_text)["jobs"]
            pin = lambda u: u.split("@", 1)[1].split()[0] if "@" in u else ""

            # zizmor is unconditional. If this job ever becomes conditional the
            # check keeps reporting green on a skip, which is the failure mode the
            # whole three-workflow split exists to avoid.
            if "actions" not in ci_jobs:
                fail("ci.yml emits no actions job, so nothing analyses the "
                     "workflows and no check reports")
            elif "_workflow-analysis.yml" not in str(ci_jobs["actions"].get("uses", "")):
                fail(f"the actions job does not call _workflow-analysis.yml: "
                     f"{ci_jobs['actions'].get('uses')!r}")

            # The secret scan is unconditional for the same reason: a profile
            # that could switch it off reopens the gap it closes. It forwards
            # no secrets, so it also runs on Dependabot pull requests.
            scan_job = ci_jobs.get("secrets") or {}
            if "_secrets.yml" not in str(scan_job.get("uses", "")):
                fail(f"ci.yml emits no secrets job calling _secrets.yml: "
                     f"{scan_job.get('uses')!r}")
            elif scan_job.get("if") or scan_job.get("secrets"):
                fail("the secrets job is conditional or forwards secrets")

            if sc["tier2"].get("semgrep_mode") == "managed":
                if "security" in ci_jobs:
                    fail("ci.yml emits a security job while Semgrep is managed "
                         "outside the pipeline")
                # Belt and braces: a commented-out or differently-keyed reference
                # would still pin this repo to a workflow it must not call.
                if "_semgrep.yml" in ci_text:
                    fail("ci.yml still references _semgrep.yml while Semgrep is "
                         "managed outside the pipeline")

                # Managed scanning leaves GHAS with no record of what Semgrep
                # found unless this workflow imports it. Emitting the file is
                # not enough — every one of these being wrong produces a
                # workflow that runs, goes green, and publishes nothing.
                ghas = out / ".github" / "workflows" / "semgrep-to-ghas.yml"
                # Guarded rather than assumed. The `present` list above already
                # reports a missing file; reading it unconditionally here would
                # raise instead, aborting the whole matrix mid-run so that every
                # later scenario silently never executes.
                ghas_doc = (yaml.safe_load(ghas.read_text(encoding="utf-8"))
                            if ghas.exists() else {})
                ghas_job = (ghas_doc.get("jobs") or {}).get("semgrep") or {}

                if not ghas.exists():
                    pass  # already reported as a missing expected file
                elif "_semgrep-to-ghas.yml" not in str(ghas_job.get("uses", "")):
                    fail(f"semgrep-to-ghas.yml does not call _semgrep-to-ghas.yml: "
                         f"{ghas_job.get('uses')!r}")

                slug = (ghas_job.get("with") or {}).get("deployment-slug")
                if ghas.exists() and slug != "example-deployment":
                    fail(f"deployment-slug is {slug!r}, so the workflow would query "
                         f"the wrong Semgrep deployment or none at all")

                if ghas.exists() and "SEMGREP_API_TOKEN" not in (ghas_job.get("secrets") or {}):
                    fail("semgrep-to-ghas.yml forwards no SEMGREP_API_TOKEN, so every "
                         "run fails on a 401 it cannot distinguish from no findings")

                # Permissions only REDUCE down a reusable-workflow chain, so a
                # caller short of any of these silently takes it away from the
                # called job, whatever that job declares.
                perms = ghas_job.get("permissions") or {}
                for scope, value in (("security-events", "write"),
                                     ("actions", "read"),
                                     ("contents", "read")):
                    if ghas.exists() and perms.get(scope) != value:
                        fail(f"semgrep-to-ghas.yml grants {scope}: {perms.get(scope)!r}, "
                             f"expected {value!r} — permissions intersect down the chain, "
                             f"so the called job cannot get it back")

                # A pull_request trigger would make this look like a gate. It is
                # not one: it reports findings Semgrep already produced for the
                # default branch, which says nothing about the pull request.
                if "pull_request" in (ghas_doc.get(True) or ghas_doc.get("on") or {}):  # noqa: E501 — {} when absent
                    fail("semgrep-to-ghas.yml runs on pull_request, which presents "
                         "default-branch findings as if they described the PR")
            else:
                if "security" not in ci_jobs:
                    fail("ci.yml emits no security job, so nothing runs application "
                         "SAST and no check reports")
                elif "_semgrep.yml" not in str(ci_jobs["security"].get("uses", "")):
                    fail(f"the security job does not call _semgrep.yml: "
                         f"{ci_jobs['security'].get('uses')!r}")
                else:
                    # The edition must be TOLD to the called workflow. Omitting
                    # it does not fail generation - it fails at run time on a
                    # missing required input, in every repository at once.
                    mode = sc["tier2"].get("semgrep_mode", "ci-community")
                    edition = (ci_jobs["security"].get("with") or {}).get("edition")
                    if edition != mode:
                        fail(f"the security job passes edition={edition!r}, expected "
                             f"{mode!r} - the called workflow would scan with the "
                             f"wrong edition or fail on a missing input")

                    # The token pairs with the edition, both directions. Sending
                    # it under ci-community is harmless but misleading; omitting
                    # it under ci-platform means the platform scan has no token
                    # and no Community Edition to fall back to.
                    forwarded = "SEMGREP_APP_TOKEN" in (ci_jobs["security"].get("secrets") or {})
                    if mode == "ci-platform" and not forwarded:
                        fail("ci-platform forwards no SEMGREP_APP_TOKEN, so the "
                             "platform scan runs tokenless with nothing to degrade to")
                    if mode == "ci-community" and forwarded:
                        fail("ci-community forwards SEMGREP_APP_TOKEN, which claims a "
                             "platform scan the edition does not ask for")

            # SCA is its own workflow, not a job in ci.yml, so `supply-chain /
            # SCA` can be required independently of `security / SAST`.
            #
            # The pull_request trigger is the ASSERTION, not the hazard.
            # Resolution builds the project, but _dotnet-ci.yml already builds on
            # every pull request with the same token, so a narrower trigger buys
            # nothing and costs the scan its purpose: a CVE reported after the
            # merge gates nothing.
            sca = out / ".github" / "workflows" / "semgrep-sca.yml"
            if sc["tier2"].get("semgrep_sca_mode") == "ci-platform":
                if not sca.exists():
                    fail("semgrep-sca.yml missing while semgrep_sca_mode is ci-platform")
                else:
                    sca_doc = yaml.safe_load(sca.read_text(encoding="utf-8"))
                    triggers = sca_doc.get(True) or sca_doc.get("on") or {}
                    if "pull_request" not in triggers:
                        fail(f"semgrep-sca.yml has no pull_request trigger: "
                             f"{sorted(triggers)} - a vulnerable dependency would only "
                             f"be reported after it merged, which gates nothing")
                    if "push" not in triggers:
                        fail(f"semgrep-sca.yml has no push trigger: {sorted(triggers)} - "
                             f"nothing would re-scan the default branch on a merge")
                    if "schedule" not in triggers:
                        fail(f"semgrep-sca.yml has no schedule: {sorted(triggers)} - a quiet "
                             f"repository would never be re-scanned, and a CVE disclosed "
                             f"against a dependency that merged clean is never 'introduced' "
                             f"by any pull request")

                    job = (sca_doc.get("jobs") or {}).get("supply-chain") or {}
                    if "_semgrep-sca.yml" not in str(job.get("uses", "")):
                        fail(f"semgrep-sca.yml does not call _semgrep-sca.yml: "
                             f"{job.get('uses')!r}")
                    if "SEMGREP_APP_TOKEN" not in (job.get("secrets") or {}):
                        fail("semgrep-sca.yml forwards no SEMGREP_APP_TOKEN; Supply "
                             "Chain has no Community Edition to fall back to")
                    if sc["tier2"].get("consume_org_packages"):
                        perms = job.get("permissions") or {}
                        if perms.get("packages") != "read":
                            fail("semgrep-sca.yml lacks packages: read, so resolution "
                                 "cannot restore internal packages and their transitive "
                                 "dependencies go missing from the inventory")
            elif sca.exists():
                fail("semgrep-sca.yml emitted while semgrep_sca_mode is not ci-platform")

            # The import publishes Supply Chain findings to code scanning, and it
            # reads Semgrep's API, so it is needed whichever scanner produced
            # them. Gated on ci-platform alone, switching to managed would stop
            # findings reaching code scanning with nothing reporting it.
            answers = yaml.safe_load((out / ".copier-answers.yml").read_text(encoding="utf-8"))
            sca_mode = answers.get("semgrep_sca_mode")
            imp = out / ".github" / "workflows" / "semgrep-sca-to-ghas.yml"
            if imp.exists() != (sca_mode in ("ci-platform", "managed")):
                fail(f"semgrep-sca-to-ghas.yml present is {imp.exists()} while "
                     f"semgrep_sca_mode is {sca_mode!r}")

            # Under managed scanning the merge gate is the Semgrep app's own check,
            # and the README must name it among the checks to require.
            readme = out / "README.md"
            if readme.exists() and "## Post-generation checklist" in readme.read_text(encoding="utf-8"):
                listed = "- `semgrep-cloud-platform/scan`" in readme.read_text(encoding="utf-8")
                managed = "managed" in (answers.get("semgrep_mode"), sca_mode)
                if listed != managed:
                    fail(f"README lists semgrep-cloud-platform/scan as a required check: "
                         f"{listed}, but a managed Semgrep scan is {managed}")

            # Three caller jobs now carry a pin each. An update that moved one and
            # not the others would run mismatched workflow versions against the
            # same commit — a new failure mode the split introduces, so it is
            # checked across every job rather than job by job.
            pins = {j: pin(str(v.get("uses", ""))) for j, v in ci_jobs.items()}
            if len(set(pins.values())) != 1:
                fail(f"caller jobs are pinned to different refs: {pins}")

            # A scenario that did not ask for solution_path must emit no
            # solution-path key at all, not an empty one — that is what keeps
            # every already-generated repository byte-identical on its next
            # update. Swept, because an unwanted key appearing is exactly what a
            # "present" list would never notice.
            if not sc["tier1"].get("solution_path"):
                for wf in ("ci.yml", "cd.yml"):
                    path = out / ".github/workflows" / wf
                    if not path.exists():
                        continue
                    job = yaml.safe_load(
                        path.read_text(encoding="utf-8"))["jobs"]["dotnet"]
                    if "solution-path" in (job.get("with") or {}):
                        fail(f"{wf} passes solution-path for a repo that did not "
                             f"set solution_path")

            # The CI caller's packages grant is an invariant, not a scenario choice.
            # Job permissions cannot be conditional, so the reusable workflow's build
            # job declares packages: read unconditionally and every caller must match
            # it. What must never drift is the level: CI reads packages, only CD
            # writes them, and a read grant widened to write would publish from a
            # pull request.
            ci_job = yaml.safe_load(
                (out / ".github/workflows/ci.yml").read_text(encoding="utf-8")
            )["jobs"]["dotnet"]
            if ci_job.get("permissions", {}).get("packages") != "read":
                fail("ci.yml does not grant exactly packages: read on the caller job")

            # A .nuspec exists only where the .NET CLI cannot pack: non-SDK
            # projects that publish. Anywhere else it is a second manifest
            # competing with the csproj, and `dotnet pack` silently prefers it —
            # so the package would take its metadata from a file nobody edits.
            # ...and only where a skeleton was generated at all. In adopt mode the
            # repository owns its own packaging metadata, so a generated .nuspec
            # would be exactly the competing second manifest described above.
            wants_nuspec = (sc["tier1"].get("packaging") == "nuget"
                            and sc["tier1"].get("dotnet_flavor") == "netframework-legacy"
                            and scaffolds(sc))
            nuspecs = sorted(str(f.relative_to(out)) for f in out.rglob("*.nuspec"))
            if wants_nuspec:
                if len(nuspecs) != 1:
                    fail(f"expected exactly one .nuspec, found {nuspecs}")
            elif nuspecs:
                fail(f".nuspec emitted for a repo that does not need one: {nuspecs}")

            # Coverage is collected by dotnet-coverage in the reusable workflow,
            # which spans every project shape. coverlet only collects through the
            # VSTest data collector on SDK-style projects, so a stray reference
            # would mean two collectors wired for one number, and the generated
            # repo would carry a package nothing consumes. Checked across every
            # scenario rather than one, because this is a repo-wide invariant.
            for path in out.rglob("*"):
                if not path.is_file():
                    continue
                try:
                    body = path.read_text(encoding="utf-8")
                except (UnicodeDecodeError, OSError):
                    continue
                if "coverlet" in body.lower():
                    fail(f"{path.relative_to(out)} still references coverlet")

            # Every emitted XML file must PARSE. A generated nuget.config once shipped
            # with `--` inside an XML comment, which is illegal and made every restore
            # in every consuming repo fail — invisible to a check that only asserts the
            # file exists.
            for xml_path in sorted(out.rglob("*.config")) + sorted(out.rglob("*.csproj")) + sorted(out.rglob("*.props")):
                try:
                    ET.parse(xml_path)
                except ET.ParseError as e:
                    fail(f"{xml_path.relative_to(out)} is not valid XML: {e}")

            # Every emitted workflow must be parseable and clean.
            for wf in sorted((out / ".github/workflows").glob("*.yml")):
                try:
                    yaml.safe_load(wf.read_text(encoding="utf-8"))
                except yaml.YAMLError as e:
                    fail(f"invalid YAML in {wf.name}: {e}")

            check_expectations(out, sc["expect"], fail)

            if have_zizmor:
                r = subprocess.run(["zizmor", "--no-online-audits", "--persona=pedantic", str(out)],
                                   capture_output=True, text=True,
                                   encoding="utf-8", errors="replace")
                if r.returncode != 0:
                    fail(f"zizmor findings:\n{r.stdout}")

            if errs:
                failures.extend(f"{name}: {e}" for e in errs)
                print(f"  FAIL  {name:20} {sc['why']}")
                for e in errs:
                    print(f"          - {e.splitlines()[0]}")
            else:
                print(f"  ok    {name:20} {sc['why']}")
    finally:
        shutil.rmtree(work, ignore_errors=True)

    print()
    if failures:
        print(f"{len(failures)} failure(s) across {len(SCENARIOS)} scenarios")
        for f in failures:
            print(f"\n--- {f}")
        return 1
    print(f"all {len(SCENARIOS)} scenarios generated and asserted clean")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
