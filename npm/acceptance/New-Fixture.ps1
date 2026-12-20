<#
.SYNOPSIS
  Builds a DISPOSABLE fixture for the manual Windows approval acceptance. Touches nothing outside
  its own folder: synthetic agent homes, synthetic Dune home, synthetic git project. Approves nothing.
.PARAMETER Root   Folder to create (must not exist). Default: a new folder under $env:TEMP.
.PARAMETER Package Path to the .tgz under test.
#>
param([string]$Root = (Join-Path $env:TEMP ("dune-accept-" + [guid]::NewGuid().ToString('N').Substring(0, 8))),
      [Parameter(Mandatory)][string]$Package)
$ErrorActionPreference = 'Stop'
if ($Root.Contains("'") -or ![IO.Path]::IsPathFullyQualified($Root)) { throw 'Use an absolute fixture path without single quotes' }
if (Test-Path -LiteralPath $Root) { throw "Refusing to reuse $Root" }
if (-not (Test-Path -LiteralPath $Package)) { throw "Package not found: $Package" }
$Package = (Resolve-Path -LiteralPath $Package).Path
$record = Get-Content -LiteralPath (Join-Path (Split-Path (Split-Path $Package)) 'identity.json') -Raw | ConvertFrom-Json
if ($record.tarball -ne (Get-FileHash -LiteralPath $Package).Hash) { throw 'Unexpected tarball digest' }
$dirs = 'home', 'dune home', 'prefix', 'cache', 'proj 專案' | ForEach-Object { New-Item -ItemType Directory (Join-Path $Root $_) -Force }
$home_, $dune, $prefix, $cache, $proj = $dirs.FullName
$env_ = @"
`$env:USERPROFILE = '$home_'; `$env:HOME = '$home_'
`$env:CLAUDE_CONFIG_DIR = '$home_\.claude'; `$env:CODEX_HOME = '$home_\.codex'
`$env:npm_config_cache = '$cache'; `$env:npm_config_userconfig = '$Root\npmrc'; `$env:npm_config_prefix = '$prefix'
`$env:PATH = '$prefix;' + `$env:PATH
Remove-Item Env:DUNE_PYTHON -ErrorAction SilentlyContinue
"@
Set-Content -Path (Join-Path $Root 'enter.ps1') -Value $env_ -Encoding utf8
. (Join-Path $Root 'enter.ps1')
function Invoke-FixtureCommand($Program, [string[]]$Arguments) {
    $file = (Get-Command $Program -CommandType Application | Select-Object -First 1).Source
    $code = $null
    $done = $false
    $global:LASTEXITCODE = $null
    & $file @Arguments
    $done = $?
    $code = $global:LASTEXITCODE
    if (!$done -or $code -ne 0) { throw "$Program failed ($code)" }
}
$npm = Join-Path (Split-Path (Get-Command node.exe).Source) 'node_modules/npm/bin/npm-cli.js'
Invoke-FixtureCommand node.exe @($npm,'install','-g','--prefix',$prefix,$Package)
if (!(Test-Path -LiteralPath "$prefix\dune.ps1")) { throw 'Missing shim' }
Push-Location $proj
try {
    Invoke-FixtureCommand git.exe @('init','-q')
    "x = 1" | Set-Content a.py -Encoding utf8
    Invoke-FixtureCommand git.exe @('add','a.py')
    Invoke-FixtureCommand git.exe @('-c','user.email=t@example.invalid','-c','user.name=t','commit','-qm','init')
} finally { Pop-Location }
@"
Fixture ready: $Root
1. In a NEW PowerShell 7 terminal:   . '$Root\enter.ps1'; Set-Location '$proj'
2. dune install --agent claude --global --home '$dune'
3. dune init --write --home '$dune'
4. dune approve --agent claude --home '$dune'          # type: approve   (then Enter)
See acceptance/manual-windows.md for the full checklist and expected results.
Close the disposable terminal after recording results.
"@
