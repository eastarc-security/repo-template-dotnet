#!/usr/bin/env python3
"""Assert the packages.config -> packages.lock.json step in _semgrep-sca.yml.

Semgrep's C# Supply Chain support reads packages.lock.json and nothing else. A
non-SDK project declares its packages in packages.config, which never produces
one, so without this step a legacy repository resolves zero dependencies and
the scan exits 0 — reporting it clean. Every case below is a way that step
could be quietly wrong:

  framework key     Semgrep keys dependencies by target framework. Read from the
                    project, not from packages.config, whose targetFramework
                    records what each package was installed against.
  existing lockfile a real lockfile always beats a synthesized one. Overwriting
                    it would throw away transitivity and hashes it records.
  packages/ folder  `nuget restore` unpacks packages there, some carrying their
                    own packages.config. Scanning those would report the
                    dependencies of dependencies as this repository's own.
  SDK projects      the step runs for every repository. For one with no
                    packages.config it must change nothing at all.
  no packages       a non-SDK project with no packages.config and no
                    PackageReference gets an EMPTY lockfile, or Semgrep reports
                    its .csproj unresolved and the scan fails with nothing to
                    scan. One WITH PackageReference must get none: an empty file
                    would hide its real dependencies.
  malformed input   must fail the job. Skipping the file would scan the
                    repository without those dependencies, silently.

The code under test is extracted from the workflow itself rather than kept in a
separate script, so the tested code is the shipped code.

The step's helpers are shared with _dotnet-ci.yml's lockfile check. A reusable
workflow cannot reach a shared file, so the two carry the same block between
`==== shared` markers, and this fails if they differ: a drifted copy would have
the two workflows disagree about what a project is.

    python3 tests/sca_lockfile.py
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parent.parent
WORKFLOW = REPO / ".github" / "workflows" / "_semgrep-sca.yml"
STEP_NAME = "Synthesize packages.lock.json from packages.config"
CI_WORKFLOW = REPO / ".github" / "workflows" / "_dotnet-ci.yml"
CI_STEP_NAME = "Check packages.lock.json"
BLOCK_START, BLOCK_END = "# ==== shared:", "# ==== end shared"

failures: list[str] = []


def check(label: str, ok: bool, detail: str = "") -> None:
    print(f"  {'OK  ' if ok else 'FAIL'}  {label}{'' if ok else f' — {detail}'}")
    if not ok:
        failures.append(label)


def converter_source() -> str:
    doc = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    for step in doc["jobs"]["supply-chain"]["steps"]:
        if step.get("name") == STEP_NAME:
            if step.get("shell") != "python":
                sys.exit(f"'{STEP_NAME}' is not a python step — this test needs updating")
            return step["run"]
    sys.exit(f"no step named '{STEP_NAME}' in {WORKFLOW.name}")


CSPROJ = """<Project ToolsVersion="15.0" xmlns="http://schemas.microsoft.com/developer/msbuild/2003">
  <PropertyGroup><TargetFrameworkVersion>{tfv}</TargetFrameworkVersion></PropertyGroup>
</Project>"""
CONFIG = """<?xml version="1.0" encoding="utf-8"?>
<packages>
{entries}
</packages>"""


def entry(pid: str, ver: str, moniker: str = "net48") -> str:
    return f'  <package id="{pid}" version="{ver}" targetFramework="{moniker}" />'


def run(repo: Path, script: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(script)], cwd=repo, capture_output=True, text=True
    )


def lock_of(project: Path) -> dict:
    return json.loads((project / "packages.lock.json").read_text(encoding="utf-8"))


def step_run(workflow: Path, job: str, name: str) -> str:
    doc = yaml.safe_load(workflow.read_text(encoding="utf-8"))
    for step in doc["jobs"][job]["steps"]:
        if step.get("name") == name:
            return step["run"]
    sys.exit(f"no step named '{name}' in {workflow.name}")


def shared_block(text: str, where: str) -> str:
    if text.count(BLOCK_START) != 1 or text.count(BLOCK_END) != 1:
        check(f"{where} carries exactly one shared block", False,
              f"found {text.count(BLOCK_START)} start and {text.count(BLOCK_END)} end markers")
        return ""
    return text[text.index(BLOCK_START):text.index(BLOCK_END)]


def check_copies_identical() -> None:
    sca = shared_block(converter_source(), "_semgrep-sca.yml")
    ci = shared_block(step_run(CI_WORKFLOW, "build", CI_STEP_NAME), "_dotnet-ci.yml")
    check("the shared helper block in _dotnet-ci.yml matches _semgrep-sca.yml's",
          bool(sca) and sca == ci,
          "the copies have drifted: the two workflows would disagree about what a "
          "project is, and so about which projects need a lockfile")


def main() -> int:
    check_copies_identical()
    source = converter_source()
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        script = tmp / "converter.py"
        script.write_text(source, encoding="utf-8")

        def repo(name: str) -> Path:
            r = tmp / name
            r.mkdir()
            return r

        # --- a v4.8 project: the shape the legacy flavor generates ------------
        r = repo("v48")
        p = r / "src" / "App"
        p.mkdir(parents=True)
        (p / "App.csproj").write_text(CSPROJ.format(tfv="v4.8"))
        (p / "packages.config").write_text(
            CONFIG.format(entries="\n".join([entry("Newtonsoft.Json", "12.0.2"),
                                             entry("Acme.Internal", "0.1.0", "net45")]))
        )
        result = run(r, script)
        check("converter exits 0", result.returncode == 0, result.stderr[-200:])
        lock = lock_of(p)
        key = ".NETFramework,Version=v4.8"
        check("lockfile version is 1", lock.get("version") == 1, str(lock.get("version")))
        check("framework key comes from the project", list(lock["dependencies"]) == [key],
              str(list(lock["dependencies"])))
        deps = lock["dependencies"].get(key, {})
        check("every package is present", set(deps) == {"Newtonsoft.Json", "Acme.Internal"},
              str(sorted(deps)))
        nj = deps.get("Newtonsoft.Json", {})
        check("resolved is the exact version", nj.get("resolved") == "12.0.2", str(nj))
        check("requested pins the exact version", nj.get("requested") == "[12.0.2]", str(nj))
        check("entries are marked Direct", {d.get("type") for d in deps.values()} == {"Direct"},
              str({d.get("type") for d in deps.values()}))
        check("a package installed against net45 still lands under the project's v4.8",
              "Acme.Internal" in deps, str(sorted(deps)))

        # --- a v4.7.2 project, so the key is not simply hard-coded -----------
        r = repo("v472")
        (r / "Lib.csproj").write_text(CSPROJ.format(tfv="v4.7.2"))
        (r / "packages.config").write_text(CONFIG.format(entries=entry("A", "1.0.0", "net472")))
        run(r, script)
        check("a v4.7.2 project gets a v4.7.2 key",
              list(lock_of(r)["dependencies"]) == [".NETFramework,Version=v4.7.2"],
              str(list(lock_of(r)["dependencies"])))

        # --- no .csproj beside it: fall back to the package's moniker ---------
        r = repo("nocsproj")
        (r / "packages.config").write_text(CONFIG.format(entries=entry("A", "1.0.0", "net461")))
        run(r, script)
        check("with no project, the moniker decides the key",
              list(lock_of(r)["dependencies"]) == [".NETFramework,Version=v4.6.1"],
              str(list(lock_of(r)["dependencies"])))

        # --- an existing lockfile is never overwritten -----------------------
        r = repo("existing")
        (r / "App.csproj").write_text(CSPROJ.format(tfv="v4.8"))
        (r / "packages.config").write_text(CONFIG.format(entries=entry("A", "1.0.0")))
        real = '{"version": 1, "dependencies": {"real": {}}}\n'
        (r / "packages.lock.json").write_text(real)
        run(r, script)
        check("an existing packages.lock.json is left byte-for-byte",
              (r / "packages.lock.json").read_text() == real, "it was rewritten")

        # --- restored packages under packages/ are not this repo's dependencies
        r = repo("restored")
        (r / "App.csproj").write_text(CSPROJ.format(tfv="v4.8"))
        (r / "packages.config").write_text(CONFIG.format(entries=entry("A", "1.0.0")))
        nested = r / "packages" / "Some.Package.1.0.0"
        nested.mkdir(parents=True)
        (nested / "packages.config").write_text(CONFIG.format(entries=entry("Nested", "9.9.9")))
        run(r, script)
        check("packages/ is ignored", not (nested / "packages.lock.json").exists(),
              "a lockfile was written inside packages/")

        # --- an SDK repository is untouched ---------------------------------
        r = repo("sdk")
        (r / "Sdk.csproj").write_text('<Project Sdk="Microsoft.NET.Sdk"></Project>')
        result = run(r, script)
        written = [str(x) for x in r.rglob("packages.lock.json")]
        check("an SDK repository gets no lockfile", not written, str(written))
        check("and the step still exits 0", result.returncode == 0, result.stderr[-200:])

        # --- a non-SDK project with no packages at all: an EMPTY lockfile ------
        # Comments name PackageReference and Sdk= on purpose: the answer comes
        # from the project's elements, not from text a comment can contain.
        r = repo("nopackages")
        p = r / "src" / "Lib"
        p.mkdir(parents=True)
        (p / "Lib.csproj").write_text(
            '<Project ToolsVersion="15.0" xmlns="http://schemas.microsoft.com/developer/msbuild/2003">\n'
            "  <!-- not <Project Sdk=...>, and no <PackageReference> items here -->\n"
            "  <PropertyGroup><TargetFrameworkVersion>v4.7.2</TargetFrameworkVersion></PropertyGroup>\n"
            '  <ItemGroup><Reference Include="System" /></ItemGroup>\n'
            "</Project>"
        )
        result = run(r, script)
        check("a project with no packages still exits 0", result.returncode == 0,
              result.stderr[-200:])
        lockfile = p / "packages.lock.json"
        if not lockfile.exists():
            check("a non-SDK project with no packages gets an empty lockfile", False,
                  "none written — Semgrep reports its .csproj unresolved")
        else:
            check("a non-SDK project with no packages gets an empty lockfile",
                  lock_of(p) == {"version": 1,
                                 "dependencies": {".NETFramework,Version=v4.7.2": {}}},
                  json.dumps(lock_of(p)))

        # --- SDK-style in any of its three spellings: never given a lockfile --
        # Each declares TargetFrameworkVersion too, so the SDK check is the only
        # thing standing between it and an empty lockfile. SDK projects resolve
        # through `dotnet restore`; an empty file would mask what that finds.
        tfv = "<PropertyGroup><TargetFrameworkVersion>v4.8</TargetFrameworkVersion></PropertyGroup>"
        for n, (label, body) in enumerate([
            ("Sdk attribute", f'<Project Sdk="Microsoft.NET.Sdk">{tfv}</Project>'),
            ("<Sdk> element", f'<Project><Sdk Name="Microsoft.NET.Sdk" />{tfv}</Project>'),
            ("Import Sdk=", f'<Project><Import Project="Sdk.props" Sdk="Microsoft.NET.Sdk" />'
                            f'{tfv}<Import Project="Sdk.targets" Sdk="Microsoft.NET.Sdk" /></Project>'),
        ]):
            r = repo(f"sdk-style-{n}")
            (r / "App.csproj").write_text(body)
            run(r, script)
            check(f"an SDK-style project ({label}) gets no lockfile",
                  not (r / "packages.lock.json").exists(),
                  "an empty lockfile was written for an SDK project")

        # --- a non-SDK project using PackageReference: left to Semgrep --------
        r = repo("pkgref")
        (r / "App.csproj").write_text(
            '<Project ToolsVersion="15.0" xmlns="http://schemas.microsoft.com/developer/msbuild/2003">\n'
            "  <PropertyGroup><TargetFrameworkVersion>v4.8</TargetFrameworkVersion></PropertyGroup>\n"
            '  <ItemGroup><PackageReference Include="Newtonsoft.Json" Version="12.0.2" /></ItemGroup>\n'
            "</Project>"
        )
        run(r, script)
        check("a PackageReference project gets no lockfile",
              not (r / "packages.lock.json").exists(),
              "an empty lockfile was written — it would hide Newtonsoft.Json")

        # --- packages.config beside a project: the real list, never emptied ---
        check("a project beside packages.config keeps its real lockfile",
              set(lock_of(Path(tmp) / "v48" / "src" / "App")["dependencies"]
                  [".NETFramework,Version=v4.8"]) == {"Newtonsoft.Json", "Acme.Internal"},
              "the packages.config lockfile was replaced")

        # --- malformed input fails the job ----------------------------------
        r = repo("malformed")
        (r / "packages.config").write_text("<packages><package id=")
        result = run(r, script)
        check("a malformed packages.config fails the step", result.returncode != 0,
              "exited 0 — the repository would be scanned without those dependencies")

    print()
    if failures:
        print(f"{len(failures)} check(s) failed:")
        for f in failures:
            print(f"  - {f}")
        return 1
    print("the lockfile converter behaves as specified")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
