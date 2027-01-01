<#
.SYNOPSIS
    Restarts an acceptance run (ticket #24) that has died, at most 3 times in 24 hours per run, and removes its own scheduled
    task once all three runs are finished. Meant to run every 15 minutes as the task "TacktixsAcceptanceWatchdog".

.DESCRIPTION
    A run is FINISHED when <out>\summary.json exists, ALIVE when a run_match process (or its launcher) names its folder, and
    otherwise DEAD. Starting a dead run again is safe (it resumes with the same seeds), but the restart costs about 100
    minutes of position sampling, so a run that keeps dying is left alone after 3 restarts and the reason is logged.
    Every decision goes to C:\data\tacktixs\humanmode\watchdog.log; the restart times are kept in watchdog-state.json.
#>
param([switch]$DryRun)
$hm = "C:\data\tacktixs\humanmode"
$runs = "primary", "advice-0.25", "advice-0.75"
$maxRestarts = 3
$launcher = Join-Path $PSScriptRoot "acceptance-run.ps1"
$logFile = "$hm\watchdog.log"
$stateFile = "$hm\watchdog-state.json"
function Write-Log([string]$text) { "$(Get-Date -Format s)  $text" | Add-Content $logFile }

$state = @{}
if (Test-Path $stateFile) { (Get-Content $stateFile -Raw | ConvertFrom-Json).PSObject.Properties | ForEach-Object { $state[$_.Name] = @($_.Value) } }
$processes = @(Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -match "run_match|acceptance-run" })
$finished = 0
foreach ($name in $runs) {
    if (Test-Path "$hm\acceptance\$name\summary.json") { $finished++; continue }
    $folder = [regex]::Escape("acceptance\$name")
    $alive = $processes | Where-Object { $_.CommandLine -match $folder -or $_.CommandLine -match "acceptance-run.*-Name $([regex]::Escape($name))(\s|$)" }
    if ($alive) { continue }
    $recent = @($state[$name] | Where-Object { $_ -and ([datetime]$_) -gt (Get-Date).AddHours(-24) })
    $exit = if (Test-Path "$hm\acceptance-$name-exit.txt") { (Get-Content "$hm\acceptance-$name-exit.txt" -Raw).Trim() } else { "no exit marker" }
    if ($recent.Count -ge $maxRestarts) {
        Write-Log "$name is dead ($exit) and was restarted $($recent.Count) times in 24 h: leaving it for a person to look at the log"
        continue
    }
    Write-Log "$name is dead ($exit): restarting (restart $($recent.Count + 1) of $maxRestarts in 24 h)$(if ($DryRun) { ' [dry run]' })"
    if ($DryRun) { continue }
    $line = "powershell.exe -NoProfile -ExecutionPolicy Bypass -File `"$launcher`" -Name $name"
    $made = Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{ CommandLine = $line }
    if ($made.ReturnValue -ne 0) { Write-Log "${name}: could not start (Win32_Process.Create returned $($made.ReturnValue))"; continue }
    $state[$name] = @($recent) + (Get-Date -Format s)
}
if (-not $DryRun) { $state | ConvertTo-Json | Set-Content $stateFile }
if ($finished -eq $runs.Count -and -not $DryRun) {
    Write-Log "all three runs are finished: removing the scheduled task"
    Unregister-ScheduledTask -TaskName "TacktixsAcceptanceWatchdog" -Confirm:$false -ErrorAction SilentlyContinue
}
