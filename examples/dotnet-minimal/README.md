# dotnet-minimal

Example output of the paved-road template

- **Owner:** @your-org/platform
- **Target:** `net10.0`

## Building

```bash
dotnet build
dotnet test
```

This needs the .NET SDK band `global.json` pins, which is 10. On Windows:
`winget install --id Microsoft.DotNet.SDK.10 -e`.

## Platform

CI and deployment logic is provided by versioned reusable workflows owned by the platform team,
not written in this repository:

- **Workflow source:** `eastarc-security/repo-template-dotnet`
- **Pinned version:** `workflows/v0.1.0` (commit `000000000000`)

The pin is an immutable commit, not a movable tag, so what this repository runs cannot change
without a reviewed commit here. Upgrading is a template update (below), not something that happens
to you.

Do not inline build, test, or scan steps here. Keeping them in the workflow repository is what
allows a change to reach every repository at once — a version bump arrives here without this repo
being regenerated. If you need something the pipeline does not do, ask @your-org/platform.

## Post-generation checklist

Everything else in this repository works as generated. The items below are **repository or
organization settings with no file representation**, so no scaffolder can set them — they have to
be turned on by a person or by Terraform. Until they are, the repository is missing controls it
otherwise appears to have.

| Setting | Where | Why it matters |
|---|---|---|
| Branch protection / required checks | Org ruleset targeting this repo | Without it CI is advisory — a failing build does not block a merge |
| Secret scanning + push protection | Org security configuration | Stops a credential being committed in the first place |

| Visibility | Set at creation | `copier update` can never change it — a later change is manual or Terraform |

When you configure required checks, these are the exact names to select:

- `dotnet / Build and test`
- `actions / Workflow analysis`
- `secrets / Secret scan`
- `security / SAST`

A reusable workflow composes its check name from the calling job and the job inside the reusable
workflow. The workflow name (`CI`) is displayed above them in the web UI but is **not** part of the
name a rule matches, so a rule naming `CI / dotnet / Build and test` matches nothing at all.

**Pick them from the rule's search box rather than typing them.** A branch-protection rule naming a
check that does not exist is not an error, it simply never matches, so the rule looks configured and
blocks nothing.

Visibility is worth calling out: making a repository public exposes its **entire git history**, not
just the current state. Anything ever committed is disclosed permanently.

## About this repository

This repository was generated from the `repo-template-dotnet` paved-road template, version
`<normalized for the committed example>`. It carries the organization's CI/CD and security scanning
as standard.

To receive later template improvements, from the repository root:

```bash
copier update --defaults --data-file <path to your organization's profile>
```

Both flags are load-bearing, and neither failure announces itself:

- **`--defaults`** — without it the command re-prompts every question, finds no terminal, and leaves
  an empty diff. That is indistinguishable from "already up to date".
- **`--data-file`** — carries the organization's shared answers, including the pinned workflow
  version. Without it the update takes new template content while keeping the old pin, so this
  repository goes on executing the workflows it was generated with.

The profile lives in `profiles/` in the template repository, `<normalized for the committed example>`,
which you need cloned locally: `--data-file` takes a path, not a URL.

Your local changes are preserved. Where one collides with a template change you get ordinary conflict
markers — but **copier exits 0 with those markers written into the file**, so nothing fails to tell
you. Check before committing.
