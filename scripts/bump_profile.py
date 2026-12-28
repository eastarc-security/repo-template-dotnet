#!/usr/bin/env python3
"""Pin a profile's reusable-workflow reference to a workflows tag.

    ./scripts/bump-profile.sh profiles/flys3c.yml workflows/v0.12.0
    ./scripts/bump-profile.sh --dry-run profiles/flys3c.yml workflows/v0.12.0

A profile bump is driven by the WORKFLOWS stream moving, not by a template tag.
`workflow_ref` names the commit a generated repository executes; a release that
changes no `.github/workflows/_*.yml` needs no bump here.

The tag is resolved to a SHA from the SERVER, which is the command copier.yml
already documents. When the tag also exists locally the two are compared, and a
disagreement is refused rather than pinned to: a tag that resolves differently
on the server than in a checkout has been repointed, which is how CVE-2025-30066
reached more than 23,000 repositories. `allow_mutable_workflow_ref` exists to
keep that out of generated repositories; this keeps it out of the profile.

Rewriting is line-based, not a YAML round-trip, because these files are more
comment than value and a round-trip would discard every one of them.

Exit codes: see _lib.py.
"""

from __future__ import annotations

import argparse
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import yaml  # noqa: E402

from _lib import (  # noqa: E402
    EXIT_UNACCEPTABLE,
    SHA_RE,
    die,
    git,
    host_from_remote,
    run,
)

WORKFLOWS_TAG_RE = re.compile(r"workflows/v\d+\.\d+\.\d+")


def rewrite(text: str, sha: str, tag: str) -> str:
    """Return `text` with workflow_ref and workflow_version repinned.

    Pure, so the tests can exercise it without touching the network. Both keys
    are matched only at the start of a line, so a mention inside a comment is
    left alone.

    workflow_ref is quoted: an unquoted all-digit value parses as a number and
    fails validation with a message that does not mention quoting.
    """
    for key, replacement in (
        ("workflow_ref", f'workflow_ref: "{sha}"'),
        ("workflow_version", f"workflow_version: {tag}"),
    ):
        pattern = re.compile(rf"^{key}:.*$", re.M)
        if not pattern.search(text):
            raise KeyError(key)
        text = pattern.sub(replacement, text, count=1)
    return text


def resolve_tag(repo: str, tag: str, host: str | None) -> str:
    """Resolve a tag to a COMMIT SHA via the API.

    Via `repos/{repo}/commits/{ref}`, which dereferences to the commit whatever
    the tag's kind. The `git/ref/tags/{tag}` endpoint does not: for an annotated
    tag `.object.sha` is the TAG OBJECT, a different 40-hex value that the
    workflow_ref validator accepts and no runner can resolve. That surfaces as
    `workflow was not found`, which reads as a bad path.
    """
    args = ["gh", "api", f"repos/{repo}/commits/{tag}", "--jq", ".sha"]
    sha = run(args, env={"GH_HOST": host} if host else None)
    if not SHA_RE.match(sha):
        die(f"resolved '{tag}' to something that is not a commit SHA: {sha!r}")
    return sha


def main() -> int:
    ap = argparse.ArgumentParser(add_help=True, description=__doc__)
    ap.add_argument("-n", "--dry-run", action="store_true", help="write nothing")
    ap.add_argument("--host", help="GitHub host (default: this repo's origin)")
    ap.add_argument("profile", type=Path)
    ap.add_argument("tag", help="e.g. workflows/v0.12.0")
    args = ap.parse_args()
    # A quoted `~` reaches us unexpanded from PowerShell, as does any `~` on 7.4.
    args.profile = args.profile.expanduser()

    if not WORKFLOWS_TAG_RE.fullmatch(args.tag):
        die(f"expected a tag like workflows/v1.2.3, got '{args.tag}'")
    if not args.profile.is_file():
        die(f"no such profile: {args.profile}")

    here = Path(__file__).resolve().parent.parent
    text = args.profile.read_text(encoding="utf-8")
    loaded = yaml.safe_load(text) or {}
    repo = loaded.get("workflow_repo")
    if not repo:
        die(f"{args.profile} has no workflow_repo")

    host = args.host or host_from_remote(here)
    sha = resolve_tag(repo, args.tag, host)

    # A local tag that disagrees with the server's means the tag moved.
    local = git(["rev-list", "-n", "1", args.tag], cwd=here, check=False)
    if local and local != sha:
        die(
            f"'{args.tag}' resolves differently on the server and locally:\n"
            f"  server: {sha}\n"
            f"  local:  {local}\n"
            "the tag has been repointed, or this checkout is stale — "
            "run `git fetch --tags` and, if they still differ, do not pin to it.",
            EXIT_UNACCEPTABLE,
        )

    try:
        updated = rewrite(text, sha, args.tag)
    except KeyError as exc:
        die(f"{args.profile} has no {exc.args[0]} key")

    print(f"profile: {args.profile}")
    print(f"repo:    {repo}{f'  (host {host})' if host else ''}")
    print(f"{args.tag} -> {sha}")
    print()

    if updated == text:
        print("already pinned there; nothing to do")
        return 0

    for before, after in zip(text.splitlines(), updated.splitlines()):
        if before != after:
            print(f"  - {before}")
            print(f"  + {after}")
    print()

    if args.dry_run:
        print("--dry-run: nothing written")
        return 0

    # newline="\n": text mode writes CRLF on Windows, and .gitattributes pins
    # profiles to LF, so the bump would show as a whole-file diff.
    args.profile.write_text(updated, encoding="utf-8", newline="\n")
    print(f"wrote {args.profile}")

    # A version in prose does not move when the pin does. workflow_version
    # states it two lines below, so anything left here is a second copy.
    stale = sorted({t for t in WORKFLOWS_TAG_RE.findall(updated) if t != args.tag})
    if stale:
        print(f"\nwarning: {args.profile} still mentions {', '.join(stale)}")
        print("a version repeated in a comment is a second place to update")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
