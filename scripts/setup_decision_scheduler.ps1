# Register the four remaining daily TEST decision runs.
# Local task time 21:15 in Asia/Tashkent is 16:15 UTC.
# Runs as SYSTEM, using the repository's Python CLI and working directory.
$ErrorActionPreference = 'Stop'
$ProjectRoot = Split-Path -Parent $PSScriptRoot
$PythonExe = 'C:\Python315\python.exe'
if (-not (Test-Path -LiteralPath $PythonExe)) {
    $PythonExe = (Get-Command python).Source
}

$taskName = 'UDE5014CM_CW2_DecisionJob'
$action = New-ScheduledTaskAction `
    -Execute $PythonExe `
    -Argument "`"$ProjectRoot\app\cli.py`" decision-tomorrow" `
    -WorkingDirectory $ProjectRoot
$principal = New-ScheduledTaskPrincipal `
    -UserId 'NT AUTHORITY\SYSTEM' `
    -LogonType ServiceAccount `
    -RunLevel Highest
$settings = New-ScheduledTaskSettingsSet `
    -AllowStartIfOnBatteries `
    -DontStopIfGoingOnBatteries `
    -StartWhenAvailable `
    -ExecutionTimeLimit ([TimeSpan]::FromMinutes(20)) `
    -RestartCount 2 `
    -RestartInterval ([TimeSpan]::FromMinutes(1))

$dates = @('2026-12-06', '2026-12-07', '2026-12-08', '2026-12-09')
$triggers = foreach ($day in $dates) {
    New-ScheduledTaskTrigger -Once -At ([datetime]::ParseExact("$day 21:15", 'yyyy-MM-dd HH:mm', $null))
}
Register-ScheduledTask -TaskName $taskName -Action $action -Trigger $triggers `
    -Principal $principal -Settings $settings -Force | Out-Null
Write-Output "Registered $taskName for 21:15 local (16:15 UTC) on Dec 6 through Dec 9, 2026."
