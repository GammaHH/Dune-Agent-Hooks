# Downloads the locked Python runtime and Inno Setup packages. A wrong digest stops the build.
#Requires -Version 7.0
param([Parameter(Mandatory)][string]$Out)
$ErrorActionPreference = 'Stop'
$Lock = Get-Content (Join-Path $PSScriptRoot '../windows/toolchain.lock.json') -Raw | ConvertFrom-Json
New-Item -ItemType Directory $Out -Force | Out-Null
foreach ($Name in 'python', 'innosetup') {
    $File = Join-Path $Out "$Name.nupkg"
    Invoke-WebRequest $Lock.$Name.url -OutFile $File -TimeoutSec 180
    if ((Get-FileHash $File -Algorithm SHA256).Hash -ne $Lock.$Name.sha256) { throw "Unexpected digest for $Name" }
}
