# Tacktixs

A from-scratch chess engine (Rust, UCI) with **Engine Mode** and **Human Mode**. Read `GLOSSARY.md` for vocabulary and `docs/adr/` for decisions before changing anything. Review standards: `CODING_STANDARDS.md`. Research behind the plan: `docs/research/tacktixs-engine-and-human-model.md`.

## Hard rules

- **Clean-room (ADR 0004):** never copy code, tuned constants or network files from Stockfish or Lc0. Reading them for ideas is fine. GPL libraries (`python-chess`, `shakmaty`, `pgn-reader`) are for test/data tooling only, never in the shipped engine.
- **Ratings name their scale:** CCRL, `UCI_Elo` and Lichess are different pools. Never write "Stockfish level" without a measured number (ADR 0001).
- **Study/analysis only:** no feature may be built for assistance during live rated games.
- **Large files stay out of OneDrive (ADR 0005):** data, venvs, networks and Cargo output go under `C:\data\tacktixs`.

## Toolchain (Windows 11)

- Rust stable via rustup (MSVC target); put `%USERPROFILE%\.cargo\bin` on `PATH`.
- Python 3.12 venv at `C:\data\tacktixs\venv` (CUDA PyTorch); use `C:\data\tacktixs\venv\Scripts\python.exe`.
- `fastchess` at `C:\data\tacktixs\tools\fastchess\fastchess-windows-x86-64\fastchess.exe`.
- GPU: RTX 5050 Laptop, 8 GB VRAM. Treat 8 GB as the training budget.

## Workflow

- One issue per branch (`ticket-<number>-<slug>`), merged to `main` by pull request that says `Closes #<number>`. Never push feature work straight to `main`.
- Build test-first (`/tdd`) at the two agreed seams: the **UCI process boundary** for the engine, and the **`recommend()` function** for Human Mode. Test external behaviour, not internals.
- Strength-affecting search/eval changes are gated by SPRT, not by intuition.
- Before opening a PR run the same checks CI runs: `cargo fmt --all -- --check`, `cargo clippy --workspace --all-targets -- -D warnings` and `cargo test --workspace`. Set `CARGO_TARGET_DIR` first (ADR 0005), and note that CI cannot catch a missing OneDrive-safe setup.
- Python changes: `scripts/test-python.ps1` runs every suite (CI runs `-Suites board,frontend`). A change to the analysis page's layout, state or widgets also gets a real-browser check first: `docs/agents/browser-check.md`.
- The long acceptance run (#24): `scripts/acceptance-status.ps1` says whether each of its three runs is running, dead or finished. A scheduled task (`TacktixsAcceptanceWatchdog`, `scripts/acceptance-watchdog.ps1`, log `humanmode\watchdog.log`) restarts a dead one at most 3 times a day and removes itself when all three are finished.

## Agent skills

### Issue tracker

Issues are tracked in GitHub Issues for `anushramesh/Tacktixs` via the `gh` CLI. See `docs/agents/issue-tracker.md`.

### Triage labels

Default five-label vocabulary (`needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`, `wontfix`). See `docs/agents/triage-labels.md`.

### Domain docs

Single-context: one `GLOSSARY.md` and `docs/adr/` at the repo root. See `docs/agents/domain.md`.
