#Requires -Version 7.4
# Windows launcher. All logic lives in bump_profile.py, so this file and its .sh
# counterpart carry nothing that could disagree with each other.
#
# `py -3`, never `python3`: on Windows `python3` is the Store app-execution alias,
# which is either not an interpreter at all or one that fails every child
# process. See "Windows traps" in README.md.
$ErrorActionPreference = 'Stop'
if (-not (Get-Command py -CommandType Application -ErrorAction SilentlyContinue)) {
    [Console]::Error.WriteLine('py not found: install Python from python.org, which includes the py launcher')
    exit 1
}
& py -3 (Join-Path $PSScriptRoot 'bump_profile.py') @args
exit $LASTEXITCODE
