# city — Phantom Apex OS front door (PowerShell, Kaream's terminal).
# Usage: city status | left | right | ghost | workspace | delta | ticket ...
$cli = if ($env:APEX_CITY_DIR) { Join-Path $env:APEX_CITY_DIR "apex_cli.py" }
       else { Join-Path $PSScriptRoot "..\..\apex_cli.py" }
python3 $cli @args
exit $LASTEXITCODE
