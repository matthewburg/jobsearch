# Opens the job report (http://127.0.0.1:8765), starting its server if needed.
#
#   powershell -ExecutionPolicy Bypass -File job-finder\report.ps1            # start if needed + open the browser
#   powershell -ExecutionPolicy Bypass -File job-finder\report.ps1 -Restart   # stop, start fresh (after a code change)
#   powershell -ExecutionPolicy Bypass -File job-finder\report.ps1 -Stop      # stop the server
#   powershell -ExecutionPolicy Bypass -File job-finder\report.ps1 -Watch     # keep it running: a scheduled task
#                                                                             # checks at logon and every 10 minutes
#   powershell -ExecutionPolicy Bypass -File job-finder\report.ps1 -Unwatch   # remove that task
#
# The server runs in the background with no window (pythonw), so you can close
# this terminal, and it doesn't depend on Claude being open. Without -Watch it
# keeps running until you log off, restart, or use -Stop.
# Only the report page needs it: the collector, the daily review, and the MCP
# tools all work without it.
# Run -Watch and -Unwatch yourself (not through Claude): they change Task Scheduler.
# Mac/Linux: python3 -I job-finder/app/server.py, then open the URL.

param([switch]$Stop, [switch]$Restart, [switch]$NoBrowser, [switch]$Watch, [switch]$Unwatch)

$Url = "http://127.0.0.1:8765"
$Server = Join-Path $PSScriptRoot "app\server.py"
$TaskName = "Job Report Server"

function Test-Report {
    try { Invoke-WebRequest -UseBasicParsing -TimeoutSec 2 "$Url/api/runs" | Out-Null; return $true }
    catch { return $false }
}

function Get-ReportServer {
    # Any python started on app\server.py or app/server.py, however it was launched.
    Get-CimInstance Win32_Process -Filter "Name like 'python%'" |
        Where-Object { $_.CommandLine -match 'job-finder[\\/]+app[\\/]+server\.py|app[\\/]+server\.py' }
}

function Stop-Report {
    $running = @(Get-ReportServer)
    $running | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }
    # Something else still holding the port (a copy started another way): name it rather than guess.
    $holder = Get-NetTCPConnection -LocalPort 8765 -State Listen -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($holder) {
        Write-Host "Port 8765 is still held by process $($holder.OwningProcess). End it in Task Manager (Details tab), then run this again."
        return -1
    }
    return $running.Count   # how many were stopped; -1 means the port is still taken
}

if ($Unwatch) {
    Unregister-ScheduledTask -TaskName $TaskName -Confirm:$false
    Write-Output "Removed '$TaskName'. The server keeps running until you stop it or log off."
    return
}

if ($Watch) {
    $Action = New-ScheduledTaskAction -Execute "powershell.exe" `
        -Argument "-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File `"$PSCommandPath`" -NoBrowser" `
        -WorkingDirectory $PSScriptRoot
    $Triggers = @(
        (New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME),
        (New-ScheduledTaskTrigger -Once -At (Get-Date) -RepetitionInterval (New-TimeSpan -Minutes 10))
    )
    $Settings = New-ScheduledTaskSettingsSet -StartWhenAvailable -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
        -ExecutionTimeLimit (New-TimeSpan -Minutes 2) -MultipleInstances IgnoreNew
    Register-ScheduledTask -TaskName $TaskName -Action $Action -Trigger $Triggers -Settings $Settings `
        -Description "Job finder: starts the local report page (127.0.0.1:8765) if it isn't running." -Force | Out-Null
    Write-Output "Registered '$TaskName': checks at logon and every 10 minutes, and starts the report server if it's down."
    $NoBrowser = $true
}

if ($Stop) {
    $n = Stop-Report
    if ($n -lt 0) { exit 1 }
    Write-Output ($(if ($n) { "Stopped the report server." } else { "The report server isn't running." }))
    if (Get-ScheduledTask -TaskName $TaskName -ErrorAction SilentlyContinue) {
        Write-Output "Note: '$TaskName' will start it again within 10 minutes. Use -Unwatch to stop that."
    }
    return
}

if ($Restart) {
    if ((Stop-Report) -lt 0) { exit 1 }
    Start-Sleep -Milliseconds 500
}

if (-not (Test-Report)) {
    $Pythonw = (Get-Command pythonw -ErrorAction SilentlyContinue).Source
    if (-not $Pythonw) { Write-Error "pythonw not found. Install Python 3.10+ from python.org and try again."; exit 1 }
    Start-Process -FilePath $Pythonw -ArgumentList "-I", "`"$Server`"" -WindowStyle Hidden
    foreach ($i in 1..20) {
        Start-Sleep -Milliseconds 250
        if (Test-Report) { break }
    }
    if (-not (Test-Report)) {
        Write-Error "The report server didn't start. Check today's log in job-finder\state\logs."
        exit 1
    }
    Write-Output "Started the report server."
}

Write-Output "Job report: $Url"
if (-not $NoBrowser) { Start-Process $Url }
