# repo-template-dotnet

*A paved-road repository scaffolder for .NET on GitHub Actions.*

---

A **paved-road repository scaffolder**. It generates new repositories that arrive already wired for
CI, security scanning, dependency updates and code ownership — so the secure path is the default
one rather than something each team assembles for itself.

Built on [Copier](https://copier.readthedocs.io/), which matters for one specific reason: generated
repositories stay connected to the template. A change here reaches repositories generated months ago
through `copier update`, instead of stranding them on whatever the template looked like the day they
were created.

Current scope is **.NET** (modern and .NET Framework). The language boundary is drawn so that adding
another is additive rather than a refactor.

---

## Where this lives, and who uses it

This repository and [`eastarc-security/workflows`](https://github.com/eastarc-security/workflows) are
**public** in the `eastarc-security` organization, so repositories in the organization *and* personal
FlyS3c repositories can call the same reusable workflows. They hold no secrets: a calling repository's
secrets stay in that repository and are passed only to the job that names them. Only organization
members with write access can change them, `main` and release tags are protected by rulesets, and
callers pin a commit SHA, so even a bad change never reaches a repository until its profile is bumped.

| Profile | For | `SEMGREP_APP_TOKEN` |
|---|---|---|
| `profiles/eastarc.yml` | repositories in `eastarc-security` | organization secret, set once |
| `profiles/flys3c.yml` | personal FlyS3c repositories | per repository: `gh secret set SEMGREP_APP_TOKEN --repo FlyS3c/<repo>` |

Both run Semgrep Code (SAST) on every pull request and Semgrep Supply Chain on pushes to `main`,
alongside Dependabot: Supply Chain says whether a vulnerable dependency is reachable from the code,
Dependabot opens the update pull requests. Answer the "owner" question with `@FlyS3c` (or an
`@eastarc-security/<team>` once teams exist).

Code scanning uploads (`semgrep_mode: managed`, Semgrep-to-GHAS) work on public repositories, or on
private organization repositories with GitHub Code Security.

---

## What a generated repository gets

| | |
|---|---|
| **Build** | Buildable solution, library and xUnit test project; central `Directory.Build.props` with nullable reference types, warnings-as-errors and the CA security analyzers |
| **CI** | Short caller jobs, each invoking a versioned, SHA-pinned reusable workflow — build and test (`_dotnet-ci.yml`), zizmor (`_workflow-analysis.yml`), gitleaks secret scan (`_secrets.yml`) and Semgrep (`_semgrep.yml`) |
| **Semgrep findings in GHAS** | Under `semgrep_mode: managed` only: a scheduled caller invoking `_semgrep-to-ghas.yml`, which publishes Semgrep's managed-scan findings to code scanning. Not a CI job and never blocking |
| **Supply chain** | Dependabot for NuGet, Actions and pre-commit hooks, with a cooldown before adopting brand-new releases — optional, for organizations that update dependencies elsewhere |
| **Enforcement** | `CODEOWNERS`, a pull request template, and pre-commit hooks (secret scanning, formatting, merge-conflict detection) |
| **Traceability** | `.copier-answers.yml`, which is what makes future updates possible |

Everything is generated ready to use. The only steps left are repository settings that have no file
representation — those are listed in the generated `README.md` rather than left implicit.

---

## Quick start

**macOS / Linux**

```bash
brew install copier    # or: uv tool install copier
```

**Windows** — in **PowerShell 7**, not the Windows PowerShell 5.1 that Windows opens by default. See
"Windows traps" below for how to tell them apart:

```powershell
winget install --id Microsoft.PowerShell -e
winget install --id astral-sh.uv -e
```

Then, in a **new** PowerShell 7 window, so `uv` is on PATH:

```powershell
uv tool install copier
uv tool update-shell
```

`uv tool update-shell` puts `copier` on PATH, but only for terminals opened after it, so open one more
new window before going on.

Generate a repository from a clone of this one. The profile is read from disk, so `--data-file` takes a
path, not a URL:

```bash
copier copy --data-file profiles/flys3c.yml https://github.com/eastarc-security/repo-template-dotnet.git ./my-service
```

The `.git` suffix is required. Copier treats a URL as remote only if it ends in `.git` or starts
with `git+`; without it the URL is read as a filesystem path and the run dies with
`ValueError: Local template must be a directory`, which names neither the URL nor the cause.

You will be asked a handful of questions — project name, description, owning team, .NET flavor,
and build toolchain. Everything else comes from the profile.

Then commit immediately. A generated repository must be a clean git repository before it can ever be
updated:

```bash
cd my-service
git init
git add -A
git commit -m "generated"
```

### Receiving template changes later

```bash
copier update --defaults --data-file /path/to/profiles/flys3c.yml
```

> **The flags differ between the two commands, and it is not obvious.** `copier update` re-prompts
> every question using recorded answers as defaults, so it needs `--defaults` as well. Without it
> the command stops asking for a terminal and leaves an empty diff — which looks exactly like
> "already up to date".

Your local edits are preserved. Where a local change collides with a template change you get
ordinary conflict markers to resolve.

---

## The tier model

Getting a setting into the right tier matters more than getting it worded well. It decides who
answers it, and what it costs to change later.

### Tier 1 — wizard prompts

Genuine per-repository variation that the person generating actually knows: project name,
description, owning team, .NET flavor, build toolchain, whether the repository already has code.
Deliberately short. **Every prompt is an opportunity to
answer wrong**, and a developer starting a service should not be asked about organization policy.

`scaffold_skeleton` belongs here rather than in a profile precisely because it is per-repository. An
organization default overridden per repo is reverted by the next profile-carrying `copier update`,
which for this answer would drop a starter skeleton on top of a real codebase during a routine
version bump, with nothing failing at the time.

### Tier 2 — organization defaults

Constant across every repository in an organization: where the reusable workflows live and which
commit they are pinned to, which secret scanner runs, the standard target framework.

These are recorded answers supplied by a **profile** — a YAML file per organization. Copier does not
prompt for a question whose value is already supplied, so they stay invisible while Tier 1 prompts
normally.

Prompting for these would guarantee drift, because eventually someone answers differently.

### Tier 3 — not here at all

Scan thresholds, tool versions, ruleset choices, SARIF handling. These live **inside the reusable
workflows**, not in generated repositories.

The distinction is about the cost of change. A Tier 3 setting is altered once and reaches every
repository at the next version bump. The same setting baked into generated output would require
regenerating or updating the entire fleet to change one value.

> If you find yourself adding a scan threshold or a tool version to `copier.yml`, that is a signal
> the reusable workflow's interface is wrong — fix that instead.

---

## Adopting an existing repository

Answer **no** to `scaffold_skeleton` (or pass `--data scaffold_skeleton=false`) and generate over a
checkout that already has code:

```bash
copier copy --overwrite --data scaffold_skeleton=false --data-file profiles/flys3c.yml https://github.com/eastarc-security/repo-template-dotnet.git /path/to/existing-repo
```

No `src/`, `tests/` or `.sln` is emitted, and no empty directories are left behind. The pipeline
never refers to those paths — it builds from the repository root — so the existing layout is
irrelevant to it. A repository whose solution is *not* at the root names it with `solution_path`,
and every build command is passed that path instead of discovering one.

Files the repository already owns are kept: `README.md`, `.gitignore`, `Directory.Build.props` and
`global.json`. If it has none of them it gets the template's. `Directory.Build.props`, when it is the
template's, is the **lenient** variant: no `<TargetFramework>`, warnings not treated as errors, and
the CA analyzer properties absent rather than set permissively — a pre-existing warning backlog must
not become a build failure on the day the paved road arrives.

`.github/CODEOWNERS` is **replaced**, deliberately. It self-owns the workflow callers,
`.copier-answers.yml` and `Directory.Build.props`; a repository keeping its own would silently lose
those controls. The generated `ADOPTION.md` tells the adopter to merge their own rules back in, and
lists the conventions the pipeline assumes — exactly one solution or project file in the repository
root unless `solution_path` names one elsewhere, the code's own folder layout being free, plus test
discovery, which differs by toolchain. MSBuild globs `*.Tests.dll` and refuses a zero test count;
the .NET CLI runs `dotnet test` with no naming rule but **passes when it discovers nothing**, so the
first run's coverage summary is worth reading.

`--overwrite` is required, and it is what makes the preserved-file list load-bearing rather than
decorative.

---

## Profiles

A profile holds one organization's Tier 2 answers.

```yaml
# profiles/flys3c.yml
workflow_repo: eastarc-security/repo-template-dotnet
workflow_ref: 1c59a31bc3b34376509474773f6589e0419039c1   # a commit SHA, not a tag
workflow_version: workflows/v0.5.0                        # human-readable label
secret_scanner: gitleaks
dotnet_target: net10.0
```

`profiles/example.yml` is the annotated reference and lists every available answer.

Changing a value in a profile and running `copier update` repoints every repository generated from
it. That is what makes relocating the reusable workflows — for example into a client's own
organization — a configuration change rather than a migration.

Profiles are tracked here. This repository is internal to the enterprise and a profile holds names
and refs rather than secrets, so `profiles/flys3c.yml` is committed alongside the template. An
untracked profile becomes one copy per machine, and two copies pinning different SHAs is a failure
that surfaces only as a broken workflow run.

**A second profile is how one repository answers Tier 2 differently — not a per-repo override.**
Copier gives `--data-file` precedence over recorded answers, and a profile is passed on every update,
so overriding a Tier 2 answer in a single repository is reverted by the next routine version bump,
taking whatever that answer gated with it. Nothing fails at the time. Give the exception its own
profile, or make the value the organization default and update the fleet deliberately.

---

## Why workflows are pinned to a commit SHA

Generated callers reference the reusable workflow by **immutable commit SHA**, with the version as a
trailing comment:

```yaml
uses: eastarc-security/repo-template-dotnet/.github/workflows/_dotnet-ci.yml@1c59a31… # workflows/v0.5.0
```

A tag is mutable. Anyone who can move it changes what every consuming repository executes on its next
run — no commit, no pull request, no diff anywhere. That is precisely how CVE-2025-30066 compromised
more than 23,000 repositories in March 2025, by repointing existing tags at a malicious commit.

Generation refuses a non-SHA ref unless the risk is explicitly recorded via
`allow_mutable_workflow_ref`. Upgrading the pipeline becomes a deliberate, reviewable change:
bump the profile, run `copier update`, review the resulting pull request.

### The reusable workflows carry a second pin of their own

Some of them call shared composite actions from
[`eastarc-security/workflows`](https://github.com/eastarc-security/workflows), pinned the same way:

```yaml
uses: eastarc-security/workflows/semgrep-scan@6e1802a… # v1.0.1
```

**A profile bump does not move these.** `workflow_ref` selects which version of *this* repository a
generated caller runs; these pins live inside those workflows and are bumped here, then reach
generated repositories on their next `copier update`. Dependabot raises the pull requests.

The actions are shared because nothing in them is .NET-specific — `semgrep-scan` runs Semgrep and
interprets its exit code, `semgrep-to-ghas` publishes findings Semgrep has already produced. Keeping
that logic here would mean every language template maintaining its own copy, and two copies of an
exit-code table drift: one already did, with this repository's supply-chain scan exiting 0 on a tool
failure in one branch and 1 in another branch of the same file.

Anything that needs the .NET SDK stays here. `_semgrep-sca.yml` sets up .NET and the package feed
itself, then hands the scan to the shared action, and the Community Edition ruleset (`p/csharp`) is
named by the caller rather than by the action.

**Resolve these by commit, not by tag object.** `eastarc-security/workflows` tags annotated releases, so
`git/ref/tags/<tag>` returns the *tag* object rather than the commit it points at:

```bash
gh api repos/eastarc-security/workflows/commits/<tag> --jq '.sha'
```

---

## Releasing: two tag streams on one commit

The template and the reusable workflows are versioned separately — plain `vX.Y.Z` for the template,
`workflows/vX.Y.Z` for the workflows — but a release that changes both puts **both tags on one
commit**. That turns out to decide what every repository generated from that commit calls itself.

Copier records `_commit` in each generated `.copier-answers.yml`, and renders it into the generated
README as the template version. It reads that string from `git describe --tags --always`, which keeps
exactly one tag per commit:

| tags on the commit | which one `git describe` keeps |
|---|---|
| both annotated | the one with the **later tagger date** |
| one annotated, one lightweight | the **annotated** one, whatever order they were created in |
| both lightweight | refname order, so `vX.Y.Z` beats `workflows/vX.Y.Z` |

So tag with the script, which creates them in the order that keeps the template tag as the label,
forces both to be annotated, and then runs the same `git describe` copier will:

```bash
./scripts/tag-release.sh v0.13.0 workflows/v0.12.0   # --dry-run to preview
```

There is no PowerShell port. On Windows run it through Git Bash, by full path — a bare `bash` in
PowerShell is WSL (see "Windows traps"):

```powershell
& "C:\Program Files\Git\bin\bash.exe" ./scripts/tag-release.sh v0.13.0 workflows/v0.12.0
```

Either stream can be released alone — `tag-release.sh workflows/v0.12.0` is a valid release when no
template file changed, and cutting a template tag anyway would advance every repository's `_commit`
to claim a change that did not happen.

It creates the tags locally and prints the commands that push them **and create a GitHub Release for
each**; it never pushes. They are one per line, with no `&&` chaining, so they paste unchanged into
bash or PowerShell: run them in order and stop if one fails. If verification fails it deletes the tags
it created, because a commit left carrying tags that label the wrong stream is worse than one carrying
none.

### Why the release, and not just the tag

A pushed tag is repointable. A tag carrying a Release is marked immutable and is not — the same
threat the SHA pins address, closed one layer earlier. Generated repositories are unaffected either
way, because they pin SHAs; what a repointed tag would reach is `bump-profile`, which resolves a
tag to a SHA and would write the wrong commit into a profile and from there into the fleet.

Releasing used to be a separate step someone had to remember, and it was not remembered: this
repository reached 26 tags and zero releases. It is now part of the same command, so it cannot be the
half that gets skipped.

Both halves of the rule are load-bearing. Ordering alone does not survive a lightweight template tag,
which loses to an annotated workflows tag no matter when it was created — which is why this is a
script rather than a line in a runbook.

### Then repoint the profiles — but only if the workflows moved

`workflow_ref` names the commit a generated repository executes, so it follows the **workflows**
stream. A release that changes no `.github/workflows/_*.yml` needs no profile change at all.

```bash
./scripts/bump-profile.sh profiles/flys3c.yml workflows/v0.12.0   # --dry-run to preview
```

On Windows, in PowerShell 7:

```powershell
.\scripts\bump-profile.ps1 profiles\flys3c.yml workflows/v0.12.0   # --dry-run to preview
```

It resolves the tag from the server, rewrites `workflow_ref` and `workflow_version`, and leaves every
comment alone.

**Resolve with the `commits` endpoint, not `git/ref/tags`.** For an annotated tag the latter returns
the *tag object* — a 40-hex value the `workflow_ref` validator accepts and no runner can resolve,
surfacing later as `workflow was not found`. `bump-profile` uses the right one; the manual equivalent
is below. `--hostname` matters: without it, outside a clone of this repository, `gh` addresses
github.com and fails on a 404 that names neither the host nor the cause.

```bash
gh api repos/<org>/<repo>/commits/<tag> --jq '.sha'
```

The script also compares the server's answer against the local tag and refuses when they disagree,
because a tag that resolves two ways has been repointed — the CVE-2025-30066 case above.

### Then update the repositories

```bash
./scripts/update-repo.sh <repo-path> profiles/flys3c.yml   # --dry-run to preview
```

On Windows, in PowerShell 7:

```powershell
.\scripts\update-repo.ps1 path\to\repo profiles\flys3c.yml   # --dry-run to preview
```

It runs `copier update --defaults --data-file <profile>`. Both flags are load-bearing and neither
failure announces itself: without `--defaults` the command finds no terminal and leaves an empty diff
that reads as "already up to date"; without `--data-file` the repository takes new template content
while keeping its old workflow pin.

No `--vcs-ref` is needed. Copier picks the latest tag that parses as PEP 440, and `workflows/vX.Y.Z`
does not parse — so the workflows stream can never be selected as a template version.

The wrapper adds three checks around that:

- **the profile must not rewrite recorded answers.** `--data-file` takes precedence over them, so the
  wrong profile silently reverts whatever it disagrees with and deletes the files those answers gate.
  Pin changes pass through; anything else needs `--accept-answer-changes`.
- **clean tree, and not behind `origin/main`** — an update from a stale base is computed against the
  wrong template version, and nothing reports that afterwards.
- **conflict markers, after the fact.** Copier writes them inline and **exits 0**, so a green terminal
  and a `<<<<<<<` about to be committed look identical. Finding any is exit 2.

---

## Coverage

Collected by **`dotnet-coverage`**, not coverlet. Coverlet only collects through the VSTest data
collector on SDK-style projects; `dotnet-coverage` wraps an arbitrary command — `dotnet test` on the
.NET CLI toolchain, `vstest.console.exe` on MSBuild — so one collector spans every project shape this
template can produce, and its `merge` reduces a mixed solution to a single report.

**Coverage reports; it never gates.** No threshold fails a build, deliberately. An adopted repository
arrives with whatever coverage it has, and failing its pipeline on day one for a backlog nobody in
the pull request created is the same adoption killer the SAST workflow avoids by scanning diff-aware. If a
minimum ever becomes blocking it belongs in the reusable workflow — one edit reaching every
repository — and never as a Copier answer. A scan threshold in `copier.yml` is the signal that the
reusable workflow's interface is wrong.

Two traps worth knowing, both of which report success while measuring nothing:

- **An empty Cobertura report is `line-rate="1"` — 100%, not 0%.** When the profiler fails to attach,
  `dotnet-coverage` still exits 0 and writes a well-formed file with no classes in it. The summary
  step asserts on the class count and refuses to print a percentage for an empty report.
- **Dynamic instrumentation covers Windows, Linux x64 and macOS x64.** An Apple Silicon developer
  hits the empty-report case locally; CI does not.

---

## Why the SAST workflow keeps its credentials

Every checkout in this project sets `persist-credentials: false` so no token is left in `.git/config`
for later steps — except one. The `sast` job in `_semgrep.yml` checks out **with** credentials,
marked `# zizmor: ignore[artipacked]`. It is the only job in the project that does, which is part of
why Semgrep lives in its own workflow: the exception is scoped to the steps that need it rather than
riding along with every other job that happens to check out.

`semgrep ci` performs its own git operations before scanning: it fetches the commit it diffs against
and the repository's default branch. Semgrep's own recommended workflow checks out with default
settings, so the product assumes credentials are present. Without them those fetches fail, Semgrep
analyzes nothing, and every pull request on that path scans degraded — while reporting success.

What is actually exposed is smaller than it first appears: that job declares `permissions: contents:
read`, so the persisted credential is a **read-only token for a repository whose entire contents the
step has already checked out**. A hostile scanner package could read it and gain nothing it could not
already read. The `artipacked` audit exists mainly to stop a persisted *write-capable* token leaking,
which is not what is here.

**This does not generalize.** The build job keeps `persist-credentials: false`, and so should any new
job unless it has a reason this specific.

---

## How Supply Chain reads a .NET project

Semgrep's C# Supply Chain support reads **`packages.lock.json` and nothing else**. Its "local build"
resolution means *run `dotnet restore`, then open the lockfile it wrote* — its own stack trace names
`Resolve_csproj.invoke_dotnet_restore` followed by an attempt to open that file. Everything below
follows from that.

| project shape | where the lockfile comes from |
| --- | --- |
| SDK-style (`net`, `netframework`) | Semgrep's own `dotnet restore`, under `--allow-local-builds` |
| non-SDK (`netframework-legacy`) | **synthesized from `packages.config`** by a step in `_semgrep-sca.yml` |
| non-SDK with no packages at all | an **empty** lockfile, written by the same step |

A non-SDK project declares its packages in `packages.config`, which never produces a lockfile. Left
alone, a legacy repository resolves **zero** dependencies and Semgrep **exits 0** — a clean-looking
scan that read nothing, on ubuntu and on windows alike. So `_semgrep-sca.yml` rewrites each
`packages.config` into the lockfile shape Semgrep parses before it scans.

That is more faithful than it sounds. `packages.config` does not resolve transitively, so every
package the build uses is already listed there at one exact version. What is lost: it does not record
which packages were asked for directly, so every entry is written as **Direct**, and a legacy
finding's direct/transitive label cannot be trusted. Proven on `demo-consumer-legacy`: accepted
as lockfile parsing, and a reachable CVE reported, with no .NET SDK, no feed credential and no build.

A non-SDK project with **no** packages — no `packages.config`, no `PackageReference` — gets an empty
lockfile. Without one, Semgrep still treats its `.csproj` as a dependency source, runs `dotnet
restore`, finds nothing and reports it unresolved, and the resolution check below fails a repository
with nothing to scan (first seen on `acme.demo-library-legacy`). A non-SDK project that uses
`PackageReference` is left to Semgrep: an empty file there would hide its real dependencies.

The step runs for every repository. It never touches an SDK-style project and never overwrites a real
lockfile. .NET setup is skipped when there is no `global.json`, which is exactly the legacy
flavor; once a lockfile exists, Semgrep parses it and never calls `dotnet`.

### Committed lockfiles (`nuget_lockfiles`)

Without committed lockfiles, two scanners disagree. Semgrep's **managed** scan cannot build anything:
it reads what is committed or nothing. It reports to the same Semgrep project as the CI scan, and the
last one to finish wins. So a managed scan that sees no lockfile marks the CI scan's findings
**fixed**, and on a pull request that has cleared a blocking finding (legacy PR #2). Waiting for the
managed scan does not fix it: on the default branch it runs weekly, on a schedule nobody sets.

So under `nuget_lockfiles: true` every project with NuGet dependencies commits its lockfile, and both
scanners read the same dependency list:

| project shape | where its committed lockfile comes from |
| --- | --- |
| SDK-style, or non-SDK using `PackageReference` | `dotnet restore`, with `RestorePackagesWithLockFile` set in the generated `Directory.Build.props` |
| non-SDK with `packages.config` | `nuget restore` (nuget.exe), which honours the same property and records a `contentHash` for every package |
| no NuGet dependencies | none needed |

**`packages.config` lockfiles are real NuGet lockfiles, not ours.** An earlier design generated them
from `packages.config`, without hashes, and that broke: `nuget restore` reads a lockfile beside a
`packages.config` and refused every package with `NU1403` (no recorded hash to match). A probe on a
Windows runner then established what NuGet does, and a test in Visual Studio 2022 what the IDE does:

| route | with `RestorePackagesWithLockFile` set |
| --- | --- |
| `nuget restore` | writes the lockfile, hashes included; on drift a plain restore rewrites it and `-LockedMode` fails with `NU1004` |
| `msbuild -t:restore -p:RestorePackagesConfig=true` | writes nothing |
| Visual Studio build, no lockfile yet | restores, writes nothing |
| Visual Studio package manager, no lockfile yet | writes a **partial** lockfile, only the package it changed |
| Visual Studio build, lockfile present | keeps it fully current |

So the first lockfile comes from `nuget restore`, and Visual Studio maintains it after that. CI
catches both traps: a missing lockfile, and a partial one that its own restore completes.

**`_dotnet-ci.yml` enforces it** (`require-lockfiles`, the last step of `dotnet / Build and test`).
Restore re-resolves first (`--force-evaluate` / `-ForceEvaluate`), because `--locked-mode` misses a
package removed from a referenced project. Then, for every project with NuGet dependencies, the
build fails, naming the project and the restore command that fixes it, when:
- a lockfile is missing, which also catches `RestorePackagesWithLockFile` being off
- restore created a lockfile, so it was never committed
- restore changed one, so it is stale or partial

The SCA step still synthesizes a hash-less lockfile from `packages.config` for repositories that
commit none (`ci-platform` without `nuget_lockfiles`). Nothing runs `nuget restore` in that job, so
nothing validates the hashes, and a committed lockfile always wins. Its helpers are shared verbatim
with the CI check between `==== shared` markers, and `tests/sca_lockfile.py` fails if the two
copies differ. It also writes the empty lockfile for a project with no packages, which needs no
committed file.

### Exit 0 is not evidence that anything was scanned

Semgrep exits 0 when a dependency source fails to resolve, so the exit code cannot tell a clean scan
from one that read nothing. The SCA steps set `require-resolution` on the shared `semgrep-scan`
action, which reads Semgrep's own per-project verdict and fails the job — naming the project — when a
source was not resolved. That applies to SDK repositories too: an expired feed credential or a version
that does not exist would otherwise pass in silence. SAST does not set it, having nothing to resolve.

## What the CI caller must grant

Permissions on a reusable-workflow chain only reduce. That is usually discussed as a limit on the
caller — it cannot hand the called workflow more than it holds. The other half matters just as much:
**a called job's `permissions:` block is its effective set, not a ceiling.** A job declaring
`contents: read` gets exactly that, even if the caller granted more, and the surplus is discarded
without a warning.

So the two sides are a contract, and both must name every permission the job needs:

| Job | Grant | Why |
|---|---|---|
| `ci.yml` → `dotnet` | `contents: read` | check out the repository |
| | `packages: read` | restore from the organization's package feed |
| | `id-token: write` | only when `ci_oidc` — mint an OIDC token |
| `cd.yml` → `dotnet` | `contents: read` | check out the repository |
| | `packages: write` | publish to GitHub Packages |
| | `id-token: write` | Sigstore signs the provenance and SBOM with this run's OIDC identity |
| | `attestations: write` | record both attestations against the repository |

Several of these are unconditional even when unused. Job permissions cannot be conditional — there is
no `if:` on a permissions block and no expression support inside one — so a grant gated on an answer
has nothing to match it on the called side. `packages: read` is granted on the CI path even for
repositories that restore nothing, and the two attestation permissions are granted on the CD path
even when `provenance_attestation` and `sbom_attestation` are both off. What is gated is the *step*, not the grant.

`cd.yml` exists at all only when the repository publishes, so these are not ambient: a repository
with `packaging: none` receives no CD workflow and none of these permissions.

**Repoint with `copier update`, not by editing the pin.** The caller is generated, so an update
delivers the new SHA and the grants that SHA requires together. Editing the `uses:` line by hand
delivers one without the other, and the resulting failure is a `403` from the package feed rather
than anything naming permissions — which sends the investigation to the feed's access settings, where
nothing is wrong.

---

## Why the package is pushed with `GITHUB_TOKEN`

Trusted publishing — short-lived, OIDC-federated credentials instead of a stored API key — targets
nuget.org. **GitHub Packages has no equivalent flow**, so the choice is not between trusted
publishing and a token; it is between which token.

`GITHUB_TOKEN` is the better one. It is ambient, scoped to a single workflow run, rotated
automatically, and there is nothing stored anywhere to leak. A personal access token or a
long-lived org secret would be strictly worse on every one of those.

**A guard was lost here, and the loss is deliberate.** The push step used to carry
`# zizmor: ignore[use-trusted-publishing]`. Once the job gained `id-token: write` for provenance
attestation, that audit stopped firing altogether — verified by removing the suppression and
observing no change to zizmor's count. Nothing about the credential changed; the push still uses
`--api-key`. zizmor appears to infer OIDC capability from the permission and stand down, so this
decision no longer has a tool watching it. Removing `id-token: write` would bring the finding back.

---

## What this cannot do

Most high-value repository controls are **server-side state**, not files. No scaffolder can set them
and `copier update` can never change them:

- Branch protection and required status checks (organization ruleset)
- Secret scanning and push protection (organization security configuration)
- Default `GITHUB_TOKEN` permissions and fork pull request approval (Actions policy)
- Repository visibility (set at creation)

Without these, a generated repository is missing controls it otherwise appears to have — a failing
build does not block a merge unless something requires the check. Every generated repository lists
the relevant settings in its own README, and `scripts/harden-repo-settings.sh` applies the ones that
have an API.

---

## Repository layout

```
copier.yml            question set: Tier 1 prompts, Tier 2 answers, validators
template/             everything a generated repository receives
profiles/             one file per organization, all tracked (see Profiles)
examples/             committed generated output, regenerated and drift-checked by CI
.github/workflows/    _*.yml are reusable workflows; the rest is this repository's own CI
scripts/              regenerate examples; apply repository settings; tag releases; bump pins; update repos
tests/                generation matrix, validators, repoint proof, update roundtrip,
                      profile bump, scan wiring, tag-release proof, sca lockfile,
                      lockfile check, cd wiring, sbom step
```

Reusable workflows are prefixed `_` because GitHub requires them to sit flat in
`.github/workflows/` alongside this repository's own CI. The prefix keeps the two kinds distinct and
makes extraction a clean glob when the workflows move into their own repository.

---

## Development

### Prerequisites

Beyond `copier` from the quick start, the test suite needs `zizmor` and `pyyaml`, pinned to
the same versions CI uses, and `gh` authenticated to this instance:

```bash
uv tool install copier==9.17.1
uv tool install zizmor==1.30.1
python3 -m pip install pyyaml          # a library, so not a `uv tool` candidate
gh auth login
```

**On Windows**, in PowerShell 7. Git for Windows provides the Git Bash the `.sh` scripts need, and
`py -3` replaces `python3` for the reason in the traps below:

```powershell
winget install --id Git.Git -e
winget install --id GitHub.cli -e
uv tool install copier==9.17.1
uv tool install zizmor==1.30.1
py -3 -m pip install pyyaml
gh auth login
```

### Windows traps

Each of these fails in a way that blames the wrong component, so they are worth reading before
the first run rather than after.

**Windows opens Windows PowerShell 5.1, not PowerShell 7.** They are separate programs: the Start
menu's "Windows PowerShell" and Windows Terminal's "Windows PowerShell" profile are 5.1, while
PowerShell 7 is the entry named just "PowerShell". This repository's `.ps1` scripts require 7 and
refuse to start under 5.1. Copied commands fail in 5.1 too, with errors that say nothing about the
shell:

- `&&` is a parse error: *"The token '&&' is not a valid statement separator in this version."*
- An argument containing double quotes is split before the program sees it, so `gh` reports
  *"accepts 1 arg(s), received 2"* for a command that is correct.

To check which one you are in:

```powershell
$PSVersionTable.PSVersion
```

Making Windows Terminal's "PowerShell" profile the default is the lasting fix.

**Run the `.sh` scripts through Git Bash by full path.** In PowerShell a bare `bash` resolves to
`C:\Windows\System32\bash.exe`, the WSL launcher. It drops you into whatever distro is registered,
often just `docker-desktop`, where copier does not exist, and the error then blames copier rather
than the shell. `bump-profile` and `update-repo` have `.ps1` launchers, so use those instead. For
everything else:

```powershell
& "C:\Program Files\Git\bin\bash.exe" ./scripts/regenerate-examples.sh
```

**Use `py -3`, never `python3`.** On Windows `python3` is an app-execution alias in
`%LOCALAPPDATA%\Microsoft\WindowsApps`, and what it does depends on what else is installed:

- **No Store Python** — a stub that prints *"Python was not found"* and exits 9009.
- **Store Python** — the real interpreter, with the right version and `sys.executable`. But it runs in
  an app-container context where child processes cannot canonicalize paths outside it. The tests
  shell out to `copier`, so every generation fails at once with
  `error: uv trampoline failed to canonicalize script path`, which reads as a broken copier install.
- **An installer that routes the alias to your own Python** — works.

`py -3` is the Python launcher that ships with python.org's installer, so it behaves the same on every
machine. The `.sh` launchers find a working interpreter by trying each one rather than trusting the
name.

### Running the suite

```bash
python3 tests/check_profiles.py        # every Tier 2 answer is in the example profile
python3 tests/generation-matrix.py     # every answer combination generates and asserts clean
python3 tests/validators.py            # generation refuses invalid answers
python3 tests/profile_bump.py          # a profile bump changes two values and no comments
python3 tests/scan_wiring.py           # the scan workflows are wired to the shared action
python3 tests/sca_lockfile.py          # legacy packages.config becomes a lockfile Semgrep reads
python3 tests/lockfile_check.py        # a missing or stale lockfile fails the build
python3 tests/cd_wiring.py             # the release attests what it publishes, before publishing it
python3 tests/sbom_step.py dotnet examples/dotnet-minimal   # the SBOM step lists real dependencies, not test ones
./tests/tag-release-proof.sh           # release tags label the stream they claim
./tests/repoint-proof.sh               # repointing changes only the workflow-source files
./tests/update-roundtrip.sh            # a template change applies without losing local work
pwsh -NoProfile -File tests/doc_blocks.ps1   # every PowerShell block in the READMEs parses
./scripts/regenerate-examples.sh       # refresh examples/ after any template change
```

On Windows, in PowerShell 7:

```powershell
py -3 tests\check_profiles.py
py -3 tests\generation-matrix.py
py -3 tests\validators.py
py -3 tests\profile_bump.py
py -3 tests\scan_wiring.py
py -3 tests\sca_lockfile.py
py -3 tests\cd_wiring.py
py -3 tests\sbom_step.py dotnet examples\dotnet-minimal
& "C:\Program Files\Git\bin\bash.exe" ./tests/tag-release-proof.sh
& "C:\Program Files\Git\bin\bash.exe" ./tests/repoint-proof.sh
& "C:\Program Files\Git\bin\bash.exe" ./tests/update-roundtrip.sh
pwsh -NoProfile -File tests\doc_blocks.ps1
pwsh -NoProfile -File tests\windows-launchers.ps1   # Windows only: runs the .ps1 launchers
& "C:\Program Files\Git\bin\bash.exe" ./scripts/regenerate-examples.sh
```

All of these run in CI. So does `tests/sbom_step.py msbuild`, which needs a legacy repository that
has already been generated with `packaging=nuget` and packed, so it runs only in the
`legacy-packaging` job. `examples/` is generated output — if you change the template, regenerate and
commit it, or the drift check fails.
