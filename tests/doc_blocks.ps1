#Requires -Version 7.4
<#
Parses every PowerShell code block the READMEs ship, with PowerShell's own
parser. bash line continuations, `<placeholder>`s (`<` is reserved in
PowerShell) and lines starting with `--` fail here rather than in front of a
Windows user.

The template is rendered with every Windows-facing section switched on. The
committed examples leave consume_org_packages off, so without this the restore
section is never rendered anywhere CI looks.

    pwsh -NoProfile -File tests/doc_blocks.ps1
#>

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot '..')).Path
$Work = Join-Path ([IO.Path]::GetTempPath()) "doc-blocks-$PID"
New-Item -ItemType Directory -Path $Work | Out-Null
$script:Failures = 0
$script:Blocks = 0

function Test-CodeBlock([string] $Label, [string] $Markdown) {
    $fence = [regex]'(?ms)^```(?:powershell|pwsh)[ \t]*\r?\n(.*?)^```'
    foreach ($m in $fence.Matches($Markdown)) {
        $script:Blocks++
        $fenceLine = ([regex]::Matches($Markdown.Substring(0, $m.Index), "`n")).Count + 1
        $tokens = $null
        $errors = $null
        [void][System.Management.Automation.Language.Parser]::ParseInput(
            $m.Groups[1].Value, [ref]$tokens, [ref]$errors)
        if ($errors.Count -gt 0) {
            $script:Failures++
            Write-Output "  FAIL  $Label, block at line $fenceLine"
            foreach ($e in $errors) {
                Write-Output "        line $($fenceLine + $e.Extent.StartLineNumber): $($e.Message)"
            }
        }
    }
}

function Get-RenderedReadme([string] $Name, [string[]] $Data) {
    $dest = Join-Path $Work $Name
    $copierArgs = @('copy', '--quiet', '--defaults', '--vcs-ref', 'HEAD',
        '--data-file', (Join-Path $RepoRoot 'profiles/example.yml'))
    foreach ($d in $Data) { $copierArgs += @('--data', $d) }
    $copierArgs += @($RepoRoot, $dest)
    $out = & copier @copierArgs 2>&1 | Out-String
    if ($LASTEXITCODE -ne 0) { throw "copier failed rendering $Name`n$out" }
    [IO.File]::ReadAllText((Join-Path $dest 'README.md'))
}

try {
    $windowsFacing = @(
        'project_name=doc-probe',
        'project_description=doc_blocks fixture',
        'owning_team=@your-org/platform',
        'dotnet_flavor=netframework-legacy',
        'dotnet_toolchain=msbuild',
        'consume_org_packages=true',
        'packaging=nuget',
        'provenance_attestation=true',
        'sbom_attestation=true'
    )

    foreach ($variant in @(
            @{ Name = 'scaffolded'; Data = $windowsFacing + 'scaffold_skeleton=true' },
            @{ Name = 'adopted'; Data = $windowsFacing + 'scaffold_skeleton=false' })) {
        $readme = Get-RenderedReadme $variant.Name $variant.Data
        # Otherwise a renamed answer turns these sections off and the check passes vacuously.
        foreach ($section in '## Restoring internal packages', '## Publishing a release') {
            if (-not $readme.Contains($section)) {
                $script:Failures++
                Write-Output "  FAIL  $($variant.Name): '$section' did not render"
            }
        }
        Test-CodeBlock "generated README ($($variant.Name))" $readme
    }

    Test-CodeBlock 'README.md' ([IO.File]::ReadAllText((Join-Path $RepoRoot 'README.md')))
}
finally {
    Remove-Item -Recurse -Force $Work -ErrorAction SilentlyContinue
}

if ($script:Blocks -eq 0) {
    Write-Output 'no PowerShell blocks found: the fence pattern or the renders are broken'
    exit 1
}
if ($script:Failures -gt 0) {
    Write-Output "`n$($script:Failures) problem(s) across $($script:Blocks) PowerShell block(s)"
    exit 1
}
Write-Output "all $($script:Blocks) PowerShell blocks parse"
# Explicit: Actions' pwsh wrapper exits with $LASTEXITCODE otherwise.
exit 0
