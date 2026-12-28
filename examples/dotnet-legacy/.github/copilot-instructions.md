# Review guidance

## Project

dotnet-legacy: Example output of the paved-road template. .NET Framework (v4.8), non-SDK project with `packages.config`, built with MSBuild and tested with VSTest on Windows.
Shared build settings live in `Directory.Build.props`. The .NET code analyzers (CA rules) do **not**
run on this project format, and warnings are not errors, so nothing automated catches what they would.

## What to prioritize

Report findings with a concrete failure scenario (the input or state that makes the code wrong).
In order:

1. **Secrets** in code, tests, logs, comments, or committed config: connection strings,
   `appsettings*.json` values, `*.pfx`/`*.snk` files. Configuration secrets come from user secrets,
   environment variables or a vault, never from committed files.
2. **Authentication and authorization** on every new endpoint, controller or handler (`[Authorize]`
   and policies, not an opt-in that a new action can miss); never trust a client-supplied identifier
   for an authorization decision; tenant-scope every query.
3. **Injection**: SQL built by concatenation or interpolation (`FromSqlRaw`, `SqlCommand` text) instead
   of parameters; `Process.Start` with input-built arguments; file paths from input without
   canonicalization; `BinaryFormatter`, `TypeNameHandling` other than `None`, or other polymorphic
   deserialization of untrusted data; XML parsing with DTD processing enabled; unencoded output in
   Razor (`Html.Raw`); CSV formula injection in exports.
4. **Crypto and transport**: disabled certificate validation
   (`ServerCertificateCustomValidationCallback` returning true), weak algorithms (MD5/SHA1 for
   security, ECB, hard-coded keys or IVs), `Random` used for tokens instead of
   `RandomNumberGenerator`.
5. **Sensitive data** newly logged or returned; exception details or stack traces in responses
   outside development.
6. **Dependencies**: new or upgraded packages that are unnecessary, unmaintained or not pinned to an
   exact version.
7. **GitHub Actions**: unpinned actions, broad `permissions:`, `${{ github.event.* }}` in `run:`.
8. Correctness bugs, including nullable warnings suppressed with `!` instead of handled, and missing
   tests for failure paths.

## What to skip

Pure formatting. Do **not** skip issues on the assumption that an analyzer catches them: none runs here.
