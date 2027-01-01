<#
.SYNOPSIS
    One-screen status of the pre-registered Human Mode acceptance run (ticket #24): alive, dead or finished, and how far.

.DESCRIPTION
    RUNNING   a run_match process exists
    FINISHED  the exit marker exists (acceptance-primary-exit.txt)
    DEAD      neither: it was killed; relaunch C:\data\tacktixs\humanmode\acceptance_primary.ps1 (it resumes from results.jsonl,
              after about 100 minutes of re-sampling positions)
    The progress count is the lines of results.jsonl (one per pair). The log is UTF-16.
#>
param(
    [string]$Dir = "C:\data\tacktixs\humanmode",
    [int]$Target = 24000
)
$results = Join-Path $Dir "acceptance\primary\results.jsonl"
$log = Join-Path $Dir "acceptance-primary.log"
$marker = Join-Path $Dir "acceptance-primary-exit.txt"

$procs = @(Get-CimInstance Win32_Process | Where-Object { $_.Name -match "python" -and $_.CommandLine -match "run_match" })
$waiter = @(Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -match "acceptance_secondary" })
$state = if (Test-Path $marker) { "FINISHED" } elseif ($procs.Count) { "RUNNING" } else { "DEAD" }

$done = if (Test-Path $results) { (Get-Content $results | Measure-Object -Line).Lines } else { 0 }
"state:            $state"
"pairs done:       $done of $Target ({0:P1})" -f ($done / $Target)
if (Test-Path $results) { "results.jsonl:    last written {0:N0} min ago" -f ((Get-Date) - (Get-Item $results).LastWriteTime).TotalMinutes }
$last = if (Test-Path $log) { Get-Content $log -Encoding Unicode -Tail 40 | Where-Object { $_ -match "^\d+/\d+ pairs \((\d+)s\)" } | Select-Object -Last 1 } else { $null }
if ($last) {
    $m = [regex]::Match($last, "^(\d+)/\d+ pairs \((\d+)s\)")
    $rate = [double]$m.Groups[1].Value / [double]$m.Groups[2].Value
    "last log line:    $last   (log written {0:N0} min ago)" -f ((Get-Date) - (Get-Item $log).LastWriteTime).TotalMinutes
    if ($state -ne "FINISHED" -and $rate -gt 0) { "rough time left:  {0:N1} h at {1:N2} pairs/s (first-run rate)" -f (($Target - $done) / $rate / 3600), $rate }
}
"run_match procs:  $($procs.Count)    secondary waiter: $($waiter.Count)"
if ($state -eq "DEAD") { "-> relaunch: Invoke-CimMethod -ClassName Win32_Process -MethodName Create -Arguments @{ CommandLine = 'powershell.exe -NoProfile -ExecutionPolicy Bypass -File $Dir\acceptance_primary.ps1' }" }
