# Mixed-shape coverage fixture

A solution holding **all three .NET project shapes at once** — modern .NET
(SDK-style `net10.0`), SDK-style .NET Framework (`net48`), and non-SDK .NET
Framework (`packages.config`, `v4.8`) — each with its own test project.

## Why this exists

`dotnet-coverage` was chosen over coverlet (D18) because it is the only
collector that spans every shape. **That claim cannot be proven by the
`examples/` directory**, because each example contains exactly one shape, so
each one only ever exercises its own path. This fixture is the only place the
unified-collector claim is actually tested.

## Why it is hand-authored rather than generated

`examples/` is generated output and is drift-checked against the template —
that is what makes it evidence of what the paved road produces. This fixture
is not template output and must not be: the template deliberately generates
one shape per repository, so it *cannot* produce a mixed solution, and
stitching three generations together would collide on `Directory.Build.props`,
`global.json` and project names.

The two directories therefore verify different things, and the separation is
deliberate:

| | Verifies | Checked by |
|---|---|---|
| `examples/` | what the **template** generates | drift check + build/test jobs |
| `tests/fixtures/mixed/` | what the **reusable workflow** can process | the mixed coverage job |

Coverage lives in the reusable workflow, which is Tier 3 — so a fixture that
tests the workflow is testing the thing that actually owns the behavior.

## What it is designed to catch

`vstest.console.exe` takes a single `/Framework` for an entire run, and
auto-detects it from the assembly's `TargetFrameworkAttribute`. A single
invocation therefore cannot correctly run `net48` and `net10.0` assemblies
together — which is exactly what a mixed repository contains, and exactly what
a naive `*.Tests.dll` glob would attempt.

Each `Calc` class also has an **uncovered** `Subtract` method on purpose. A
fixture where everything is covered reports 100%, which is indistinguishable
from the empty report a failed profiler produces (D18).

## Building it

Windows only, and MSBuild only — the non-SDK project makes the whole solution
unbuildable by `dotnet build`:

```powershell
nuget restore Mixed.sln
msbuild -t:Rebuild -p:Configuration=Release
```
