<#
.SYNOPSIS
    Builds the Tacktixs release package, or proves that the build is reproducible.

.DESCRIPTION
    Without -Verify: builds the engine with `cargo build --release --locked` (the toolchain is pinned
    in rust-toolchain.toml, dependencies in Cargo.lock), then assembles
    <OutDir>\tacktixs-<version>-windows-x86_64\ and a .zip next to it:

      tacktixs.exe          Engine Mode (UCI)
      LICENSE, README.md, RELEASE-NOTES.md, docs\strength.md, docs\data-licences.md,
      docs\preregistration-human-mode.md
      humanmode\            Human Mode run-time Python (UCI front-end uci_front.py) and its two fitted files
      board\, opponent\    the clean-room board and the opponent-model modules it uses
      humanmode.cmd         launcher for the front-end
      frontend\            the Analysis board (a Streamlit page) with its draggable board component; no build step
      analysis-board.cmd    launcher for the Analysis board (listens on this computer only)
      SHA256SUMS.txt        hashes of every file above

    The network (net1.nnue) and the Opponent model (model.pt) are large and not in git: pass them
    with -Net and -Model to copy them in and hash them as well.

    With -Verify: builds twice into two fresh target directories with the checkout path remapped,
    and compares the SHA-256 of tacktixs.exe. It exits non-zero if they differ.

.EXAMPLE
    .\scripts\release.ps1 -Verify
    .\scripts\release.ps1 -Net C:\data\tacktixs\nets\big512\net1.nnue `
        -Model C:\data\tacktixs\opponent\full-64x8-stage2\model.pt
#>
param(
    [switch]$Verify,
    [string]$OutDir = "C:\data\tacktixs\release",
    [string]$Net,
    [string]$Model,
    [string]$Python = "python"   # must have streamlit: it loads the staged Analysis board once before the package is zipped
)
$ErrorActionPreference = "Stop"
$root = (Resolve-Path "$PSScriptRoot\..").Path
$env:Path += ";$env:USERPROFILE\.cargo\bin"
Set-Location $root

function Build([string]$target) {
    # remap the checkout and cargo paths so they do not end up in the binary
    # CARGO_ENCODED_RUSTFLAGS (flags joined by the unit separator) survives spaces in the checkout path
    $sep = [char]0x1f
    $env:RUSTFLAGS = $null
    # /Brepro drops the linker's timestamp; /PDBALTPATH keeps the build directory out of the exe
    $env:CARGO_ENCODED_RUSTFLAGS = @("--remap-path-prefix=$root=.", "--remap-path-prefix=$env:USERPROFILE\.cargo=cargo",
        "-Clink-arg=/Brepro", "-Clink-arg=/PDBALTPATH:%_PDB%") -join $sep
    $env:CARGO_TARGET_DIR = $target
    if (Test-Path $target) { Remove-Item -Recurse -Force $target }
    cargo build --release --locked --quiet
    if ($LASTEXITCODE -ne 0) { throw "cargo build failed" }
    return (Join-Path $target "release\tacktixs.exe")
}

function Sha([string]$path) { (Get-FileHash -Algorithm SHA256 $path).Hash.ToLower() }

if ($Verify) {
    $a = Build "C:\data\tacktixs\repro-a"
    $b = Build "C:\data\tacktixs\repro-b"
    $ha, $hb = (Sha $a), (Sha $b)
    "build a: $ha"
    "build b: $hb"
    if ($ha -ne $hb) { Write-Error "the two builds differ"; exit 1 }
    "identical"
    exit 0
}

$dirty = git status --porcelain --untracked-files=no
if ($dirty) { Write-Warning "the working tree has uncommitted changes; the package will not match a commit" }
$version = (Select-String -Path Cargo.toml -Pattern '^version = "(.+)"').Matches[0].Groups[1].Value
$name = "tacktixs-$version-windows-x86_64"
$stage = Join-Path $OutDir $name
if (Test-Path $stage) { Remove-Item -Recurse -Force $stage }
New-Item -ItemType Directory -Force "$stage\docs", "$stage\humanmode", "$stage\frontend\board_frontend" | Out-Null

$exe = Build (Join-Path $OutDir "target")
Copy-Item $exe $stage
foreach ($f in "LICENSE", "README.md", "RELEASE-NOTES.md") { Copy-Item $f $stage }
foreach ($f in "strength.md", "data-licences.md", "preregistration-human-mode.md") { Copy-Item "docs\$f" "$stage\docs" }

# Human Mode at run time: exactly the modules the UCI front-end needs, the clean-room board and the two modules it takes
# from the opponent-model tools, and the two small fitted files. The training, data and measuring tools are not shipped:
# several of them import python-chess (GPL-3.0), and ADR 0004 / ADR 0006 keep that out of the package.
$runtime = "assessor", "blunder_map", "practical", "predictor", "ratings", "recommend", "uci_client", "uci_front"
foreach ($m in $runtime) { Copy-Item "tools\humanmode\$m.py" "$stage\humanmode" }
New-Item -ItemType Directory -Force "$stage\opponent", "$stage\board", "$stage\humanmode\artifacts" | Out-Null
Copy-Item tools\opponent\model.py, tools\opponent\encoding.py "$stage\opponent"
Copy-Item tools\board\tboard.py "$stage\board"
foreach ($f in "calibration.json", "blunder-map.json") { Copy-Item "tools\humanmode\artifacts\$f" "$stage\humanmode\artifacts" }
# The Analysis board: the page, its runner for Human Mode, the board component (plain JavaScript, nothing to build) and the
# small pure modules. Tests are not shipped. It finds tacktixs.exe, net1.nnue and opponent-model.pt in the package folder.
# Every module of the page is copied (a new one cannot be forgotten); only the tests stay behind.
$pageModules = Get-ChildItem tools\frontend -Filter *.py | Where-Object { $_.Name -notlike "test_*" } | ForEach-Object { $_.Name }
foreach ($f in $pageModules + @("requirements.txt", "README.md")) { Copy-Item "tools\frontend\$f" "$stage\frontend" }
Copy-Item tools\frontend\board_frontend\index.html "$stage\frontend\board_frontend"
$gpl = Get-ChildItem $stage -Recurse -Filter *.py | Select-String -Pattern '^\s*(import|from)\s+chess\b'
if ($gpl) { Write-Error ("the package would import python-chess (GPL-3.0): " + (($gpl | ForEach-Object { $_.Path }) -join ", ")); exit 1 }
# Load the staged page as a user would get it: python-chess unimportable, every module present, no exception, a game opens and steps.
$loadCheck = Join-Path $env:TEMP "tacktixs-package-load-check.py"
@'
import sys
class Block:
    def find_spec(self, name, path=None, target=None):
        if name == "chess" or name.startswith("chess."):
            raise ImportError("python-chess is blocked: the package must not need it")
sys.meta_path.insert(0, Block())
from streamlit.testing.v1 import AppTest
at = AppTest.from_file(sys.argv[1], default_timeout=60).run()
assert not at.exception, at.exception
assert "study and analysis only" in at.info[0].value
at.text_area(key="paste_text").set_value("1. e4 e5 2. Nf3")
next(b for b in at.button if b.label == "Open").click().run()
assert not at.exception, at.exception
at.slider(key="step_ply").set_value(1).run()
assert not at.exception, at.exception
assert at.text_input(key="fen").value.split()[1] == "b", at.text_input(key="fen").value   # after 1. e4 it is Black's move
print("package page loads, opens a game and steps")
'@ | Set-Content $loadCheck -Encoding utf8
& $Python $loadCheck "$stage\frontend\app.py"
if ($LASTEXITCODE -ne 0) { Write-Error "the staged Analysis board does not load (see above)"; exit 1 }
Remove-Item $loadCheck

Set-Content "$stage\humanmode.cmd" "@echo off`r`npython `"%~dp0humanmode\uci_front.py`" %*" -Encoding ascii
Set-Content "$stage\analysis-board.cmd" "@echo off`r`npython -m streamlit run `"%~dp0frontend\app.py`" --server.address localhost --browser.gatherUsageStats false %*" -Encoding ascii
if ($Net) { Copy-Item $Net "$stage\net1.nnue" }
if ($Model) { Copy-Item $Model "$stage\opponent-model.pt" }

Get-ChildItem $stage -Recurse -File | Where-Object { $_.Name -ne "SHA256SUMS.txt" } | ForEach-Object {
    "{0}  {1}" -f (Sha $_.FullName), $_.FullName.Substring($stage.Length + 1)
} | Set-Content "$stage\SHA256SUMS.txt" -Encoding ascii
$zip = "$stage.zip"
if (Test-Path $zip) { Remove-Item $zip }
Compress-Archive -Path $stage -DestinationPath $zip
"built $zip"
"tacktixs.exe sha256: $(Sha "$stage\tacktixs.exe")"
