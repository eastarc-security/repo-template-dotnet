#Requires -Version 7.4
<#
Runs the PowerShell launchers the way a Windows user does: in a child pwsh, by
path, with the exit code taken from the process. CI runs this on windows-latest.

    pwsh -NoProfile -File tests/windows-launchers.ps1

bump-profile resolves a real tag through `gh`, so it needs `gh` authenticated to
the template's host. update-repo runs hermetically against a throwaway clone of
this repository tagged v9999.x: update_repo.py passes no --vcs-ref, so copier
takes the highest PEP 440 tag and anything lower than the real tags is ignored.
#>

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$Pwsh = (Get-Process -Id $PID).Path
$Tag = 'workflows/v0.15.2'
$Work = Join-Path ([IO.Path]::GetTempPath()) "windows-launchers-$PID"
New-Item -ItemType Directory -Path $Work | Out-Null
$script:Failures = 0

function Check([string] $Label, [bool] $Ok, [string] $Detail = '') {
    if ($Ok) {
        Write-Output "  ok    $Label"
    } else {
        Write-Output "  FAIL  $Label"
        if ($Detail) { Write-Output ($Detail.TrimEnd() -replace '(?m)^', '        ') }
        $script:Failures++
    }
}

# A Windows user's PATH has no Unix userland. Git Bash, and some runner images,
# put Git's usr\bin on it, where a call to `env` succeeds here and fails for them.
# What a user does have is Git's cmd\ wrapper; the raw mingw64 git.exe crashes
# (0xC0000005) once usr\bin is gone, so put the wrapper first.
$gitRoot = Split-Path (Get-Command git -CommandType Application | Select-Object -First 1).Source
while ($gitRoot -and -not (Test-Path -LiteralPath (Join-Path $gitRoot 'cmd\git.exe'))) {
    $gitRoot = Split-Path $gitRoot
}
$UserPath = @(
    if ($gitRoot) { Join-Path $gitRoot 'cmd' }
    $env:PATH -split ';' | Where-Object { $_ -and -not (Test-Path -LiteralPath (Join-Path $_ 'env.exe')) }
) -join ';'

# Child process, so `exit $LASTEXITCODE` inside the launcher is what we observe.
function Invoke-Launcher([string] $Name, [string[]] $Arguments) {
    $path = Join-Path $RepoRoot "scripts/$Name"
    $saved = $env:PATH
    $env:PATH = $UserPath
    try { $out = & $Pwsh -NoProfile -File $path @Arguments 2>&1 | Out-String }
    finally { $env:PATH = $saved }
    [pscustomobject]@{ Code = $LASTEXITCODE; Output = $out }
}

function Invoke-Native([string] $Exe, [string[]] $Arguments, [string] $Cwd) {
    Push-Location $Cwd
    try { $out = & $Exe @Arguments 2>&1 | Out-String } finally { Pop-Location }
    if ($LASTEXITCODE -ne 0) { throw "$Exe $($Arguments -join ' ') failed:`n$out" }
    $out
}

function Initialize-GitIdentity([string] $Repo) {
    Invoke-Native git @('config', 'user.name', 'windows-launchers') $Repo | Out-Null
    Invoke-Native git @('config', 'user.email', 'windows-launchers@example.invalid') $Repo | Out-Null
}

# A profile copy whose pin is NOT the tag under test, so a bump has to write.
function Initialize-StaleProfile([string] $Path) {
    $text = [IO.File]::ReadAllText((Join-Path $RepoRoot 'profiles/flys3c.yml'))
    $text = $text -replace '(?m)^workflow_ref:.*$', ('workflow_ref: "' + ('0' * 40) + '"')
    $text = $text -replace '(?m)^workflow_version:.*$', 'workflow_version: workflows/v0.0.0'
    [IO.File]::WriteAllText($Path, $text)
}

try {
    Write-Output '== bump-profile.ps1'

    $p1 = Join-Path $Work 'dry-run.yml'
    Initialize-StaleProfile $p1
    $before = [IO.File]::ReadAllText($p1)
    $r = Invoke-Launcher 'bump-profile.ps1' @('--dry-run', $p1, $Tag)
    Check 'dry run resolves the tag and exits 0' ($r.Code -eq 0 -and $r.Output -match "$Tag -> [0-9a-f]{40}") $r.Output
    Check 'dry run writes nothing' ([IO.File]::ReadAllText($p1) -ceq $before)

    $p2 = Join-Path $Work 'write.yml'
    Initialize-StaleProfile $p2
    $r = Invoke-Launcher 'bump-profile.ps1' @($p2, $Tag)
    $written = [IO.File]::ReadAllText($p2)
    Check 'bump exits 0' ($r.Code -eq 0) $r.Output
    Check 'bump rewrites both pin keys' (
        $written -match '(?m)^workflow_ref: "[0-9a-f]{40}"$' -and
        $written -match "(?m)^workflow_version: $([regex]::Escape($Tag))$") $written
    # .gitattributes pins profiles to LF; a CRLF write shows as a whole-file diff.
    Check 'bump keeps LF line endings' (-not $written.Contains("`r")) 'file contains CR'

    # pwsh 7.5+ expands an unquoted `~` for native commands; 7.4 and a quoted
    # argument do not, so the script has to expand it itself.
    $home_ = [IO.Path]::GetFullPath($HOME).TrimEnd('\', '/')
    if ($p1.StartsWith($home_, [StringComparison]::OrdinalIgnoreCase)) {
        $tilde = '~' + $p1.Substring($home_.Length)
        $r = Invoke-Launcher 'bump-profile.ps1' @('--dry-run', $tilde, $Tag)
        Check 'a ~ path resolves' ($r.Code -eq 0) $r.Output
    } else {
        Check 'a ~ path resolves (temp dir is not under HOME, cannot build one)' $false
    }

    $r = Invoke-Launcher 'bump-profile.ps1' @('--dry-run', $p1, 'workflows/v0.0.0')
    Check 'an unknown tag is a gh failure, exit 1' (
        $r.Code -eq 1 -and $r.Output -notmatch 'command not found') $r.Output

    Write-Output '== update-repo.ps1'

    $tpl = Join-Path $Work 'template'
    $app = Join-Path $Work 'app'
    $profileYml = Join-Path $Work 'example.yml'
    Copy-Item (Join-Path $RepoRoot 'profiles/example.yml') $profileYml

    # Pinned to the commit under test: CI checks out a detached merge commit,
    # which a plain clone does not reliably land on.
    $head = (Invoke-Native git @('rev-parse', 'HEAD') $RepoRoot).Trim()
    Invoke-Native git @('clone', '--quiet', '--no-local', $RepoRoot, $tpl) $Work | Out-Null
    Invoke-Native git @('checkout', '--quiet', '--detach', $head) $tpl | Out-Null
    Initialize-GitIdentity $tpl
    Invoke-Native git @('tag', 'v9999.0.0') $tpl | Out-Null

    Invoke-Native copier @(
        'copy', '--quiet', '--defaults', '--data-file', $profileYml,
        '--data', 'project_name=launcher-probe',
        '--data', 'project_description=windows-launchers fixture',
        '--data', 'owning_team=@your-org/platform',
        $tpl, $app) $Work | Out-Null
    Invoke-Native git @('init', '--quiet', '-b', 'main') $app | Out-Null
    Initialize-GitIdentity $app
    Invoke-Native git @('add', '-A') $app | Out-Null
    Invoke-Native git @('commit', '--quiet', '-m', 'generated') $app | Out-Null

    # A template change for the update to deliver.
    $readmeTpl = Join-Path $tpl 'template/README.md.jinja'
    [IO.File]::AppendAllText($readmeTpl, "`nlauncher-marker: first`n")
    Invoke-Native git @('commit', '--quiet', '-am', 'marker') $tpl | Out-Null
    Invoke-Native git @('tag', 'v9999.0.1') $tpl | Out-Null

    $r = Invoke-Launcher 'update-repo.ps1' @('--dry-run', $app, $profileYml)
    $status = Invoke-Native git @('status', '--porcelain') $app
    Check 'dry run exits 0' ($r.Code -eq 0) $r.Output
    Check 'dry run leaves the tree untouched' ([string]::IsNullOrWhiteSpace($status)) $status

    $r = Invoke-Launcher 'update-repo.ps1' @($app, $profileYml)
    $readme = [IO.File]::ReadAllText((Join-Path $app 'README.md'))
    $answers = [IO.File]::ReadAllText((Join-Path $app '.copier-answers.yml'))
    Check 'update exits 0' ($r.Code -eq 0) $r.Output
    Check 'update delivers the template change' ($readme.Contains('launcher-marker: first'))
    Check 'update records the new template version' ($answers -match '(?m)^_commit: v9999\.0\.1') $answers
    Invoke-Native git @('add', '-A') $app | Out-Null
    Invoke-Native git @('commit', '--quiet', '-m', 'update') $app | Out-Null

    # The .sh launcher from Git Bash, where Windows maintainers run the other
    # scripts and `python3` may be the Store alias stub. A real update rather than
    # --help, so copier runs as a child. Forward slashes: GNU dirname splits on `/`.
    $sh = ($RepoRoot -replace '\\', '/') + '/scripts/update-repo.sh'
    $saved = $env:PATH
    $env:PATH = $UserPath
    try { $out = & (Join-Path $gitRoot 'bin\bash.exe') $sh --dry-run $app $profileYml 2>&1 | Out-String }
    finally { $env:PATH = $saved }
    Check 'the .sh launcher runs from Git Bash' ($LASTEXITCODE -eq 0) $out

    # Copier gives --data-file precedence, so a profile that disagrees on a
    # non-pin answer would silently rewrite it. Refused with 2, not 1.
    $wrong = Join-Path $Work 'wrong.yml'
    $text = [IO.File]::ReadAllText($profileYml)
    [IO.File]::WriteAllText($wrong, ($text -replace '(?m)^secret_scanner:.*$', 'secret_scanner: none'))
    $r = Invoke-Launcher 'update-repo.ps1' @($app, $wrong)
    Check 'a non-pin answer change exits 2' ($r.Code -eq 2) $r.Output

    # Both sides edit the same line: copier writes markers inline and exits 0.
    $appReadme = Join-Path $app 'README.md'
    [IO.File]::WriteAllText($appReadme,
        ([IO.File]::ReadAllText($appReadme) -replace 'launcher-marker: first', 'launcher-marker: local'))
    Invoke-Native git @('commit', '--quiet', '-am', 'local edit') $app | Out-Null
    [IO.File]::WriteAllText($readmeTpl,
        ([IO.File]::ReadAllText($readmeTpl) -replace 'launcher-marker: first', 'launcher-marker: upstream'))
    Invoke-Native git @('commit', '--quiet', '-am', 'upstream edit') $tpl | Out-Null
    Invoke-Native git @('tag', 'v9999.0.2') $tpl | Out-Null
    $r = Invoke-Launcher 'update-repo.ps1' @($app, $profileYml)
    Check 'conflict markers exit 2' ($r.Code -eq 2 -and $r.Output -match 'README\.md') $r.Output

    $r = Invoke-Launcher 'update-repo.ps1' @($app, $profileYml)
    Check 'a dirty tree exits 1' ($r.Code -eq 1 -and $r.Output -match 'dirty') $r.Output
}
finally {
    Remove-Item -Recurse -Force $Work -ErrorAction SilentlyContinue
}

if ($script:Failures -gt 0) {
    Write-Output "`n$($script:Failures) check(s) failed"
    exit 1
}
Write-Output "`nall checks passed"
# Explicit: Actions' pwsh wrapper exits with $LASTEXITCODE, which the last case
# above deliberately leaves at 1.
exit 0
