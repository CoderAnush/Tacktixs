<#
.SYNOPSIS
    One-screen status of the three pre-registered Human Mode acceptance runs (ticket #24).

.DESCRIPTION
    FINISHED  summary.json exists (run_match writes it only after every pair is done)
    RUNNING   a run_match process (or its launcher) names the run's folder
    WAITING   an advice run before the primary has finished (they run one at a time; see the watchdog)
    DEAD      neither: the last exit line and error below say why; scripts\acceptance-watchdog.ps1 restarts it
    Pairs done = lines of results.jsonl. The logs are UTF-16. The watchdog's decisions are in watchdog.log.
#>
param([string]$Dir = "C:\data\tacktixs\humanmode")
$targets = [ordered]@{ "primary" = 24000; "advice-0.25" = 4500; "advice-0.75" = 4500 }
$processes = @(Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -match "run_match|acceptance-run" })
foreach ($name in $targets.Keys) {
    $folder = "$Dir\acceptance\$name"
    $alive = @($processes | Where-Object { $_.CommandLine -match [regex]::Escape("acceptance\$name") -or $_.CommandLine -match "acceptance-run.*-Name $([regex]::Escape($name))(\s|$)" })
    $state = if (Test-Path "$folder\summary.json") { "FINISHED" } elseif ($alive.Count) { "RUNNING" } elseif ($name -ne "primary" -and -not (Test-Path "$Dir\acceptance\primary\summary.json")) { "WAITING" } else { "DEAD" }
    $done = if (Test-Path "$folder\results.jsonl") { (Get-Content "$folder\results.jsonl" | Measure-Object -Line).Lines } else { 0 }
    $written = if (Test-Path "$folder\results.jsonl") { "{0:N0} min ago" -f ((Get-Date) - (Get-Item "$folder\results.jsonl").LastWriteTime).TotalMinutes } else { "never" }
    "{0,-12} {1,-9} {2,6} of {3,-6} pairs ({4:P1}), last result {5}" -f $name, $state, $done, $targets[$name], ($done / $targets[$name]), $written
    $log = "$Dir\acceptance-$name.log"
    if ($state -eq "DEAD" -and (Test-Path $log)) {
        $exit = if (Test-Path "$Dir\acceptance-$name-exit.txt") { (Get-Content "$Dir\acceptance-$name-exit.txt" -Raw).Trim() } else { "no exit marker" }
        $lastError = Get-Content $log -Encoding Unicode -Tail 60 | Where-Object { $_ -match "^\w*(Error|Exception)\b" } | Select-Object -Last 1
        "             last exit: $exit; last error: $lastError"
    }
}
if (Test-Path "$Dir\watchdog.log") { "watchdog.log (last 3):"; Get-Content "$Dir\watchdog.log" -Tail 3 | ForEach-Object { "  $_" } }
$task = Get-ScheduledTask -TaskName "TacktixsAcceptanceWatchdog" -ErrorAction SilentlyContinue
"watchdog task:   " + $(if ($task) { "$($task.State) (every 15 min)" } else { "not installed" })
