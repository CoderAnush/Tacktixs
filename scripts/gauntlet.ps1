<#
.SYNOPSIS
    Run Tacktixs against anchor engines in a gauntlet and estimate a rating.

.DESCRIPTION
    Uses fastchess to play the engine under test against a set of anchor engines
    with known approximate CCRL ratings. The result is a fastchess rating estimate
    on an Elo scale anchored to those engines — NOT an official CCRL rating.

    Scale: "fastchess Elo estimate, anchored to approximate CCRL 40/15 ratings."

    Time control: 10+0.1 (10 seconds base, 0.1-second increment). This is a
    bullet time control chosen for fast iteration during development. Official
    CCRL ratings use 40/15, so our estimates will differ. The anchors' CCRL
    ratings are used only as reference points, not as the measurement itself.

    Opening book: none (games start from the standard opening position). A book
    will be added in a future ticket when the engine is strong enough for it to
    matter.

.PARAMETER Engine
    Path to the engine binary under test. Defaults to the release build.

.PARAMETER Rounds
    Number of game pairs per anchor. Default 50 (100 games per anchor).

.PARAMETER TimeControl
    Time control string for fastchess. Default "10+0.1".

.EXAMPLE
    .\scripts\gauntlet.ps1
    .\scripts\gauntlet.ps1 -Engine C:\path\to\tacktixs.exe -Rounds 100
#>
param(
    [string]$Engine = "C:\data\tacktixs\target\release\tacktixs.exe",
    [int]$Rounds = 50,
    [string]$TimeControl = "10+0.1"
)

$ErrorActionPreference = "Stop"

$fastchess = "C:\data\tacktixs\tools\fastchess\fastchess-windows-x86-64\fastchess.exe"
$anchorsDir = "C:\data\tacktixs\tools\engines"

# Anchor engines with their approximate CCRL 40/15 ratings.
# These ratings are as listed in the akimbo README (unverified against CCRL itself).
# See docs/anchors.md for sources.
$anchors = @(
    @{ Name = "akimbo-0.7.0"; Exe = "$anchorsDir\akimbo-0.7.0\akimbo-0.7.0-win-avx2.exe"; Rating = 3389 },
    @{ Name = "akimbo-0.8.0"; Exe = "$anchorsDir\akimbo-0.8.0\akimbo-0.8.0-avx2.exe"; Rating = 3438 }
)

# Validate paths
if (-not (Test-Path $Engine)) {
    Write-Error "Engine not found: $Engine. Build with: cargo build --release"
    exit 1
}
if (-not (Test-Path $fastchess)) {
    Write-Error "fastchess not found: $fastchess"
    exit 1
}

Write-Host "=== Tacktixs Gauntlet ==="
Write-Host "Engine:       $Engine"
Write-Host "Time control: $TimeControl"
Write-Host "Rounds:       $Rounds game pairs per anchor"
Write-Host "Scale:        fastchess Elo estimate, anchored to approximate CCRL 40/15 ratings"
Write-Host ""

$outputDir = "C:\data\tacktixs\gauntlet-results"
if (-not (Test-Path $outputDir)) {
    New-Item -ItemType Directory -Path $outputDir -Force | Out-Null
}

$timestamp = Get-Date -Format "yyyy-MM-dd_HH-mm-ss"
$pgnFile = "$outputDir\gauntlet_$timestamp.pgn"

# Build the fastchess command.
# fastchess runs a round-robin or gauntlet automatically.
$anchorArgs = @()
foreach ($a in $anchors) {
    if (-not (Test-Path $a.Exe)) {
        Write-Warning "Anchor not found, skipping: $($a.Name) at $($a.Exe)"
        continue
    }
    $anchorArgs += @("-engine", "cmd=$($a.Exe)", "name=$($a.Name)")
}

if ($anchorArgs.Count -eq 0) {
    Write-Error "No anchor engines found. Place them under $anchorsDir."
    exit 1
}

$args = @(
    "-engine", "cmd=$Engine", "name=Tacktixs",
    $anchorArgs,
    "-each", "tc=$TimeControl", "proto=uci",
    "-rounds", "$Rounds",
    "-repeat",
    "-recover",
    "-pgnout", "file=$pgnFile",
    "-concurrency", "1"
)

# Flatten nested arrays
$flatArgs = @()
foreach ($item in $args) {
    if ($item -is [array]) {
        $flatArgs += $item
    } else {
        $flatArgs += $item
    }
}

Write-Host "Running fastchess..."
Write-Host "$fastchess $($flatArgs -join ' ')"
Write-Host ""

& $fastchess @flatArgs

Write-Host ""
Write-Host "=== Results ==="
Write-Host "PGN saved to: $pgnFile"
Write-Host ""
Write-Host "NOTE: The Elo numbers reported by fastchess are estimates on an internal"
Write-Host "scale anchored to approximate CCRL 40/15 ratings of the anchor engines."
Write-Host "They are NOT official CCRL ratings. The time control ($TimeControl) also"
Write-Host "differs from CCRL's 40/15, so treat these numbers as development guidance"
Write-Host "only. See docs/anchors.md for details."
