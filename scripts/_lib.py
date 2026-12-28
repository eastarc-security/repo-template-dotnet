"""Shared helpers for the maintainer scripts in this directory.

The scripts are Python so that one implementation serves both platforms; the
.sh and .ps1 files beside them only launch it. Keeping the logic here rather
than in either wrapper is what stops the two from ever disagreeing.

Exit codes are shared across the scripts, and follow harden-repo-settings.sh:

    0  did what was asked, or --dry-run found nothing to object to
    1  could not run: an invalid argument, dirty tree, unreachable repository
    2  ran, and the result is not acceptable

One exception: argparse exits 2 on a missing or unknown argument, before any of
this code runs.

1 and 2 are deliberately separate. A single failure code makes "I could not
check" and "I checked and it is wrong" indistinguishable, and in a pipeline the
wrong one of those gets ignored.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

# These scripts print em-dashes. On Windows stdout and stderr fall back to the
# locale codepage (cp1252) whenever they are not a terminal, so redirected output
# is mangled. Harmless elsewhere, since UTF-8 is already the default.
sys.stdout.reconfigure(encoding="utf-8")
sys.stderr.reconfigure(encoding="utf-8")

EXIT_CANNOT_RUN = 1
EXIT_UNACCEPTABLE = 2

SHA_RE = re.compile(r"^[0-9a-fA-F]{40}$")


def die(message: str, code: int = EXIT_CANNOT_RUN) -> "NoReturn":  # type: ignore[valid-type]
    """Print to stderr and exit. Never used for a result the caller can act on."""
    print(message, file=sys.stderr)
    raise SystemExit(code)


def run(
    args: list[str],
    cwd: Path | None = None,
    check: bool = True,
    env: dict[str, str] | None = None,
) -> str:
    """Run a command and return its stdout, stripped.

    Raises SystemExit rather than CalledProcessError: these are user-facing
    scripts, and a traceback would bury the one line that says what went wrong.

    `env` is merged over the current environment. Pass variables this way, never
    with an `env VAR=x` prefix: `env` is a Unix command, absent on Windows.

    Decoded as UTF-8 explicitly: `text=True` alone uses the locale codepage on
    Windows, which garbles or crashes on output from copier and gh.
    """
    try:
        proc = subprocess.run(
            args,
            cwd=str(cwd) if cwd else None,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            env={**os.environ, **env} if env else None,
        )
    except FileNotFoundError:
        die(f"command not found: {args[0]}")
    if check and proc.returncode != 0:
        detail = (proc.stderr or proc.stdout).strip()
        die(f"{' '.join(args)} failed:\n  {detail}")
    return proc.stdout.strip()


def git(args: list[str], cwd: Path, check: bool = True) -> str:
    return run(["git", *args], cwd=cwd, check=check)


def require_git_repo(path: Path) -> None:
    if not path.is_dir():
        die(f"not a directory: {path}")
    proc = subprocess.run(
        ["git", "rev-parse", "--git-dir"],
        cwd=str(path),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
    )
    if proc.returncode != 0:
        die(f"not a git repository: {path}")


def require_clean_tree(path: Path) -> None:
    """Refuse to act on a dirty tree.

    copier update requires one, and beyond that a script that rewrites files
    should not be the reason a half-finished edit becomes unrecoverable.
    """
    if git(["status", "--porcelain"], cwd=path):
        die(f"working tree is dirty: {path}\ncommit or stash first")


def require_not_behind(path: Path, upstream: str = "origin/main") -> None:
    """Refuse to act on a stale base.

    An update computed against an out-of-date checkout produces a diff from the
    wrong template version, and nothing downstream reports that it happened.
    """
    if not git(["rev-parse", "--verify", "-q", upstream], cwd=path, check=False):
        return  # no such upstream; nothing to compare against
    behind = git(["rev-list", "--count", f"HEAD..{upstream}"], cwd=path)
    if behind != "0":
        die(f"HEAD is {behind} commit(s) behind {upstream}: {path}\npull first")


def host_from_remote(path: Path) -> str | None:
    """Hostname of a repository's origin remote.

    `gh` without a host silently addresses github.com, so on an Enterprise
    instance every call reaches the wrong server and fails on a 404 that names
    neither the host nor the cause.
    """
    url = git(["remote", "get-url", "origin"], cwd=path, check=False)
    if not url:
        return None
    m = re.match(r"^(?:https?://|ssh://)?(?:[^@/]+@)?([^/:]+)", url)
    return m.group(1) if m else None
