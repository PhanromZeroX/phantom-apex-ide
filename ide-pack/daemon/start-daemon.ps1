# Start Apex daemon in background (PowerShell)
Set-Location (Join-Path $PSScriptRoot "..\..")
Start-Process python3 -ArgumentList "level6/city/apex_daemon.py" -WindowStyle Hidden
Write-Host "apex daemon starting - Invoke-RestMethod http://localhost:8765/health"
