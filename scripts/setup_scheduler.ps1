# Windows Task Scheduler / background loop for 30-minute poll cycle
# UDE5014CM CW2 | Protocol v4 | Commit 604c45a
# Polls fire at :10 and :40 past each UTC hour.
#
# USAGE:
#   Run this script as Administrator to register the Task Scheduler job.
#   Or use the background loop mode (runs forever in a PowerShell window).
#
# BACKGROUND LOOP MODE (simpler — run in a dedicated PowerShell window):
#   PowerShell -ExecutionPolicy Bypass -File scripts\setup_scheduler.ps1 -Mode Loop
#
# TASK SCHEDULER MODE (persistent across reboots):
#   PowerShell -ExecutionPolicy Bypass -File scripts\setup_scheduler.ps1 -Mode Register

param (
    [ValidateSet("Loop", "Register")]
    [string]$Mode = "Loop"
)

$ProjectRoot = Split-Path -Parent $PSScriptRoot
$PythonExe   = "python"
$PollScript  = "$ProjectRoot\scripts\run_poll.py"
$LogFile     = "$ProjectRoot\outputs\scheduler.log"
$TaskName    = "UDE5014CM_CW2_PollCycle"

# Ensure log directory exists
New-Item -ItemType Directory -Force "$ProjectRoot\outputs" | Out-Null

# ── Helper: write timestamped log line ───────────────────────────────────────
function Write-Log {
    param([string]$Message)
    $ts = (Get-Date).ToUniversalTime().ToString("yyyy-MM-dd HH:mm:ss UTC")
    $line = "[$ts] $Message"
    Write-Host $line
    Add-Content -Path $LogFile -Value $line
}

Write-Log "=== UDE5014CM CW2 Scheduler Starting ($Mode mode) ==="
Write-Log "Protocol v4 | Commit 604c45a | Approved 2026-11-18 04:48:00 UTC"

if ($Mode -eq "Loop") {
    # ── Infinite loop: fire at :10 and :40 past each UTC hour ─────────────
    Write-Log "Background loop started. Press Ctrl+C to stop."
    while ($true) {
        $now     = [System.DateTime]::UtcNow
        $minute  = $now.Minute
        $second  = $now.Second

        # Calculate seconds until next :10 or :40
        if ($minute -lt 10) {
            $wait = (10 - $minute) * 60 - $second
        } elseif ($minute -lt 40) {
            $wait = (40 - $minute) * 60 - $second
        } else {
            $wait = (70 - $minute) * 60 - $second   # next hour's :10
        }

        Write-Log "Next poll in ${wait}s (at :10 or :40 UTC)…"
        Start-Sleep -Seconds $wait

        $fireTime = [System.DateTime]::UtcNow
        Write-Log "FIRING poll cycle at $($fireTime.ToString('HH:mm:ss')) UTC"

        try {
            $result = & $PythonExe -c @"
import sys, os
sys.path.insert(0, r'$ProjectRoot')
os.chdir(r'$ProjectRoot')
from app.collector import run_poll_cycle
run_poll_cycle()
print('Poll cycle OK')
"@
            Write-Log "Poll result: $result"
        } catch {
            Write-Log "ERROR in poll cycle: $_"
        }
    }

} elseif ($Mode -eq "Register") {
    # ── Register boot-resilient Task Scheduler tasks (run WITHOUT user login) ─
    Write-Log "Registering Windows Task Scheduler tasks (ServiceAccount / lock-screen-safe)…"

    $pythonExe = "C:\Python315\python.exe"
    if (-not (Test-Path $pythonExe)) {
        $pythonExe = (Get-Command python).Source
    }

    $principal = New-ScheduledTaskPrincipal `
        -UserId "NT AUTHORITY\SYSTEM" `
        -LogonType ServiceAccount `
        -RunLevel Highest

    $actionPoll = New-ScheduledTaskAction `
        -Execute $pythonExe `
        -Argument "`"$ProjectRoot\scripts\run_poll.py`"" `
        -WorkingDirectory $ProjectRoot

    $actionBoot = New-ScheduledTaskAction `
        -Execute $pythonExe `
        -Argument "`"$ProjectRoot\scripts\run_poll.py`" --wait-boot" `
        -WorkingDirectory $ProjectRoot

    # :10 trigger (repeating every hour for 365 days)
    $trigger10 = New-ScheduledTaskTrigger -Once -At "00:10" -RepetitionInterval (New-TimeSpan -Hours 1) -RepetitionDuration (New-TimeSpan -Days 365)

    # :40 trigger (repeating every hour for 365 days)
    $trigger40 = New-ScheduledTaskTrigger -Once -At "00:40" -RepetitionInterval (New-TimeSpan -Hours 1) -RepetitionDuration (New-TimeSpan -Days 365)

    # AtStartup trigger (waits 60s then polls with up to 6m wait for Oracle)
    $triggerBoot = New-ScheduledTaskTrigger -AtStartup
    $triggerBoot.Delay = "PT60S"

    $settings = New-ScheduledTaskSettingsSet `
        -AllowStartIfOnBatteries `
        -DontStopIfGoingOnBatteries `
        -StartWhenAvailable `
        -ExecutionTimeLimit ([System.TimeSpan]::FromMinutes(20)) `
        -RestartCount 3 `
        -RestartInterval ([System.TimeSpan]::FromMinutes(1))

    Register-ScheduledTask `
        -TaskName  "$TaskName`_10" `
        -Principal $principal `
        -Action    $actionPoll `
        -Trigger   $trigger10 `
        -Settings  $settings `
        -Force | Out-Null

    Register-ScheduledTask `
        -TaskName  "$TaskName`_40" `
        -Principal $principal `
        -Action    $actionPoll `
        -Trigger   $trigger40 `
        -Settings  $settings `
        -Force | Out-Null

    Register-ScheduledTask `
        -TaskName  "UDE5014CM_CW2_AtBoot" `
        -Principal $principal `
        -Action    $actionBoot `
        -Trigger   $triggerBoot `
        -Settings  $settings `
        -Force | Out-Null

    Write-Log "Tasks registered (SYSTEM / ServiceAccount): ${TaskName}_10, ${TaskName}_40, UDE5014CM_CW2_AtBoot"
    Write-Log "They run at boot and at :10/:40 UTC even at the Windows lock screen."
}

Write-Log "=== Scheduler script finished ==="
