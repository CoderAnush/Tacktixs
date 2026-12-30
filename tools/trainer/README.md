# Network training

Trains the engine's NNUE with [`bullet`](https://github.com/jw1912/bullet) (MIT, ADR 0003) on the
CC0 Lichess evaluations, on this machine's GPU. Nothing here is copied from Stockfish or Lc0
(ADR 0004): the data is Lichess's public dataset, the trainer is bullet, the architecture is
the plain `(768 -> N)x2 -> 1` that bullet's own `simple` example documents.

Everything large lives outside the repo (ADR 0005), under `C:\data\tacktixs`.

## Pieces

| File | What it does |
|------|--------------|
| `src/main.rs` | The trainer: `(768 -> hidden)x2 -> 1`, SCReLU, QA 255, QB 64, scale 400, AdamW, score-only labels (win/draw/loss weight 0 because the dataset has no game results) |
| `convert_net.py` | Wraps bullet's `quantised.bin` in the engine's 16-byte header (`TACK`, format 2) |
| `check_net.py` | Loads a network in the engine and compares its `eval` with the labels |
| `../data-pipeline/fetch_hf_evals.py` | Downloads only the needed columns of the Hugging Face evaluation shards |
| `../data-pipeline/hf_evals_to_bullet.py` | Parquet to bullet text format |

## Reproduce

Prerequisites: CUDA toolkit (CUDA 13.5 here), `CUDA_PATH` set, the venv at
`C:\data\tacktixs\venv` with `pyarrow`, `numpy`; `bullet` cloned to
`C:\data\tacktixs\tools\bullet` at commit `70eebb8` (the trainer pins the same revision).

```powershell
$d = 'C:\data\tacktixs'
$env:CUDA_PATH = 'C:\Program Files\NVIDIA GPU Computing Toolkit\CUDA\v13.5'
$env:CARGO_TARGET_DIR = "$d\target-trainer"

# 1. data: shards 0-2 of the dataset, row groups 50-54 of shard 0 held out for validation
python tools\data-pipeline\fetch_hf_evals.py "$d\data\hf-evals" --shard 0 --threads 4   # repeat for --shard 1, 2
#    (move rg_0000_050..054.parquet to "$d\data\hf-evals-val" before converting)

# 2. convert, shuffle
python tools\data-pipeline\hf_evals_to_bullet.py "$d\data\hf-evals" "$d\data\train.txt"
bullet-utils convert --from text --input "$d\data\train.txt" --output "$d\data\train.bullet" --threads 4
bullet-utils shuffle --input "$d\data\train.bullet" --output "$d\data\train.shuf.bullet" --mem-used-mb 1500

# 3. train (net id, superbatches, hidden size)
cd tools\trainer; cargo run --release -- "$d\data\train.shuf.bullet" "$d\nets\run" run 40 256

# 4. wrap for the engine, check against held-out labels
python convert_net.py "$d\nets\run\run-40\quantised.bin" "$d\nets\run-40.nnue" --hidden 256
python check_net.py <engine.exe> "$d\nets\run-40.nnue" "$d\data\val.txt" --count 8000 --stride 140 --hce
```

Load a network with `setoption name EvalFile value <path>`; `eval` prints the static score.

## Data provenance

[Lichess/chess-position-evaluations](https://huggingface.co/datasets/Lichess/chess-position-evaluations)
on Hugging Face, licence CC0-1.0 (dataset card, read 2026-12-30), a mirror of the Lichess
evaluations database. `database.lichess.org` itself was unreachable from this machine.

- The dataset repeats each position once per search depth. `fetch_hf_evals.py` keeps the deepest
  evaluation, requires depth 16 or more, and drops forced mates and scores beyond 3000 cp.
- Scores are White-relative centipawns (checked against material for both sides to move).
- A few hundred Chess960 positions fail to parse and are skipped by `bullet-utils`.

## Results

Filled in below once measured (see the pull request for the SPRT log).
