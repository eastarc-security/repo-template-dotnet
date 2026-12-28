#!/usr/bin/env python3
"""Assert the "Check packages.lock.json" step in _dotnet-ci.yml.

Semgrep's managed Supply Chain scan cannot build anything: it reads committed
lockfiles or nothing, and when it reads nothing it marks the CI scan's findings
fixed. So under `require-lockfiles` the build fails unless every project with
NuGet dependencies has a committed, current packages.lock.json. Each case below
is one way that check could be quietly wrong:

  untracked      restore wrote a lockfile that was never committed: the managed
                 scan would still see nothing.
  modified       restore changed a committed lockfile: what is committed is stale.
  never written  a project with dependencies and no lockfile at all, which is
                 what RestorePackagesWithLockFile being off looks like.
  no packages    a project with no NuGet dependencies needs no lockfile, even
                 though restore may write an empty one.
  packages.config  judged by the same rule. `nuget restore` writes and updates
                 its lockfile like `dotnet restore` does for SDK projects, so
                 what restore did is the evidence here too. Its fix names
                 nuget.exe, not the .NET CLI, which cannot restore it. A partial
                 lockfile, as Visual Studio's package manager writes for a
                 project that had none, is one restore completes: stale.

Each case is a throwaway git repository in the state the check meets after
restore. The code under test is extracted from the workflow, so the tested code
is the shipped code.

    python3 tests/lockfile_check.py
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
from pathlib import Path

import yaml

REPO = Path(__file__).resolve().parent.parent
WORKFLOW = REPO / ".github" / "workflows" / "_dotnet-ci.yml"
STEP_NAME = "Check packages.lock.json"

failures: list[str] = []


def check(label: str, ok: bool, detail: str = "") -> None:
    print(f"  {'OK  ' if ok else 'FAIL'}  {label}{'' if ok else f' — {detail}'}")
    if not ok:
        failures.append(label)


def step_source() -> str:
    doc = yaml.safe_load(WORKFLOW.read_text(encoding="utf-8"))
    for step in doc["jobs"]["build"]["steps"]:
        if step.get("name") == STEP_NAME:
            if step.get("shell") != "python":
                sys.exit(f"'{STEP_NAME}' is not a python step — this test needs updating")
            return step["run"]
    sys.exit(f"no step named '{STEP_NAME}' in {WORKFLOW.name}")


SDK_CSPROJ = '<Project Sdk="Microsoft.NET.Sdk">' \
             '<PropertyGroup><TargetFramework>net10.0</TargetFramework></PropertyGroup>' \
             '<ItemGroup><PackageReference Include="Newtonsoft.Json" Version="12.0.2" /></ItemGroup>' \
             '</Project>'
SDK_CSPROJ_NO_PACKAGES = '<Project Sdk="Microsoft.NET.Sdk">' \
                         '<PropertyGroup><TargetFramework>net10.0</TargetFramework></PropertyGroup>' \
                         '</Project>'
LEGACY_CSPROJ = '<Project ToolsVersion="15.0" ' \
                'xmlns="http://schemas.microsoft.com/developer/msbuild/2003">' \
                '<PropertyGroup><TargetFrameworkVersion>v4.8</TargetFrameworkVersion></PropertyGroup>' \
                '</Project>'


def config(*packages: tuple[str, str]) -> str:
    lines = "".join(f'  <package id="{i}" version="{v}" targetFramework="net48" />\n'
                    for i, v in packages)
    return f'<?xml version="1.0" encoding="utf-8"?>\n<packages>\n{lines}</packages>\n'


def legacy_lock(*packages: tuple[str, str]) -> str:
    # The shape `nuget restore` writes for a packages.config project, as captured
    # on a Windows runner: exact ranges, and a content hash for every package.
    deps = {i: {"type": "Direct", "requested": f"[{v}, {v}]", "resolved": v,
                "contentHash": f"hash-of-{i}-{v}=="} for i, v in packages}
    return json.dumps({"version": 1, "dependencies": {".NETFramework,Version=v4.8": deps}},
                      indent=2) + "\n"


def assets(with_packages: bool) -> str:
    libraries = {"Lib/1.0.0": {"type": "project", "path": "../Lib/Lib.csproj"}}
    if with_packages:
        libraries["Newtonsoft.Json/12.0.2"] = {"type": "package", "path": "newtonsoft.json/12.0.2"}
    return json.dumps({"version": 3, "libraries": libraries})


SDK_LOCK = json.dumps({"version": 1, "dependencies": {"net10.0": {"Newtonsoft.Json": {
    "type": "Direct", "requested": "[12.0.2, )", "resolved": "12.0.2"}}}}, indent=2) + "\n"


class Repo:
    """A git repository in the state the check meets after restore."""

    def __init__(self, base: Path, name: str, committed: dict[str, str]):
        self.root = base / name
        self.root.mkdir()
        for path, text in committed.items():
            self.write(path, text)
        self.git("init", "-q")
        self.git("add", "-A")
        self.git("-c", "user.name=t", "-c", "user.email=t@invalid", "commit", "-qm", "base")

    def git(self, *args: str) -> None:
        subprocess.run(["git", *args], cwd=self.root, check=True, capture_output=True)

    def write(self, path: str, text: str, newline: str = "\n") -> None:
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        with open(target, "w", encoding="utf-8", newline=newline) as f:
            f.write(text)

    def run(self, script: Path) -> subprocess.CompletedProcess:
        return subprocess.run([sys.executable, str(script)], cwd=self.root,
                              capture_output=True, text=True)


def expect(label: str, result: subprocess.CompletedProcess, *, ok: bool,
           names: tuple[str, ...] = (), absent: tuple[str, ...] = ()) -> None:
    out = result.stdout + result.stderr
    if ok:
        check(label, result.returncode == 0, out.strip()[-300:])
        return
    check(label, result.returncode != 0, "exited 0 — the stale or missing lockfile passed")
    for fragment in names:
        check(f"  …and says {fragment!r}", fragment in out, out.strip()[-300:])
    for fragment in absent:
        check(f"  …and does not blame {fragment!r}", fragment not in out, out.strip()[-300:])


def main() -> int:
    source = step_source()
    with tempfile.TemporaryDirectory() as tmp:
        base = Path(tmp)
        script = base / "check.py"
        script.write_text(source, encoding="utf-8")

        # --- SDK-style ------------------------------------------------------
        r = Repo(base, "sdk-current", {"src/App/App.csproj": SDK_CSPROJ,
                                       "src/App/packages.lock.json": SDK_LOCK})
        r.write("src/App/obj/project.assets.json", assets(True))
        expect("a committed lockfile restore left alone passes", r.run(script), ok=True)

        r = Repo(base, "sdk-untracked", {"src/App/App.csproj": SDK_CSPROJ})
        r.write("src/App/obj/project.assets.json", assets(True))
        r.write("src/App/packages.lock.json", SDK_LOCK)
        expect("a lockfile restore created but nobody committed fails", r.run(script), ok=False,
               names=("src/App/packages.lock.json", "not committed"))

        r = Repo(base, "sdk-stale", {"src/App/App.csproj": SDK_CSPROJ,
                                     "src/App/packages.lock.json": SDK_LOCK})
        r.write("src/App/obj/project.assets.json", assets(True))
        r.write("src/App/packages.lock.json", SDK_LOCK.replace("12.0.2", "13.0.3"))
        expect("a committed lockfile restore changed fails as stale", r.run(script), ok=False,
               names=("src/App/packages.lock.json", "out of date"))

        r = Repo(base, "sdk-never-written", {"src/App/App.csproj": SDK_CSPROJ})
        r.write("src/App/obj/project.assets.json", assets(True))
        expect("dependencies with no lockfile at all fail, naming the property", r.run(script),
               ok=False, names=("src/App/App.csproj", "RestorePackagesWithLockFile"))

        r = Repo(base, "sdk-no-packages", {"src/Lib/Lib.csproj": SDK_CSPROJ_NO_PACKAGES})
        r.write("src/Lib/obj/project.assets.json", assets(False))
        r.write("src/Lib/packages.lock.json",
                json.dumps({"version": 1, "dependencies": {"net10.0": {}}}))
        expect("a project with no NuGet dependencies needs no committed lockfile",
               r.run(script), ok=True)

        r = Repo(base, "sdk-no-assets", {"src/App/App.csproj": SDK_CSPROJ})
        expect("an SDK project restore left no assets for fails rather than passing unseen",
               r.run(script), ok=False, names=("src/App/App.csproj", "project.assets.json"))

        # --- packages.config: judged by what nuget restore did ------------------
        pkgs = (("Newtonsoft.Json", "12.0.2"), ("log4net", "2.0.8"))
        r = Repo(base, "legacy-current", {"src/Old/Old.csproj": LEGACY_CSPROJ,
                                          "src/Old/packages.config": config(*pkgs),
                                          "src/Old/packages.lock.json": legacy_lock(*pkgs)})
        expect("a committed lockfile nuget restore left alone passes", r.run(script), ok=True)

        r = Repo(base, "legacy-untracked", {"src/Old/Old.csproj": LEGACY_CSPROJ,
                                            "src/Old/packages.config": config(*pkgs)})
        r.write("src/Old/packages.lock.json", legacy_lock(*pkgs))
        expect("a lockfile nuget restore created but nobody committed fails, naming nuget",
               r.run(script), ok=False,
               names=("src/Old/packages.lock.json", "not committed", "nuget restore",
                      "dist.nuget.org"),
               absent=("dotnet restore",))

        r = Repo(base, "legacy-stale", {"src/Old/Old.csproj": LEGACY_CSPROJ,
                                        "src/Old/packages.config": config(*pkgs),
                                        "src/Old/packages.lock.json": legacy_lock(*pkgs)})
        r.write("src/Old/packages.lock.json",
                legacy_lock(("Newtonsoft.Json", "12.0.2"), ("log4net", "2.0.10")))
        expect("a lockfile nuget restore rewrote fails as stale", r.run(script), ok=False,
               names=("src/Old/packages.lock.json", "out of date", "nuget restore"))

        # Visual Studio's package manager, on a project with no lockfile, writes one
        # holding only the package it changed. CI's restore completes it.
        r = Repo(base, "legacy-partial", {"src/Old/Old.csproj": LEGACY_CSPROJ,
                                          "src/Old/packages.config": config(*pkgs),
                                          "src/Old/packages.lock.json":
                                              legacy_lock(("log4net", "2.0.8"))})
        r.write("src/Old/packages.lock.json", legacy_lock(*pkgs))
        expect("a partial lockfile restore completed fails as stale", r.run(script), ok=False,
               names=("src/Old/packages.lock.json", "out of date"))

        r = Repo(base, "legacy-never-written", {"src/Old/Old.csproj": LEGACY_CSPROJ,
                                                "src/Old/packages.config": config(*pkgs)})
        expect("packages.config with no lockfile at all fails, naming the property and nuget",
               r.run(script), ok=False,
               names=("src/Old/Old.csproj", "RestorePackagesWithLockFile", "nuget restore"))

        r = Repo(base, "legacy-empty-config", {"src/Old/Old.csproj": LEGACY_CSPROJ,
                                               "src/Old/packages.config": config()})
        expect("a packages.config listing nothing needs no lockfile", r.run(script), ok=True)

        r = Repo(base, "legacy-no-packages", {"src/Old/Old.csproj": LEGACY_CSPROJ})
        expect("a non-SDK project with no packages at all needs no lockfile", r.run(script),
               ok=True)

        r = Repo(base, "legacy-malformed", {"src/Old/Old.csproj": LEGACY_CSPROJ,
                                            "src/Old/packages.config": "<packages><package id="})
        result = r.run(script)
        check("a malformed packages.config fails rather than passing the project unseen",
              result.returncode != 0, "exited 0")

        # --- each shape's fix names the tool that can restore it -------------------
        r = Repo(base, "sdk-tool", {"src/App/App.csproj": SDK_CSPROJ})
        r.write("src/App/obj/project.assets.json", assets(True))
        r.write("src/App/packages.lock.json", SDK_LOCK)
        expect("an SDK project's fix names dotnet restore, not nuget.exe", r.run(script),
               ok=False, names=("dotnet restore",), absent=("nuget restore",))

        # --- mixed, and the catch-all ----------------------------------------
        r = Repo(base, "mixed", {
            "src/Old/Old.csproj": LEGACY_CSPROJ,
            "src/Old/packages.config": config(*pkgs),
            "src/Old/packages.lock.json": legacy_lock(*pkgs),
            "src/App/App.csproj": SDK_CSPROJ,
            "src/App/packages.lock.json": SDK_LOCK})
        r.write("src/App/obj/project.assets.json", assets(True))
        r.write("src/App/packages.lock.json", SDK_LOCK.replace("12.0.2", "13.0.3"))
        expect("a mixed repository fails on the stale SDK lockfile only", r.run(script),
               ok=False, names=("src/App/packages.lock.json",), absent=("src/Old/",))

        r = Repo(base, "stray", {"src/App/App.csproj": SDK_CSPROJ,
                                 "src/App/packages.lock.json": SDK_LOCK})
        r.write("src/App/obj/project.assets.json", assets(True))
        r.write("tools/packages.lock.json", SDK_LOCK)
        expect("a lockfile restore wrote outside any project still fails", r.run(script),
               ok=False, names=("tools/packages.lock.json",))

    print()
    if failures:
        print(f"{len(failures)} check(s) failed:")
        for f in failures:
            print(f"  - {f}")
        return 1
    print("the lockfile check behaves as specified")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
