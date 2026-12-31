<#
.SYNOPSIS
    Samples the memory of a running Analysis board: the server process and every process it starts (the engine).

.DESCRIPTION
    Every 0.4 s, sums the working set (the RAM a process holds now; pages shared between processes count in each, so it
    slightly over-counts) over the whole process tree under -ServerPid, and reads the server process's own peak working
    set, which Windows records itself, so a spike between two samples is not missed. Each CSV line also carries the last
    line of -MarkFile, a phase label you append to by hand ("page-open", "analyse", ...), so a peak can be read per
    phase. (A private-bytes column was tried and dropped: the figure Windows reports for it through CIM was unreliable
    once the model was loaded.) See docs/memory-measurement.md.

.EXAMPLE
    .\measure_memory.ps1 -ServerPid 1234 -Seconds 180 -Out mem.csv -MarkFile marks.txt
#>
param([Parameter(Mandatory)][int]$ServerPid, [int]$Seconds = 120, [string]$Out = "memory.csv", [string]$MarkFile = "marks.txt")
$ErrorActionPreference = "Stop"
"unix_s,phase,processes,working_set_mb,server_peak_working_set_mb" | Set-Content $Out -Encoding ascii
$end = (Get-Date).AddSeconds($Seconds)
while ((Get-Date) -lt $end) {
    $all = Get-CimInstance Win32_Process -Property ProcessId, ParentProcessId, WorkingSetSize
    $byParent = $all | Group-Object ParentProcessId -AsHashTable -AsString
    $tree = [System.Collections.Generic.List[object]]::new()
    $queue = [System.Collections.Generic.Queue[int]]::new(); $queue.Enqueue($ServerPid)
    $seen = @{}
    while ($queue.Count) {
        $id = $queue.Dequeue(); if ($seen[$id]) { continue }; $seen[$id] = $true
        $self = $all | Where-Object ProcessId -eq $id; if ($self) { $tree.Add($self) }
        if ($byParent.ContainsKey("$id")) { $byParent["$id"] | ForEach-Object { $queue.Enqueue([int]$_.ProcessId) } }
    }
    $phase = if (Test-Path $MarkFile) { (Get-Content $MarkFile -Tail 1) } else { "" }
    $ws = ($tree | Measure-Object WorkingSetSize -Sum).Sum / 1MB
    $peak = (Get-Process -Id $ServerPid -ErrorAction SilentlyContinue).PeakWorkingSet64 / 1MB
    "{0},{1},{2},{3:N0},{4:N0}" -f [DateTimeOffset]::UtcNow.ToUnixTimeSeconds(), $phase, $tree.Count, $ws, $peak | Add-Content $Out -Encoding ascii
    Start-Sleep -Milliseconds 400
}
