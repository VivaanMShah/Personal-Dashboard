# Run once from the project folder in PowerShell:
#   powershell -ExecutionPolicy Bypass -File scripts\setup.ps1
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

Write-Host "1/4 Python venv + packages"
if (-not (Test-Path ".venv")) { py -3.13 -m venv .venv 2>$null; if (-not $?) { python -m venv .venv } }
& .venv\Scripts\python.exe -m pip install --upgrade pip -q
& .venv\Scripts\python.exe -m pip install -r requirements.txt -q

Write-Host "2/4 config.toml"
if (-not (Test-Path "config.toml")) { Copy-Item config.example.toml config.toml; Write-Host "   created config.toml" }
New-Item -ItemType Directory -Force secrets, data | Out-Null

Write-Host "3/4 add 'dash' to your PATH"
$userPath = [Environment]::GetEnvironmentVariable("Path", "User")
if ($userPath -notlike "*$Root*") {
  [Environment]::SetEnvironmentVariable("Path", "$userPath;$Root", "User")
  Write-Host "   added. Open a new terminal (and reconnect SSH) for it to work."
}

Write-Host "4/4 start dashboard server at logon (hidden, restarts if it crashes)"
$action  = New-ScheduledTaskAction -Execute "$Root\.venv\Scripts\pythonw.exe" -Argument "`"$Root\dash.py`" serve" -WorkingDirectory $Root
$trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
  -RestartCount 5 -RestartInterval (New-TimeSpan -Minutes 1) -ExecutionTimeLimit ([TimeSpan]::Zero)
Register-ScheduledTask -TaskName "VivaanDashboard" -Action $action -Trigger $trigger -Settings $settings -Force | Out-Null
Start-ScheduledTask -TaskName "VivaanDashboard"

Write-Host "`nDone. Open http://127.0.0.1:8787 on this PC."
Write-Host "Next: open http://127.0.0.1:8787 and fill in Settings. For Gmail, run 'dash auth google' here on the PC."
