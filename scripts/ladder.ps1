<#
.SYNOPSIS
    Rates Tacktixs against an anchor engine that is far stronger, by chaining matches.

.DESCRIPTION
    A weak engine scores almost nothing against a strong anchor at equal time, so the Elo gap
    cannot be read from one match (scripts/gauntlet.ps1 plays equal-time matches and is only
    useful when the engine is close to its anchors). Instead:

      A     Tacktixs at the full time control against the anchor given far less time
      B..E  the anchor against itself, each rung with 2.5x the time of the one below, up
            to the full time control

    Tacktixs minus anchor (both at the full time control) = A - (B + C + D + E).
    Statistical errors add in quadrature. The rungs run at sub-second time controls, where
    per-move overheads weigh on the result; read the answer as a rough measurement, not a
    precise one (see docs/strength.md).

    Output: one fastchess log and PGN per match in -OutDir, and done.txt when all finish.

.EXAMPLE
    .\scripts\ladder.ps1 -Engine C:\data\tacktixs\target\release\tacktixs.exe `
        -Net C:\data\tacktixs\nets\net1.nnue -Anchor C:\path\akimbo-0.8.0-avx2.exe
#>
param(
    [Parameter(Mandatory)][string]$Engine,
    [Parameter(Mandatory)][string]$Net,
    [Parameter(Mandatory)][string]$Anchor,
    [string]$Fastchess = "C:\data\tacktixs\tools\fastchess\fastchess-windows-x86-64\fastchess.exe",
    [string]$Openings = "C:\data\tacktixs\tools\fastchess\fastchess-windows-x86-64\app\tests\data\openings.epd",
    [string]$OutDir = "C:\data\tacktixs\sprt-results\ladder",
    [int]$Concurrency = 6,
    [int]$Rounds = 100
)

New-Item -ItemType Directory -Force $OutDir | Out-Null

function Invoke-Match([string]$Name, [string[]]$Engines, [int]$MatchRounds) {
    $arguments = $Engines + @(
        '-each', 'proto=uci', '-openings', "file=$Openings", 'format=epd', 'order=random',
        '-rounds', "$MatchRounds", '-repeat', '-recover', '-concurrency', "$Concurrency",
        '-pgnout', "file=$OutDir\$Name.pgn")
    Start-Process $Fastchess -ArgumentList $arguments `
        -RedirectStandardOutput "$OutDir\$Name.log" -RedirectStandardError "$OutDir\$Name.err" `
        -WindowStyle Hidden -Wait
}

$tacktixs = @('-engine', "cmd=$Engine", 'name=Tacktixs', "option.EvalFile=$Net", 'tc=10+0.1')
function Get-AnchorArgs([string]$Name, [string]$Tc) { @('-engine', "cmd=$Anchor", "name=$Name", "tc=$Tc") }

Invoke-Match 'A-tacktixs-vs-anchor-0.4' ($tacktixs + (Get-AnchorArgs 'Anchor' '0.4+0.004')) $Rounds
Invoke-Match 'B-anchor-1-vs-0.4' ((Get-AnchorArgs 'Longer' '1+0.01') + (Get-AnchorArgs 'Shorter' '0.4+0.004')) $Rounds
Invoke-Match 'C-anchor-2.5-vs-1' ((Get-AnchorArgs 'Longer' '2.5+0.025') + (Get-AnchorArgs 'Shorter' '1+0.01')) $Rounds
Invoke-Match 'D-anchor-6.25-vs-2.5' ((Get-AnchorArgs 'Longer' '6.25+0.0625') + (Get-AnchorArgs 'Shorter' '2.5+0.025')) $Rounds
Invoke-Match 'E-anchor-10-vs-6.25' ((Get-AnchorArgs 'Longer' '10+0.1') + (Get-AnchorArgs 'Shorter' '6.25+0.0625')) ([int]($Rounds * 0.8))
'ALL DONE' | Out-File "$OutDir\done.txt"