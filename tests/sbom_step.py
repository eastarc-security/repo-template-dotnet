#!/usr/bin/env python3
"""Run the "Generate SBOM" step from _dotnet-cd.yml and assert what it wrote.

An SBOM is attested and published with the package, permanently, so a wrong
one is worse than none: it is a signed statement that the package depends on
things it does not, or does not depend on things it does. Every check below is
a way the step could produce that and still exit 0:

  test packages     a test framework listed as a dependency of the library.
                    CycloneDX drops test projects by reading IsTestProject,
                    which a non-SDK project never sets, so the msbuild path has
                    to choose its input itself. Asserted on both paths. On the
                    SDK path --exclude-dev also drops the test project's
                    packages, so this fails only when both flags are gone.
  real dependencies a step that scanned the wrong input would pass the check
                    above with an empty list. So the library is given a real
                    dependency, and it must appear.
  root component    the attestation names the package, so the SBOM's root must
                    be that package at the released version, not 0.0.0.
  no dependencies   a packable project with no packages.config is a valid,
                    empty SBOM, not a failure (msbuild path).

The step is extracted from the workflow itself rather than kept in a separate
script, so the tested code is the shipped code. It needs the network (the
CycloneDX tool and Newtonsoft.Json come from nuget.org), and for the msbuild
toolchain, Windows with nuget.exe on PATH.

    python3 tests/sbom_step.py dotnet examples/dotnet-minimal
    python3 tests/sbom_step.py msbuild <a generated legacy repo with packaging=nuget>
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

import yaml

WORKFLOW = Path(__file__).resolve().parent.parent / ".github" / "workflows" / "_dotnet-cd.yml"
STEP_NAME = "Generate SBOM"
# What the step reads from its env:. A new one would be missing here, and the
# step would run with it unset; failing is better than testing something else.
STEP_ENV = {"VERSION", "DOTNET_TOOLCHAIN", "SOLUTION_PATH", "REPOSITORY"}

VERSION = "2.3.4-rc.1"
REPOSITORY = "your-org/sbom-probe"
DEPENDENCY = ("Newtonsoft.Json", "13.0.3")
TEST_PACKAGES = {
    "dotnet": {"xunit", "xunit.core", "Microsoft.NET.Test.Sdk"},
    "msbuild": {"NUnit", "NUnit3TestAdapter"},
}

failures: list[str] = []


def check(label: str, ok: bool, detail: str = "") -> None:
    print(f"  {'OK  ' if ok else 'FAIL'}  {label}{'' if ok else f' — {detail}'}")
    if not ok:
        failures.append(label)


def step_script() -> str:
    doc = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    for step in doc["jobs"]["publish"]["steps"]:
        if step.get("name") == STEP_NAME:
            if "shell" in step:
                sys.exit(f"'{STEP_NAME}' sets its own shell — this test assumes the job's bash")
            env = set(step.get("env", {}))
            if env != STEP_ENV:
                sys.exit(f"'{STEP_NAME}' env is {sorted(env)}, this test sets {sorted(STEP_ENV)}")
            return step["run"]
    sys.exit(f"no step named '{STEP_NAME}' in {WORKFLOW.name}")


def bash() -> str:
    """The job's shell: bash, which on a Windows runner is Git Bash.

    Never a bare `bash` on Windows: that can be WSL's, which sees a different
    filesystem and has no dotnet. Found through git, which Git Bash ships with.
    """
    if os.name != "nt":
        return "bash"
    exec_path = subprocess.run(["git", "--exec-path"], capture_output=True, text=True,
                               check=True).stdout.strip()
    git_root = Path(exec_path).parents[2]  # <root>/mingw64/libexec/git-core
    candidate = git_root / "bin" / "bash.exe"
    if not candidate.is_file():
        sys.exit(f"Git Bash not found at {candidate}")
    return str(candidate)


def run_step(repo: Path, runner_temp: Path, toolchain: str, script: str) -> subprocess.CompletedProcess:
    runner_temp.mkdir(parents=True, exist_ok=True)
    script_file = runner_temp / "step.sh"
    script_file.write_text(script, encoding="utf-8", newline="\n")
    env = {
        **os.environ,
        "RUNNER_TEMP": str(runner_temp),
        "VERSION": VERSION,
        "DOTNET_TOOLCHAIN": toolchain,
        "SOLUTION_PATH": "",
        "REPOSITORY": REPOSITORY,
    }
    # The job's flags: `bash --noprofile --norc -Eeuo pipefail {0}`.
    return subprocess.run(
        [bash(), "--noprofile", "--norc", "-Eeuo", "pipefail", str(script_file)],
        cwd=repo, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace",
    )


def sbom_of(runner_temp: Path) -> dict | None:
    path = runner_temp / "sbom" / "sbom.cdx.json"
    if not path.is_file():
        return None
    return json.loads(path.read_text(encoding="utf-8"))


def components(sbom: dict) -> dict[str, str]:
    return {c["name"]: c["version"] for c in sbom.get("components") or []}


def assert_sbom(label: str, result: subprocess.CompletedProcess, sbom: dict | None,
                name: str, expect_dependency: bool, toolchain: str) -> None:
    check(f"{label}: step exits 0", result.returncode == 0,
          (result.stdout + result.stderr)[-1500:])
    check(f"{label}: wrote sbom.cdx.json", sbom is not None)
    if sbom is None:
        return
    check(f"{label}: is CycloneDX 1.6",
          sbom.get("bomFormat") == "CycloneDX" and sbom.get("specVersion") == "1.6",
          f"{sbom.get('bomFormat')} {sbom.get('specVersion')}")
    root = sbom.get("metadata", {}).get("component", {})
    check(f"{label}: root component is the package at the released version",
          root.get("name") == name and root.get("version") == VERSION
          and root.get("type") == "library",
          str(root))
    found = components(sbom)
    if expect_dependency:
        check(f"{label}: lists the library's dependency",
              found.get(DEPENDENCY[0]) == DEPENDENCY[1], str(sorted(found)))
    else:
        check(f"{label}: lists nothing for a project with no packages", not found, str(sorted(found)))
    leaked = TEST_PACKAGES[toolchain] & set(found)
    check(f"{label}: lists no test-only package", not leaked, str(sorted(leaked)))


def library_project(repo: Path, toolchain: str) -> Path:
    """The one project that ships: not under tests/, and on the msbuild path the
    one with a sibling .nuspec, which is how Pack (nuget) decides."""
    projects = [p for p in repo.rglob("*.csproj")
                if "tests" not in p.relative_to(repo).parts
                and "packages" not in p.relative_to(repo).parts]
    if toolchain == "msbuild":
        projects = [p for p in projects if p.with_suffix(".nuspec").is_file()]
    if len(projects) != 1:
        sys.exit(f"expected one library project in {repo}, found {projects}")
    return projects[0]


def native(cmd: list[str], cwd: Path) -> None:
    result = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True,
                            encoding="utf-8", errors="replace")
    if result.returncode != 0:
        sys.exit(f"{' '.join(cmd)} failed:\n{result.stdout[-2000:]}\n{result.stderr[-2000:]}")


def dotnet_case(source: Path, tmp: Path, script: str) -> None:
    repo = tmp / "sdk"
    shutil.copytree(source, repo, ignore=shutil.ignore_patterns("bin", "obj", "artifacts"))
    lib = library_project(repo, "dotnet")
    native(["dotnet", "add", str(lib), "package", DEPENDENCY[0], "--version", DEPENDENCY[1],
            "--no-restore"], repo)
    native(["dotnet", "restore"], repo)
    native(["dotnet", "pack", "--configuration", "Release", "--no-restore",
            f"-p:Version={VERSION}", "--output", "./artifacts"], repo)

    packed = sorted(repo.glob("artifacts/*.nupkg"))
    if len(packed) != 1:
        sys.exit(f"expected one package from {source}, got {[p.name for p in packed]}")
    package_id = packed[0].name[: -len(f".{VERSION}.nupkg")]

    runner_temp = tmp / "rt-sdk"
    result = run_step(repo, runner_temp, "dotnet", script)
    assert_sbom("dotnet, one package", result, sbom_of(runner_temp), package_id, True, "dotnet")
    if sbom := sbom_of(runner_temp):
        check("dotnet, one package: root carries the NuGet purl",
              sbom["metadata"]["component"].get("purl") == f"pkg:nuget/{package_id}@{VERSION}",
              str(sbom["metadata"]["component"].get("purl")))

    # Two packages: the root cannot be either of them, so it is the repository.
    (repo / "artifacts" / f"Second.{VERSION}.nupkg").write_bytes(packed[0].read_bytes())
    runner_temp = tmp / "rt-sdk-two"
    result = run_step(repo, runner_temp, "dotnet", script)
    assert_sbom("dotnet, two packages", result, sbom_of(runner_temp),
                REPOSITORY.split("/")[1], True, "dotnet")


def msbuild_case(source: Path, tmp: Path, script: str) -> None:
    if os.name != "nt":
        sys.exit("the msbuild toolchain runs on Windows only")
    packed = sorted(source.glob("artifacts/*.nupkg"))
    if len(packed) != 1:
        sys.exit(f"expected {source} to be packed already (one artifacts/*.nupkg), "
                 f"got {[p.name for p in packed]}")
    # Read from the manifest, not the filename: an ID can contain dots, so the
    # name alone does not say where the ID ends and the version begins. The
    # copy is then named for this test's VERSION, which is what the step strips.
    with zipfile.ZipFile(packed[0]) as z:
        nuspec = next(n for n in z.namelist() if n.endswith(".nuspec") and "/" not in n)
        package_id = ET.fromstring(z.read(nuspec)).find("./{*}metadata/{*}id").text
    ignore = shutil.ignore_patterns("bin", "obj", "packages", "artifacts")

    # As generated: the library has no packages at all.
    repo = tmp / "legacy-empty"
    shutil.copytree(source, repo, ignore=ignore)
    (repo / "artifacts").mkdir()
    shutil.copy(packed[0], repo / "artifacts" / f"{package_id}.{VERSION}.nupkg")
    native(["nuget", "restore", "-NonInteractive"], repo)
    runner_temp = tmp / "rt-legacy-empty"
    result = run_step(repo, runner_temp, "msbuild", script)
    assert_sbom("msbuild, no dependencies", result, sbom_of(runner_temp), package_id, False, "msbuild")

    # With a dependency. The test project's packages.config, which lists NUnit,
    # is left in place: it is what must NOT reach the SBOM.
    repo = tmp / "legacy-dep"
    shutil.copytree(source, repo, ignore=ignore)
    (repo / "artifacts").mkdir()
    shutil.copy(packed[0], repo / "artifacts" / f"{package_id}.{VERSION}.nupkg")
    lib = library_project(repo, "msbuild")
    (lib.parent / "packages.config").write_text(
        '<?xml version="1.0" encoding="utf-8"?>\n<packages>\n'
        f'  <package id="{DEPENDENCY[0]}" version="{DEPENDENCY[1]}" targetFramework="net48" />\n'
        "</packages>\n", encoding="utf-8")
    native(["nuget", "restore", "-NonInteractive"], repo)
    runner_temp = tmp / "rt-legacy-dep"
    result = run_step(repo, runner_temp, "msbuild", script)
    assert_sbom("msbuild, one dependency", result, sbom_of(runner_temp), package_id, True, "msbuild")


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("toolchain", choices=["dotnet", "msbuild"])
    parser.add_argument("repo", type=Path, help="the repository to copy and scan")
    args = parser.parse_args()

    script = step_script()
    with tempfile.TemporaryDirectory() as tmp:
        if args.toolchain == "dotnet":
            dotnet_case(args.repo.resolve(), Path(tmp), script)
        else:
            msbuild_case(args.repo.resolve(), Path(tmp), script)

    print()
    if failures:
        print(f"{len(failures)} check(s) failed")
        return 1
    print("the SBOM step writes what it claims")
    return 0


if __name__ == "__main__":
    sys.exit(main())
