<#
.SYNOPSIS
    Run an SPRT test comparing two engine builds using fastchess.

.DESCRIPTION
    Sequential Probability Ratio Test (SPRT) to determine whether a new engine
    build is stronger than the old one. Uses fastchess's built-in SPRT support.

    Default hypothesis: H1 = the new build is at least 5 Elo stronger.
    Default bounds: Elo0=0, Elo1=5, alpha=0.05, beta=0.05.

    The test runs until fastchess reports accept (H1: new is stronger),
    reject (H0: new is not stronger), or the maximum number of games is
    reached (inconclusive).

    Time control: 10+0.1 (10 seconds base, 0.1-second increment), matching
    the gauntlet script. See docs/anchors.md for rationale.

.PARAMETER NewEngine
    Path to the new engine binary. Required.

.PARAMETER OldEngine
    Path to the old (baseline) engine binary. Required.

.PARAMETER Elo0
    Null hypothesis Elo difference. Default 0.

.PARAMETER Elo1
    Alternative hypothesis Elo difference. Default 5.

.PARAMETER Alpha
    False positive rate. Default 0.05.

.PARAMETER Beta
    False negative rate. Default 0.05.

.PARAMETER MaxGames
    Maximum number of games before declaring inconclusive. Default 10000.

.PARAMETER TimeControl
    Time control string for fastchess. Default "10+0.1".

.PARAMETER NewOptions
    UCI options for the new engine, as "Name=Value" strings, e.g. "EvalFile=C:\path\net.nnue".

.PARAMETER OldOptions
    UCI options for the old engine, as "Name=Value" strings.

.PARAMETER Concurrency
    Games played at once. Default 1. Each game uses one core per engine per search thread, so
    keep this at half the physical cores or less to keep time controls fair.

.PARAMETER Openings
    An EPD opening file; positions are used in random order, each played with both colours.
    Without it every game starts from the initial position.

.EXAMPLE
    .\scripts\sprt.ps1 -NewEngine C:\path\to\new.exe -OldEngine C:\path\to\old.exe
    .\scripts\sprt.ps1 -NewEngine new.exe -OldEngine old.exe -Elo1 10 -MaxGames 5000
#>
param(
    [Parameter(Mandatory=$true)]
    [string]$NewEngine,

    [Parameter(Mandatory=$true)]
    [string]$OldEngine,

    [double]$Elo0 = 0,
    [double]$Elo1 = 5,
    [double]$Alpha = 0.05,
    [double]$Beta = 0.05,
    [int]$MaxGames = 10000,
    [string]$TimeControl = "10+0.1",
    [string[]]$NewOptions = @(),
    [string[]]$OldOptions = @(),
    [int]$Concurrency = 1,
    [string]$Openings = ""
)

$ErrorActionPreference = "Stop"

$fastchess = "C:\data\tacktixs\tools\fastchess\fastchess-windows-x86-64\fastchess.exe"

# Validate paths
if (-not (Test-Path $NewEngine)) {
    Write-Error "New engine not found: $NewEngine"
    exit 1
}
if (-not (Test-Path $OldEngine)) {
    Write-Error "Old engine not found: $OldEngine"
    exit 1
}
if (-not (Test-Path $fastchess)) {
    Write-Error "fastchess not found: $fastchess"
    exit 1
}

Write-Host "=== Tacktixs SPRT Test ==="
Write-Host "New engine:   $NewEngine"
Write-Host "Old engine:   $OldEngine"
Write-Host "Time control: $TimeControl"
Write-Host "SPRT bounds:  Elo0=$Elo0, Elo1=$Elo1, alpha=$Alpha, beta=$Beta"
Write-Host "Max games:    $MaxGames"
Write-Host ""

$outputDir = "C:\data\tacktixs\sprt-results"
if (-not (Test-Path $outputDir)) {
    New-Item -ItemType Directory -Path $outputDir -Force | Out-Null
}

$timestamp = Get-Date -Format "yyyy-MM-dd_HH-mm-ss"
$pgnFile = "$outputDir\sprt_$timestamp.pgn"

# fastchess SPRT: -sprt elo0=X elo1=Y alpha=A beta=B (each setting is its own argument)

$flatArgs = @("-engine", "cmd=$NewEngine", "name=New") + ($NewOptions | ForEach-Object { "option.$_" }) +
    @("-engine", "cmd=$OldEngine", "name=Old") + ($OldOptions | ForEach-Object { "option.$_" }) +
    @("-each", "tc=$TimeControl", "proto=uci")
if ($Openings -ne "") {
    $flatArgs += @("-openings", "file=$Openings", "format=epd", "order=random")
}
$flatArgs += @(
    "-rounds", [math]::Ceiling($MaxGames / 2).ToString(),
    "-repeat",
    "-recover",
    "-sprt", "elo0=$Elo0", "elo1=$Elo1", "alpha=$Alpha", "beta=$Beta",
    "-pgnout", "file=$pgnFile",
    "-concurrency", $Concurrency.ToString()
)

Write-Host "Running fastchess SPRT..."
Write-Host "$fastchess $($flatArgs -join ' ')"
Write-Host ""

& $fastchess @flatArgs
$exitCode = $LASTEXITCODE

Write-Host ""
Write-Host "=== SPRT Result ==="
Write-Host "PGN saved to: $pgnFile"
Write-Host ""

if ($exitCode -eq 0) {
    Write-Host "fastchess exited successfully. Check the output above for:"
    Write-Host "  - 'H1 accepted': the new engine is likely stronger (by at least $Elo1 Elo)"
    Write-Host "  - 'H0 accepted': the new engine is NOT stronger"
    Write-Host "  - If neither: test was inconclusive (hit max games)"
} else {
    Write-Host "fastchess exited with code $exitCode. Check the output for errors."
}
