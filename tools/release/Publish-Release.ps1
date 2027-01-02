# Last step of a release, run by the owner. By default it only verifies and prints the plan.
# -CreateDraft uploads an unpublished GitHub draft. Making it public stays a manual decision on GitHub.
#Requires -Version 7.0
[CmdletBinding()]
param([Parameter(Mandatory)][string]$Folder, [switch]$CreateDraft)
$ErrorActionPreference = 'Stop'
$Python = (Get-Command python -CommandType Application | Select-Object -First 1).Source
$Report = & $Python -X utf8 (Join-Path $PSScriptRoot 'verify_release.py') $Folder
if ($LASTEXITCODE) { throw 'Only a signed and verified official release can be published.' }
$Release = $Report | ConvertFrom-Json
if (-not $Release.approved -or $Release.purpose -ne 'official') { throw 'This folder is not an approved official release.' }
git -C $PSScriptRoot fetch --quiet origin main
if ($LASTEXITCODE) { throw 'Cannot refresh origin/main' }
git -C $PSScriptRoot merge-base --is-ancestor $Release.commit origin/main
if ($LASTEXITCODE) { throw "Commit $($Release.commit) is not on origin/main" }
$Files = @(Get-ChildItem $Folder -File | Select-Object -ExpandProperty FullName)
$Arguments = @('release', 'create', "v$($Release.version)", '--repo', 'GammaHH/Dune-Agent-Hooks', '--draft', '--target', $Release.commit,
    '--title', "Dune $($Release.version)", '--notes-file', (Join-Path $Folder 'RELEASE-NOTES.md'))
if ($Release.version -like '*-rc.*') { $Arguments += '--prerelease' }
Write-Output "Signer: $($Release.signer)`nCommit: $($Release.commit)`nAssets:"
$Files | ForEach-Object { Write-Output "  $(Split-Path $_ -Leaf)" }
if (-not $CreateDraft) { Write-Output 'DRY RUN. Nothing was uploaded.'; return }
& gh @Arguments @Files
if ($LASTEXITCODE) { throw 'The draft was not created completely. Inspect it on GitHub before retrying.' }
