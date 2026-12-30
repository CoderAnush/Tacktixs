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

# 1. data: shards 0-8 of the dataset; row groups 50-54 of shard 0 are held out for validation
python tools\data-pipeline\fetch_hf_evals.py "$d\data\hf-evals" --shard 0 --threads 4   # repeat for --shard 1 .. 8
#    (move rg_0000_050..054.parquet to "$d\data\hf-evals-val", then build val.txt from that folder)

# 2. convert, shuffle
python tools\data-pipeline\hf_evals_to_bullet.py "$d\data\hf-evals" "$d\data\train.txt"
bullet-utils convert --from text --input "$d\data\train.txt" --output "$d\data\train.bullet" --threads 4
bullet-utils shuffle --input "$d\data\train.bullet" --output "$d\data\train.shuf.bullet" --mem-used-mb 1500

# 3. train (net id, superbatches, hidden size)
cd tools\trainer; cargo run --release -- "$d\data\train.shuf.bullet" "$d\nets\net1" net1 60 512

# 4. wrap for the engine, check against held-out labels
python convert_net.py "$d\nets\net1\net1-60\quantised.bin" "$d\nets\net1.nnue" --hidden 512
python check_net.py <engine.exe> "$d\nets\net1.nnue" "$d\data\val.txt" --count 8000 --stride 140 --hce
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

## Results (first network, `net1`)

**Training configuration.** `(768 -> 512)x2 -> 1`, SCReLU, QA 255, QB 64, eval scale 400;
AdamW, learning rate 0.001 dropping 10x every 24 of 60 superbatches; sigmoid + squared error
on score only; batch 16,384, 1,000 batches per superbatch (about 983M positions seen, roughly
6.8 epochs). The run took 172 s on the RTX 5050 Laptop GPU (8 GB), driver 621.47, CUDA 13.5.

**Training data.** 145,521,933 positions after deduplication, from shards 0-8 of the dataset
above (5 of shard 0's 55 row groups, about 1.1M positions, held out). All CC0.

**The network file** lives outside the repo (ADR 0005):
`C:\data\tacktixs\nets\big512\big512.nnue` (trained as `big512`), 789,522 bytes,
SHA-256 `DED6F9772B31E8A92D9A34B2904D6DC0782FC2E34C406B19194EE34B8B939D84`.
Re-running the steps above reproduces it up to GPU non-determinism; the data shuffle is random,
so verify any rebuilt network by strength, not by checksum.

**Fit on held-out positions** (8,000 sampled, `check_net.py`; never trained on):

| Evaluation | corr (cp) | corr (win prob) | mean abs error |
|------------|-----------|-----------------|----------------|
| Handcrafted (ticket 11) | 0.530 | 0.532 | 189.6 cp |
| net1, 512 hidden | 0.789 | 0.807 | 125.8 cp |
| 256 hidden, same data | 0.775 | 0.792 | 129.8 cp |

More data helped steadily (2.9M positions: 150 cp; 11.5M: 140; 41M: 133; 145M: 130 at 256
hidden); the 512-wide layer added a little more.

**Playing strength.** The same engine binary with `EvalFile` set versus without it (handcrafted
evaluation), 10+0.1, random openings from the fastchess `openings.epd`, both colours, 4 games
at once on this machine:

- Fixed match, 400 games: **+160.9 +/- 29.8 Elo** (215 wins, 42 losses, 143 draws; pentanomial
  [3, 17, 47, 70, 63]); no illegal moves, crashes or time losses.
- SPRT with bounds elo0 = 100, elo1 = 150, alpha = beta = 0.05: **H1 accepted** (LLR 2.97
  after 120 games).

This is a self-play difference between two evaluations of one engine, not a CCRL, `UCI_Elo` or
Lichess rating (ADR 0001). The network costs about 40% of the handcrafted evaluation's speed
(0.68M against 1.10M nodes per second from the start position at depth 13), and that is
already included in the figures above.

**Not yet tried.** The data are human-game positions scored by a deep search, not positions
from this engine's own search; self-play data (ticket 16) and a SIMD inference path are the
obvious next steps.