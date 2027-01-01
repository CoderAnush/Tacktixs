<#
.SYNOPSIS
    Starts one of the three pre-registered Human Mode acceptance runs (ticket #24) in the frozen worktree, appending to its log.

.DESCRIPTION
    primary       24,000 pairs, advice taken 0.5             (docs/preregistration-human-mode.md)
    advice-0.25   first 1,500 pairs per band, advice taken 0.25    (sensitivity)
    advice-0.75   first 1,500 pairs per band, advice taken 0.75    (sensitivity)
    run_match resumes from <out>\results.jsonl with the same seeds, so starting a run again is always safe. It writes
    summary.json only when every pair is done; that file, not the exit marker, says a run is finished.
    The exit marker (acceptance-<name>-exit.txt) records "EXIT <code> <time>" so a crash is visible as a non-zero code.
#>
param(
    [Parameter(Mandatory)][ValidateSet("primary", "advice-0.25", "advice-0.75")][string]$Name,
    [int]$Workers = 0
)
$data = "C:\data\tacktixs"
$hm = "$data\humanmode"
$common = @(
    "--referee", "$data\referee\r96x6\model.pt", "--opponent", "$data\opponent\full-64x8-stage2\model.pt",
    "--positions", "$data\data\referee\referee", "--engine", "$data\target\release\tacktixs.exe",
    "--net", "$data\nets\big512\net1.nnue", "--arm", "recommend", "--baseline", "engine:6",
    "--bands", "1100", "1500", "1900", "--pairs-per-band", "8000", "--seed", "2026")
if ($Name -eq "primary") {
    $w = if ($Workers) { $Workers } else { 6 }
    $extra = @("--workers", $w, "--advice-taken", "0.5")
} else {
    $w = if ($Workers) { $Workers } else { 3 }
    $extra = @("--workers", $w, "--limit-per-band", "1500", "--advice-taken", $Name.Substring(7))
}
Remove-Item "$hm\acceptance-$Name-exit.txt" -ErrorAction SilentlyContinue
Set-Location "$data\acceptance-worktree\tools\humanmode"
& "$data\venv\Scripts\python.exe" run_match.py "$hm\acceptance\$Name" @common @extra *>> "$hm\acceptance-$Name.log"
"EXIT $LASTEXITCODE $(Get-Date -Format s)" | Out-File "$hm\acceptance-$Name-exit.txt"
