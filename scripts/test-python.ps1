<#
.SYNOPSIS
    Runs every Python test file of the chosen suites and prints one line per file. Exit code 1 if any file fails.

.EXAMPLE
    powershell -File scripts\test-python.ps1                              # board, frontend, humanmode (needs torch)
    powershell -File scripts\test-python.ps1 -Suites board,frontend       # what CI runs
    powershell -File scripts\test-python.ps1 -Python C:\data\tacktixs\venv\Scripts\python.exe

    Each test file is run from its own folder, as `python test_x.py`, because the tests import their neighbours by name.
    Tests use python-chess as an independent oracle (GPL: tests only, never shipped).
#>
param(
    [string[]]$Suites = @("board", "frontend", "humanmode"),
    [string]$Python = "python"
)
$ErrorActionPreference = "Continue"
$root = Split-Path -Parent $PSScriptRoot
$failed = @()
$total = 0
foreach ($suite in $Suites) {
    $dir = Join-Path $root "tools\$suite"
    Push-Location $dir
    try {
        foreach ($file in Get-ChildItem -Filter "test_*.py" | Sort-Object Name) {
            $watch = [Diagnostics.Stopwatch]::StartNew()
            $output = (& $Python $file.Name 2>&1 | ForEach-Object { "$_" }) -join "`n"
            $code = $LASTEXITCODE
            $ran = [regex]::Match($output, "Ran (\d+) tests? in")
            $count = if ($ran.Success) { [int]$ran.Groups[1].Value } else { 0 }
            $total += $count
            $verdict = if ($code -eq 0) { "OK" } else { "FAILED" }
            "{0,-9} {1,-28} {2,4} tests  {3,6:N1}s  {4}" -f $suite, $file.Name, $count, $watch.Elapsed.TotalSeconds, $verdict
            if ($code -ne 0) {
                $failed += "$suite/$($file.Name)"
                ($output -split "`n" | Where-Object { $_ -match "^(FAIL|ERROR):|Error|Traceback" } | Select-Object -First 12) | ForEach-Object { "    $_" }
            }
        }
    } finally { Pop-Location }
}
"{0} tests in {1} suites; {2} file(s) failed" -f $total, $Suites.Count, $failed.Count
if ($failed.Count) { $failed | ForEach-Object { "  failed: $_" }; exit 1 }
