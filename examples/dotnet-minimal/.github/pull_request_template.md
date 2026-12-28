## What changed

<!-- What this does, and why. Link the issue or ticket. -->

## How it was verified

<!-- What you actually ran or observed. "Tests pass" is weaker than naming the case you checked. -->

- [ ] `dotnet build` and `dotnet test` pass locally
- [ ] New behavior has tests; a bug fix has a test that failed before it
## Security

Tick anything this change touches — these need closer review, and
@your-org/platform may be added automatically via CODEOWNERS.

- [ ] Authentication or authorization
- [ ] Cryptography, secrets, tokens or certificates
- [ ] Data access, or any SQL
- [ ] Deserialization of external input
- [ ] File paths or process execution built from input
- [ ] CI configuration or build settings
- [ ] None of the above

<!--
  Reminders, not a checklist to tick past:
    - No secrets in code, config, tests or commit messages.
    - Parameterize every query. Never concatenate SQL.
    - Do not weaken an analyzer or suppress a nullable warning to make a build
      pass — that converts a caught problem into an uncaught one.
    - Pipeline logic belongs in the workflow repository, not inlined here.
-->
