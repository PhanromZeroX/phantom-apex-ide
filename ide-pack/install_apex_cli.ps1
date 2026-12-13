# Install the `city` command for PowerShell terminals
# (VS Code / Codespaces / Render code-server). Idempotent.
$ErrorActionPreference = "Stop"
$here = $PSScriptRoot
$cityDir = (Resolve-Path (Join-Path $here "..")).Path
$binDir = Join-Path $HOME ".local/bin"
New-Item -ItemType Directory -Force -Path $binDir | Out-Null
Copy-Item (Join-Path $here "bin/city.ps1") (Join-Path $binDir "city.ps1") -Force
$env:APEX_CITY_DIR = $cityDir
[Environment]::SetEnvironmentVariable("APEX_CITY_DIR", $cityDir, "User")
Write-Host "city installed -> $binDir/city.ps1 (APEX_CITY_DIR=$cityDir)"
Write-Host "Open a new PowerShell terminal, then run: city status"
& (Join-Path $binDir "city.ps1") --no-color status | Select-Object -First 5
