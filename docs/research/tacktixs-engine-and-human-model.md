# TACKTIXS: engine, NNUE and human-model research

Research date: 2026-12-29. Primary sources only (official docs/specs, papers, official repos, Chess Programming Wiki "CPW", Stockfish/Lc0 repos). Every non-trivial claim carries a URL; anything I could not trace to a primary source is marked **UNVERIFIED**. Figures labelled "my estimate" or "my arithmetic" are inferences by the researcher, not source claims. This is not legal advice.

Machine facts read from the owner's laptop during research (not from the web): AMD Ryzen 7 260 (8 cores / 16 threads), 15.1 GB RAM visible, NVIDIA GeForce RTX 5050 Laptop GPU with 8151 MiB VRAM and driver 617.42, Python 3.12.10, g++ (MinGW-W64 16.2) present, Rust/cargo **not** installed, about 800 GB free on C:, the repo sits inside a OneDrive folder.

---

## 0. Executive summary

**Honest answer on "Stockfish level": not achievable by one person on one 8 GB laptop GPU, and the project should not promise it.**

- Stockfish 19 (released 2026-09-05) is the product of a distributed testing farm and a large training pipeline: the fishtest contributor file (as of 2026-08-25) sums to 178,846,807 CPU hours and 10,125,618,743 games across 376 contributors (sum computed by me from the file), and the SF19 release notes say its nets were trained on "hundreds of billions" of positions rescored with a Leela net. Sources: [release notes](https://github.com/official-stockfish/Stockfish/releases/tag/sf_19), [Top CPU Contributors.txt](https://raw.githubusercontent.com/official-stockfish/Stockfish/master/Top%20CPU%20Contributors.txt).
- Today's CCRL 40/15 list (2026-12-29) puts Stockfish 18 (4 CPU) at 3649 and Reckless 0.9.0, a Rust engine that took roughly three years and a community test farm (OpenBench), at 3644 ([CCRL 40/15](https://computerchess.org.uk/ccrl/4040/), [Reckless README](https://github.com/codedeliveryservice/Reckless)). The best documented solo from-scratch trajectory I found, akimbo, went from 2442 (first release, Jan 2023) to about 3335 (first NNUE, Sep 2023) to 3583 on CCRL Blitz (v1.0.0, Mar 2024) using a self-written trainer and "hundreds of hours of compute" plus a community OpenBench instance ([akimbo README](https://github.com/jw1912/akimbo)). Its author also wrote the bullet trainer, so treat it as an upper-end outcome for a solo developer.
- **Highest realistic target (my estimate, anchored to the above):** a from-scratch NNUE engine in the **CCRL 40/15 ~3300 to 3500 single-thread band** after 9 to 18 months of part-time work, i.e. a strong hobby engine roughly 150 to 350 CCRL points below Stockfish at equal hardware. The first-NNUE jump (+~300 for akimbo) is the biggest single step. **Suggested phrasing:** "TACKTIXS Engine Mode is a from-scratch NNUE engine measured on the CCRL-anchored scale at roughly X Elo against anchor engines; it is far stronger than human players but is not a Stockfish replacement." Do not use "Stockfish level" without a measured number next to it.
- **Rating scales are not interchangeable.** CCRL, Stockfish's `UCI_Elo` (anchored to the Stash engine on CCRL Blitz, range 1320 to 3190 per [search.h](https://raw.githubusercontent.com/official-stockfish/Stockfish/master/src/search.h)), and Lichess Glicko-2 ratings are different pools. The spec must state which scale each number is on.
- **Recommended stack:** engine core in **Rust** (single static UCI binary; same language as the bullet NNUE trainer; top engines Reckless and Viridithas are Rust) with Python 3.12 + PyTorch for the human model. The 8 GB laptop is enough for a small NNUE and for a 15 to 25M parameter Maia-style model, but not for Stockfish-scale data (nnue-pytorch docs call 8 GB VRAM "tight", need 16 GB RAM, and the full recipe needs more than 800 GB).
- **Human Mode** is a good fit for the budget: Maia-2 has 23.3M parameters and its code and weights are MIT-licensed ([repo](https://github.com/CSSLab/maia2)); a single-author preprint reports a 15.3M parameter rating-and-time-aware model trained in 30 days on one T4 ([Otter](https://arxiv.org/abs/2608.05206)). The scientific risk is the acceptance test, not the model: practical-chance gains are probably small (e.g. a 2026 preprint finds engine-equal positions skew human results by a median of only about 2 percentage points), so the simulated-match test needs tens of thousands of games and an independent opponent model.
- **Licensing:** reading Stockfish/Lc0 for ideas is fine, copying code is not (it makes the engine GPL-3.0+). Lichess data is CC0; Lc0 training data is ODbL (attribution and share-alike obligations apply to the data, and the status of a trained net is untested); Maia-1 is GPL-3.0, Maia-2 is MIT, Maia-3 is AGPL-3.0.

---

## 1. Engine architecture and search

### 1.1 Reference inventory: what a top engine actually does

The current Stockfish `search()` is a numbered checklist of techniques ([search.cpp](https://raw.githubusercontent.com/official-stockfish/Stockfish/master/src/search.cpp), master on 2026-12-29): initialise node; abort/draw check; mate-distance pruning; transposition-table lookup; static eval; early TT cutoff at non-PV nodes; tablebase probe; razoring; child-node futility pruning (reverse futility); null-move search with verification; internal iterative reductions; ProbCut and a small ProbCut; move loop with shallow-depth pruning (move-count pruning, futility for captures, parent-node futility, SEE pruning); singular extensions; late move reductions (LMR) with re-search; full-depth and PV re-search; TT store. Quiescence search has its own TT lookup, futility and move-count pruning. Iterative deepening uses `search_aspiration_window` that starts with a small window and widens on fail-low/fail-high (same file, lines ~409 and ~700). History tables in [history.h](https://raw.githubusercontent.com/official-stockfish/Stockfish/master/src/history.h): butterfly, low-ply, capture, piece-to ("continuation"), pawn history, and several correction histories.

Stockfish 18 notes list "Correction History" among its search changes and say it can search "over 500 million positions per second" on the highest-end hardware ([SF18 release](https://github.com/official-stockfish/Stockfish/releases/tag/sf_18)). Stockfish switched from YBWC to Lazy SMP in version 7 (Jan 2016) ([CPW Lazy SMP](https://www.chessprogramming.org/Lazy_SMP)).

### 1.2 Board representation, movegen, make/unmake

- **Bitboards** (12 piece bitboards or 6 type + 2 colour, plus a 64-entry mailbox array for piece-on-square) are the standard base; sliding attacks come from **magic bitboards**, "a multiply-right-shift perfect hashing algorithm", with fancy-magic tables of about 840 KiB for rooks plus bishops, or plain tables of 2 MiB (rook) + 256 KiB (bishop) ([CPW Magic Bitboards](https://www.chessprogramming.org/Magic_Bitboards)).
- **PEXT bitboards** replace the multiply with `_pext_u64(occ, mask)` into one shared table (about 840 KB); CPW notes AMD Zen had slow PEXT/PDEP "until Zen 3 in November 2020" ([CPW BMI2](https://www.chessprogramming.org/BMI2)). The owner's Ryzen 7 260 is newer than Zen 3 (Zen generation of this specific SKU: UNVERIFIED), so PEXT is likely fine; keep magics as a fallback and select at runtime.
- **Legal move generation:** generate pseudo-legal then verify, or use check/pin masks; either way validate with perft (section 5.1). `make/unmake` with incremental Zobrist keys: keys are "updated incrementally during make and unmake move" ([CPW Transposition Table](https://www.chessprogramming.org/Transposition_Table)).
- For reference, a 2018-era snapshot in the shakmaty README gives perft(5) of 24.1 ms (shakmaty 0.16.0), 18.6 ms (jordanbray/chess) and 33 ms (Stockfish 8 bmi2) on an i7-6850K ([shakmaty README](https://raw.githubusercontent.com/niklasf/shakmaty/master/README.md)); its authors stress perft speed is only a rough indicator. CPW cites forum reports of 1.5 to 4 billion nodes/s per core for dedicated perft generators and notes move generation is a small share of search time ([CPW Perft](https://www.chessprogramming.org/Perft)). **Conclusion:** movegen speed is not the bottleneck; correctness is.

### 1.3 Search building blocks (what each is, with sources)

| Technique | Essentials | Source |
|---|---|---|
| Alpha-beta / negamax, PVS, iterative deepening | Baseline; PVS searches first move full-window and others null-window; ID provides ordering from the previous iteration | [CPW Alpha-Beta](https://www.chessprogramming.org/Alpha-Beta), [Stockfish search.cpp](https://raw.githubusercontent.com/official-stockfish/Stockfish/master/src/search.cpp) |
| Transposition table | 64-bit Zobrist key; entry = key check, best move, depth, score, bound (exact/lower/upper), age; bucketed replacement sized to a cache line; CPW states that in Stockfish "75% of cutoffs produced in a position with hash moves are caused by the hash move" | [CPW TT](https://www.chessprogramming.org/Transposition_Table) |
| Quiescence | Search captures (and evasions in check) at leaf; Stockfish also prunes there | [search.cpp quiescence](https://raw.githubusercontent.com/official-stockfish/Stockfish/master/src/search.cpp) |
| Move ordering | Hash move, good captures (MVV-LVA/SEE), killers, history/continuation history; page on ordering not retrieved this session (fetch timed out) | [CPW Move Ordering](https://www.chessprogramming.org/Move_Ordering) (UNVERIFIED this session), [history.h](https://raw.githubusercontent.com/official-stockfish/Stockfish/master/src/history.h) |
| Null-move pruning | Pass, search at reduced depth with null window; prune if still >= beta. Typical R of 2 or 3, dynamic R from depth/eval margin; skip in check and king+pawn endings (zugzwang). CPW quotes no Elo number | [CPW NMP](https://www.chessprogramming.org/Null_Move_Pruning) |
| Late move reductions | Reduce late quiet moves, re-search on fail-high. Example formulas: Obsidian `0.99 + ln(depth)*ln(moves)/3.14`; Ethereal quiet `0.7844 + ln(depth)*ln(moves)/2.4696`. "can often reduce the effective branching factor to less than 2" | [CPW LMR](https://www.chessprogramming.org/Late_Move_Reductions) |
| Singular extensions | Null-window search of the TT move's alternatives with a margin; if all fail low the TT move is extended. Kaufman said the SF 1.6 version was "apparently the main reason for its large jump in strength" (qualitative) | [CPW Singular Extensions](https://www.chessprogramming.org/Singular_Extensions) |
| Futility / razoring / ProbCut / IIR | Present in Stockfish as steps 8 to 13 | [search.cpp](https://raw.githubusercontent.com/official-stockfish/Stockfish/master/src/search.cpp) |
| Aspiration windows | Start narrow around previous score, widen on fail | [search.cpp](https://raw.githubusercontent.com/official-stockfish/Stockfish/master/src/search.cpp) |
| Lazy SMP | Threads search the same root at varied depths/orders, sharing the TT; CPW: appears weaker than YBW at time-to-depth but "scales better in playing strength", "scales surprisingly well up to 8 cores and beyond"; no Elo figures quoted | [CPW Lazy SMP](https://www.chessprogramming.org/Lazy_SMP) |

### 1.4 Largest Elo per unit effort: evidence and build order

CPW does **not** quote Elo per technique (NMP, LMR, Lazy SMP and TT pages all give no numeric Elo). The only primary numeric evidence I found is from engine histories and one tuning page, so the ordering below is partly my judgment:

- Blunder (Go) version table: 1.0.0 about 1400 estimated; 4.0.0 1734 CCRL Blitz; 5.0.0 2080; 7.4.0 2532; 8.0.0 2674; its feature list includes PVS, TT, NMP, LMR, tapered eval and a Texel tuner ([Blunder README](https://github.com/deanmchris/blunder)).
- akimbo: first release (piece-square-table HCE) 2442 CCRL 40/15; "Final PST-only" 2841 Blitz; "Better HCE" 3026/3062; first NNUE 3335 ([akimbo README](https://raw.githubusercontent.com/jw1912/akimbo/main/README.md)). The README's own 1.0.0 40/15 entry (2474) disagrees with the current CCRL list, which shows "akimbo 1.0.0" at 3473 ([CCRL 40/15](https://computerchess.org.uk/ccrl/4040/)); I treat 2474 as a typo.
- Texel-style tuning of eval parameters: Texel's author reports a cumulative +99.6 Elo from a series of tuning changes measured over 32,000 games each (one step, changing the position set, was +39.4); the method needs about 8.8M positions from 64,000 games and about 6 hours to converge for about 400 parameters on 16 cores ([CPW Texel's Tuning Method](https://www.chessprogramming.org/Texel's_Tuning_Method)). Engine-specific, 2014 numbers.
- Stockfish's own NNUE move (2020): about +80 to +93 Elo over the then-mature classical eval ([Stockfish blog](https://stockfishchess.org/blog/2020/introducing-nnue-evaluation/)); for a young engine with a weak HCE the jump is larger (akimbo +~300, confounded with data and tuning improvements).

**Recommended build order (my synthesis; each step gated by perft/SPRT):**

1. Bitboards + magic (or PEXT) + legal movegen + make/unmake + Zobrist; perft on all CPW positions (section 5.1).
2. UCI shell (section 4) + time management + repetition/50-move + fastchess smoke tests.
3. Negamax alpha-beta, iterative deepening, quiescence, MVV-LVA, TT, material + PST eval. (Vice 1.0 = 1997, TSCP 1.81 = 1601 on CCRL 40/15 give the floor: [CCRL 40/15](https://computerchess.org.uk/ccrl/4040/).)
4. PVS, killers, history, null-move, LMR, aspiration, check extension, futility/reverse-futility, LMP, SEE pruning. This is where HCE engines move from about 2000 to about 2700 (Blunder 5.0 to 8.0).
5. Tapered/tuned eval with Texel-style tuning (own data), then NNUE (section 2); this is the single largest step.
6. Continuation history, singular extensions, correction history, ProbCut, IIR.
7. Lazy SMP (analysis use benefits most; keep single-thread strength as the testing baseline).

---

## 2. Evaluation and NNUE; strength reachable from scratch

### 2.1 NNUE architecture (primary facts)

- **Inputs:** "A" set 768 = 64 squares x 6 types x 2 colours (<= 32 active). **HalfKP** = our king square x piece square x piece (non-king) x colour: 64x64x5x2 = 40,960 features, ~10M first-layer params (~20 MB quantised) for the 256x2-32-32-1 network; **HalfKA** adds kings; **HalfKAv2_hm** merges king buckets (11 vs 12) and mirrors horizontally (since Aug 2021); **Full_Threats** (attacker-attacked pairs) and **PP_3Wide** (pawn pairs on same/adjacent files) are the newest additions ([nnue-pytorch NNUE docs](https://official-stockfish.github.io/docs/nnue-pytorch-wiki/docs/nnue.html)).
- **Accumulator:** one per perspective, incrementally updated by adding/subtracting weight columns; HalfKP king moves force a refresh; stored as int16; quantisation: feature-transformer scale 127 (255 in newer designs), linear weights scale 64 (same docs; CPW lists QA=255, QB=64, SCALE=400 and SCReLU as the most prevalent activation: [CPW NNUE](https://www.chessprogramming.org/NNUE)). CPW: quiet moves change 2 inputs, captures 3, castling 4.
- **Stockfish history:** SFNNv1 = the Stockfish 12 architecture (2020-08-06 to 2021-05-18); v6 to v8 grew L1 from 1536 to 2560; SFNNv10 added FullThreats and reduced L1 to 1024; SFNNv16 added PP_3Wide; v19/v20 add K32H3 features and expanded layer-stack selection; as of master on 2026-12-29: L1=1024, L2=32, L3=32, 192 layer stacks ([architecture history](https://raw.githubusercontent.com/official-stockfish/nnue-pytorch/master/docs/nnue_architecture_history.md), [nnue_architecture.h](https://raw.githubusercontent.com/official-stockfish/Stockfish/master/src/nnue/nnue_architecture.h)). SF16.1 (Feb 2024) removed the handcrafted eval entirely and added a second small net, which SF19 retired ([SF16.1](https://github.com/official-stockfish/Stockfish/releases/tag/sf_16.1), [SF19](https://github.com/official-stockfish/Stockfish/releases/tag/sf_19)).
- **Practical from-scratch starting point:** the bullet trainer's `simple` example is `(768 -> N)x2 -> 1`, with a `progression` example adding input buckets, output buckets and extra layers ([bullet README](https://github.com/jw1912/bullet)). CPW lists output buckets (e.g. 8, by piece count), king input buckets, horizontal mirroring, pairwise multiplication and layer stacks as the standard upgrades ([CPW NNUE](https://www.chessprogramming.org/NNUE)).

### 2.2 How Stockfish trains and what it used

- **Trainer:** [nnue-pytorch](https://github.com/official-stockfish/nnue-pytorch) (GPL-3.0). Docs: GPU training needs at least 16 GB system RAM and 8 GB VRAM ("tight"); the full threats recipe needs over 800 GB of storage; single small binpacks work but give weaker nets ([training doc](https://official-stockfish.github.io/docs/nnue-pytorch-wiki/docs/training.html)). The `nettest` workflow says a big net takes "approximately 4-5 days" on a high-end GPU, with single runs capped at 12 h and about 700 GB of storage ([vondele/nettest](https://github.com/vondele/nettest)).
- **Data:** SF14 combined "billions of positions evaluated by Leela" (open data from Lc0) with "billions of positions evaluated by Stockfish" and the PyTorch trainer made "training high-quality nets in a couple of hours" ([SF14 notes](https://github.com/official-stockfish/Stockfish/releases/tag/sf_14)). SF19: Quantization-Aware Training and "hundreds of billions of training positions, all of which have been consistently rescored using a strong Leela net" ([SF19 notes](https://github.com/official-stockfish/Stockfish/releases/tag/sf_19)).
- **Fishtest compute:** 178,846,807 CPU hours and 10,125,618,743 games from 376 contributors with >10,000 CPU hours, as of 2026-08-25 (sums computed by me from [the file](https://raw.githubusercontent.com/official-stockfish/Stockfish/master/Top%20CPU%20Contributors.txt)). SF14 notes put Stockfish at about 80 Elo/year over five years (+400 vs SF7) ([SF14](https://github.com/official-stockfish/Stockfish/releases/tag/sf_14)). SF19 gains "up to 44 Elo" over SF18 ([SF19](https://github.com/official-stockfish/Stockfish/releases/tag/sf_19)).

### 2.3 Where the rating lists put things (CCRL, fetched 2026-12-29)

CCRL 40/15 is "equivalent to 40 moves in 15 minutes on an Intel i7-4770k", 2,526,323 games ([CCRL 40/15](https://computerchess.org.uk/ccrl/4040/)); CCRL Blitz is 2+1 on the same CPU ([CCRL Blitz](https://computerchess.org.uk/ccrl/404/)). Selected best-version entries (many top entries are 4-CPU; ranks are among 784 listed best versions; eval type of each engine is not shown on the list, mostly NNUE for the 3400+ ones):

| Engine | CCRL 40/15 | Note |
|---|---|---|
| Stockfish 18 (4CPU) | 3649 | rank 1; SF19 not yet on 40/15; CCRL Blitz has Stockfish 19 (8CPU) at 3805 |
| Reckless 0.9.0 (Rust) | 3644 | rank 3; README: first release May 2023; OpenBench/fastchess testing |
| Viridithas 20.0.0 (Rust) | 3632 | trained on its own self-play data (README) |
| Berserk 14 (C) | 3627 | trainer: bullet |
| Ethereal 14.25 | 3599 | |
| Heimdall 1.5.2 | 3568 | |
| Texel 1.12 | 3531 | |
| akimbo 1.0.0 (Rust) | 3473 | CCRL list value; README history above |
| Lc0 0.28.0 | 3443 | |
| Stash 37.0 (C) | 3436 | rank 136; used as Stockfish's UCI_Elo anchor |
| Weiss 2.0 | 3380 | |
| Laser 1.7 | 3337 | rank 189 |
| Crafty 25.2 | 3040 | |
| Blunder 8.5.5 (Go) | 2692 | HCE only per README |
| Vice 1.0 | 1997 | |
| TSCP 1.81 | 1601 | |

(Parsed from [the CCRL 40/15 page](https://computerchess.org.uk/ccrl/4040/); Stash anchor from [search.h](https://raw.githubusercontent.com/official-stockfish/Stockfish/master/src/search.h).)

### 2.4 Realistic estimate for one 8 GB GPU, weeks to months (my estimate, evidence-anchored)

| Path | Time (solo, part-time) | CCRL 40/15 band | Evidence |
|---|---|---|---|
| Tuned handcrafted eval (PST + Texel + good search) | 3 to 6 months | ~2700 to 3050 | Blunder 8.0 = 2674 ([README](https://github.com/deanmchris/blunder)); akimbo "better HCE" 3026 ([README](https://raw.githubusercontent.com/jw1912/akimbo/main/README.md)); Crafty 25.2 = 3040 |
| First NNUE (768 -> N x2 -> 1, self-generated or Lichess-eval data) | +1 to 3 months after HCE works | ~3100 to 3400 | akimbo 0.6.0 NNUE = 3335 (author also wrote the trainer; "hundreds of hours of compute" for datagen) |
| Iterated NNUE (datagen loop, buckets, SCReLU, larger L1, Lazy SMP) | 9 to 18 months total | ~3350 to 3550 | akimbo 0.8.0 = 3438, 1.0.0 = 3473 (list), Stash 37 = 3436, Berserk/Ethereal 3600 need years and teams |
| Stockfish parity | not reachable | 3650+ | fishtest 178.8M CPU-hours; "hundreds of billions" training positions |

Caveats: (1) akimbo's author used a community OpenBench farm for testing and wrote the trainer himself; (2) CCRL 40/15 vs Blitz differ by 100+ points for the same engine (akimbo 0.8.0: 3438 vs 3548); (3) a 1-thread vs 4-CPU entry is not comparable; (4) no primary source states how a laptop RTX 5050 compares in training speed to the "high-end GPU" in nettest, so training-time scaling is **UNVERIFIED**; measure positions/s on the actual card before committing to a network size.

**Data options for a from-scratch NNUE (all licence-checked in section 7):**
1. Self-play data generation with the engine at fixed nodes, bootstrapped from material/PST eval and iterated (akimbo's approach; Viridithas also "exclusively on its own self-play games" plus rescored Lichess Elite positions: [Viridithas README](https://github.com/cosmobobak/viridithas)).
2. Lichess evaluated positions: CC0, 416,442,401 positions with FEN, PV, depth, knodes, cp/mate, Stockfish at "various depths and node counts" from user browsers ([HF card](https://huggingface.co/datasets/Lichess/chess-position-evaluations)). Counts differ by source (a search snippet of the official database page gave 394,669,566 on 2026-07-29; a mirror said 419 million): treat as ~400M and **UNVERIFIED** until the official page is readable.
3. Positions from Lichess games relabelled by your own search (cheap, no third-party engine involved).
4. Lc0 training data (ODbL; section 7); format v6 is an 8,356-byte record with policy, planes and Q/D/M fields ([format doc](https://lczero.org/dev/wiki/training-data-format-versions/)); this is what Stockfish relies on, but it is large and format-heavy.

---

## 3. Language and tech stack

### 3.1 Evidence

| Language | Strong open-source engines (CCRL 40/15) | Notes |
|---|---|---|
| C++ | Stockfish (C++, GPL-3.0), Stormphrax (GPL-3.0), Lc0 (C++) | Most reference code and CPW examples; Stockfish 18064 stars, last push 2026-12-29 ([GitHub API](https://api.github.com/repos/official-stockfish/Stockfish)) |
| C | Berserk 14 = 3627, Stash 37 = 3436 | |
| Rust | Reckless 0.9.0 = 3644 (AGPL-3.0), Viridithas 20 = 3632 (AGPL-3.0), akimbo (MIT), bullet trainer (MIT) | Reckless needs Rust 1.88+ and Clang for the Fathom tablebase library ([README](https://github.com/codedeliveryservice/Reckless)) |
| Zig | pawnocchio 2.0.1 = 3641 (GPL-3.0) | tied rank 4 to 5 |
| Go | Blunder 8.5.5 = 2692 | HCE only |

(Languages and licences from the GitHub API for each repo, e.g. [Reckless](https://github.com/codedeliveryservice/Reckless), [pawnocchio](https://github.com/JonathanHallstrom/pawnocchio); CCRL numbers from [CCRL 40/15](https://computerchess.org.uk/ccrl/4040/).) No head-to-head NPS benchmark of Rust vs C++ engines from a primary source was found: **UNVERIFIED** that either language has a speed edge; the evidence only shows both reach the top three of the list.

### 3.2 Recommendation

| Component | Choice | Rationale |
|---|---|---|
| **Engine core** | **Rust** (stable toolchain, `unsafe` confined to bitboard/NNUE hot paths), standalone UCI executable | Top-3 CCRL entry is Rust; cargo gives reproducible builds and easy cross-compilation; same language as bullet so board code can be shared by datagen and trainer; memory safety helps a solo developer on make/unmake and TT code. C++ is the fallback if the owner wants Stockfish-style idioms; g++ 16.2 is already installed whereas Rust needs `rustup` + MSVC build tools. The core must be a standalone exe (GUIs and fastchess spawn processes), so "Python + native extension" is rejected for the core |
| **NNUE training** | **bullet** (Rust + CUDA, MIT) first; own PyTorch trainer as an alternative | bullet is "the most widely adopted among top engines as of 2025" ([CPW NNUE](https://www.chessprogramming.org/NNUE)); docs say CUDA backend needs the CUDA Toolkit and `CUDA_PATH` ([bullet docs](https://raw.githubusercontent.com/jw1912/bullet/main/docs/2-getting-started.md)); loaders for Stockfish, Monty and Viridithas binpacks; Windows paths are documented for HIP and CUDA_PATH. nnue-pytorch is GPL-3.0 and heavy (Docker image 30 to 60 GB), so use as a reference only |
| **Human-model training / inference** | **PyTorch 2.16 + CUDA 13.x wheel**, Python 3.12.10; optional ONNX export for inference | see 3.3; Maia-2 supports Python 3.10 to 3.12 on CUDA/MPS/CPU ([repo](https://github.com/CSSLab/maia2)) |
| **Tooling** | Python scripts for PGN/parquet ETL (pyarrow/duckdb, `zstandard` 0.26.0), `chess` (python-chess) only as a test oracle/analysis helper | python-chess is GPL-3.0+ ([README](https://raw.githubusercontent.com/niklasf/python-chess/main/README.rst)): keep it out of the shipped engine |
| **Test harness** | fastchess (MIT) locally; OpenBench (GPL-3.0, Django server + workers) only if distributed testing is wanted | section 5 |
| **Interop** | Engine <-> Human Mode orchestration over UCI (pipes) | keeps processes separate for licensing and crash isolation (section 7) |

### 3.3 Library and platform status (checked 2026-12-29)

- **PyTorch:** 2.16.0 on PyPI (2026-12-17), `Requires-Python >=3.11`, cp312 Windows wheel exists (132 MB, so likely CPU-only on PyPI: **UNVERIFIED**) ([PyPI JSON](https://pypi.org/pypi/torch/json)). The CUDA indexes list Windows cp312 wheels: cu128 up to 2.11.0, cu130 up to 2.14.1, **cu132 up to 2.16.0** ([download.pytorch.org cu132](https://download.pytorch.org/whl/cu132/torch/)). Blackwell support first shipped in PyTorch 2.7 with CUDA 12.8 wheels ([PyTorch 2.7 blog](https://pytorch.org/blog/pytorch-2-7/)). The latest CUDA toolkit is 13.5 Update 1 and CUDA 13.x apps run on drivers >= 580 under minor-version compatibility ([CUDA release notes](https://docs.nvidia.com/cuda/cuda-toolkit-release-notes/index.html)); the laptop driver is 617.42. NVIDIA's CUDA GPU page lists the desktop RTX 5050 at compute capability 12.0 and does not list the laptop part ([CUDA GPUs](https://developer.nvidia.com/cuda-gpus)), so the laptop GPU's sm_120 status is **UNVERIFIED**; confirm with `torch.cuda.get_arch_list()` after install.
- **python-chess:** PyPI project `chess` is at 2.1.0 (changelog 2026-12-26; v2.0.0 on 2026-12-06 with ~25% faster movegen/PGN parsing and breaking changes) ([CHANGELOG](https://raw.githubusercontent.com/niklasf/python-chess/main/CHANGELOG.md)); licence GPL-3.0+. The `python-chess` PyPI name shows 1.999 (appears to be a legacy shim: **UNVERIFIED**).
- **shakmaty:** 0.31.0 (updated 2026-12-25), GPL-3.0-or-later ([crates.io](https://crates.io/crates/shakmaty), [README](https://raw.githubusercontent.com/niklasf/shakmaty/master/README.md)); `pgn-reader` 0.30.0 also GPL-3.0-or-later. `cozy-chess` 0.3.4 is MIT but last updated 2024-04. Writing the engine's own movegen avoids a GPL dependency.
- **Rust/Python bridge:** PyO3 0.30.1 (2026-10-14) and maturin 1.17.3 (2026-12-29) are current ([crates.io](https://crates.io/crates/pyo3), [PyPI](https://pypi.org/project/maturin/)); only needed if Python must call board code directly (e.g. fast ETL); not needed for the engine.
- **bullet:** latest push 2026-12-29, MIT ([GitHub API](https://api.github.com/repos/jw1912/bullet)).

---

## 4. UCI protocol

Source: the original UCI specification by Stefan Meyer-Kahlen, April 2004, mirrored at [wbec-ridderkerk.nl](https://www.wbec-ridderkerk.nl/html/UCIProtocol.html).

**General rules.** Text lines over stdin/stdout; engine must keep reading stdin while searching; never search or ponder without `go`; `position` always precedes a search; unknown commands/tokens are ignored and the rest of the line parsed; books are handled by the GUI unless `OwnBook` is on. Moves are long algebraic (`e2e4`, `e1g1`, `e7e8q`); null move `0000`.

**GUI to engine (must implement):** `uci` (reply with `id name`, `id author`, `option` lines, then `uciok`); `isready` (reply `readyok`, even mid-search); `setoption name X [value Y]`; `ucinewgame`; `position [fen <fen> | startpos] [moves ...]`; `go` with `searchmoves`, `ponder`, `wtime`, `btime`, `winc`, `binc`, `movestogo`, `depth`, `nodes`, `mate`, `movetime`, `infinite`; `stop` (must still send `bestmove`); `ponderhit`; `quit`. Optional: `debug`, `register`.

**Engine to GUI:** `bestmove <m> [ponder <m>]` for every `go`; `info` with `depth, seldepth, time, nodes, pv, multipv, score cp|mate [lowerbound|upperbound], currmove, currmovenumber, hashfull, nps, tbhits, cpuload, string, refutation, currline`; `option` types `check`, `spin`, `combo`, `button`, `string`.

**Standard options:** `Hash` (spin, MB; must be supported), `Ponder`, `OwnBook`, `MultiPV`, `UCI_ShowCurrLine`, `UCI_ShowRefutations`, `UCI_AnalyseMode`, `NalimovPath`, `NalimovCache`. Strength limiting: `UCI_LimitStrength` (check) "should always be implemented together with `UCI_Elo`", and `UCI_Elo` (spin) is "the engine can limit its strength in Elo within this interval"; `UCI_Opponent` (string) has the form `[GM|IM|FM|WGM|WIM|none] [elo|none] [computer|human] <name>` (the Elo placeholder is blank in the fetched text; the examples are `GM 2800 human Gary Kasparow` and `none none computer Shredder`).

**Not in the 2004 spec but de facto standard (as seen in Stockfish):** `UCI_Chess960`, `UCI_ShowWDL`, `Threads`, `Move Overhead`, `Skill Level` 0 to 20, `SyzygyPath`, `Clear Hash`, `go perft`, `bench` ([engine.cpp](https://raw.githubusercontent.com/official-stockfish/Stockfish/master/src/engine.cpp)). Stockfish 19 now prints `info string CRITICAL ERROR` and exits on invalid positions/FENs/commands ([SF19](https://github.com/official-stockfish/Stockfish/releases/tag/sf_19)): a test harness should verify the engine does the safe thing on garbage input rather than assuming it will not receive any.

**Strength-limiting behaviour to avoid copying blindly:** Stockfish's `UCI_Elo` maps to a skill level in 0 to 19 that picks a sub-optimal root move at depth `1 + level`; `LowestElo=1320`, `HighestElo=3190`, "anchored to the Stash engine" on "CCRL Blitz" ([search.h](https://raw.githubusercontent.com/official-stockfish/Stockfish/master/src/search.h)). The Stockfish FAQ's chart gives about 1347 to 3212 and warns accurate Elo measurement is difficult ([FAQ](https://official-stockfish.github.io/docs/stockfish-wiki/Stockfish-FAQ.html)).

**Recommended TACKTIXS extension (design proposal, not from a source):**
- Engine Mode: standard UCI plus `MultiPV`, `UCI_ShowWDL`, `Threads`, `Hash`, `UCI_LimitStrength`/`UCI_Elo` (document the scale used).
- Human Mode inputs as namespaced `spin`/`combo`/`string` options declared in the `option` block: `Mode` (combo `engine|human`), `SelfElo` and `OppoElo` (spin, Lichess scale, e.g. 600 to 2800), `RatingPool` (combo `bullet|blitz|rapid|classical`), `TimeControl` (string such as `180+2`). Precedent: Maia-3's UCI wrapper exposes `Elo`, `SelfElo` and `OppoElo` options ([maia3 README](https://github.com/CSSLab/maia3)). `go wtime/btime/winc/binc` only give remaining time, not the base control, which is why an explicit `TimeControl` option is needed.
- Human Mode output: ordinary `info multipv k score cp ... pv ...` lines per ranked candidate plus an `info string tacktixs ...` line carrying `p_human`, `difficulty`, `expected_score`; the spec permits free-text `info string`, and GUIs ignore tokens they do not know.
- Ship a compliance check: fastchess has `--compliance ENGINE_PATH` ([fastchess README](https://github.com/Disservin/fastchess)).

---

## 5. Testing and strength measurement

### 5.1 Perft reference values ([CPW Perft Results](https://www.chessprogramming.org/Perft_Results))

| Position | FEN | Depth: nodes |
|---|---|---|
| Start | `rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR w KQkq - 0 1` | 1: 20; 2: 400; 3: 8,902; 4: 197,281; 5: 4,865,609; 6: 119,060,324; 7: 3,195,901,860; 8: 84,998,978,956 |
| 2 (Kiwipete) | `r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq -` | 1: 48; 2: 2,039; 3: 97,862; 4: 4,085,603; 5: 193,690,690; 6: 8,031,647,685 |
| 3 | `8/2p5/3p4/KP5r/1R3p1k/8/4P1P1/8 w - - 0 1` | 1: 14; 2: 191; 3: 2,812; 4: 43,238; 5: 674,624; 6: 11,030,083; 7: 178,633,661; 8: 3,009,794,393 |
| 4 | `r3k2r/Pppp1ppp/1b3nbN/nP6/BBP1P3/q4N2/Pp1P2PP/R2Q1RK1 w kq - 0 1` | 1: 6; 2: 264; 3: 9,467; 4: 422,333; 5: 15,833,292; 6: 706,045,033 |
| 5 | `rnbq1k1r/pp1Pbppp/2p5/8/2B5/8/PPP1NnPP/RNBQK2R w KQ - 1 8` | 1: 44; 2: 1,486; 3: 62,379; 4: 2,103,487; 5: 89,941,194 |
| 6 | `r4rk1/1pp1qppp/p1np1n2/2b1p1B1/2B1P1b1/P1NP1N2/1PP1QPPP/R4RK1 w - - 0 10` | 1: 46; 2: 2,079; 3: 89,890; 4: 3,894,594; 5: 164,075,551; 6: 6,923,051,137 |

Method: perft counts leaf nodes of strictly legal move trees; use `divide` to localise a bug and recurse into the mismatching branch; bulk-count at depth 1; hash-perft gives 1.5x to 4x speedup ([CPW Perft](https://www.chessprogramming.org/Perft)). Add Chess960 positions only if Chess960 is in scope (CPW has a Chess960 results page, not fetched). Cross-check unknown positions against python-chess (as a test oracle) and Stockfish `go perft`.

### 5.2 SPRT, tools, books

- **SPRT:** parameters Elo0, Elo1, alpha, beta; stop when the log-likelihood ratio crosses a bound. CPW's usage table: Stockfish STC gainer bounds [0, 2], non-regression [-1.75, 0.25]; Stockfish LTC [0.5, 2.5]; "Top 200 engines" [0, 5] / [-5, 0]; "all other engines" [0, 10] / [-10, 0] ([CPW SPRT](https://www.chessprogramming.org/Sequential_Probability_Ratio_Test)). For a young engine start at [0, 10] and tighten. CPW gives no game-count table, so test budget is **UNVERIFIED**; measure it on your own runs.
- **fastchess** (C++17, MIT): `-sprt elo0= elo1= alpha= beta= model=(normalized|logistic|bayesian)`, `-openings file= format=(epd|pgn) order=(sequential|random)`, `-concurrency`, `-tb` (Syzygy), `-pgnout`, `-recover`, `-rounds/-games`, `-repeat`, `-srand`, plus `--compliance` ([man.md](https://github.com/Disservin/fastchess/blob/master/man.md), [README](https://github.com/Disservin/fastchess)). It is the engine behind OpenBench (below). Windows use is shown in the README example (`fastchess.exe`); an explicit Windows support statement was not found (**UNVERIFIED**), but the build is plain C++17.
- **cutechess** (Qt GUI + `cutechess-cli`, GPL-3+, Qt 6.8+ to build) ([README](https://github.com/cutechess/cutechess)); the README text I retrieved does not mention SPRT, so whether `cutechess-cli` offers SPRT is **UNVERIFIED** here. Recommendation: use fastchess for automation; cutechess only as a GUI.
- **OpenBench:** "Distributed SPRT Testing Framework" (Django; fastchess-based; GPL-3.0); Reckless and akimbo cite it as the primary testing framework ([OpenBench](https://github.com/AndyGrant/OpenBench), [Reckless](https://github.com/codedeliveryservice/Reckless)). A single laptop does not need it; revisit if volunteers appear.
- **Opening suites:** `official-stockfish/books` is CC0, ships EPD/PGN, e.g. `UHO_Lichess_4852_v1.epd` (2,632,036 entries), `8moves_v3.pgn` (34,700), `startpos.epd` ([books repo](https://github.com/official-stockfish/books)). SF16.1 says its testing book is derived exclusively from the open Lichess database ([SF16.1](https://github.com/official-stockfish/Stockfish/releases/tag/sf_16.1)). Use an unbalanced-to-balanced book consistently and play each opening with both colours (fastchess `-games 2 -repeat`).

### 5.3 Measuring Elo against Stockfish levels and its caveats

- Stockfish `UCI_Elo` (1320 to 3190) is a fit to results against Stash on CCRL Blitz ([search.h](https://raw.githubusercontent.com/official-stockfish/Stockfish/master/src/search.h)); the FAQ says accurate Elo measurement is difficult and that near-100% draw rates at long time controls need unbalanced books and tens of thousands of games ([FAQ](https://official-stockfish.github.io/docs/stockfish-wiki/Stockfish-FAQ.html)). Skill-limited Stockfish plays normal moves most of the time and injects occasional blunders, so errors are unlike a weak engine's and unlike a human's (mechanism visible in `Skill::pick_best`, search.h/search.cpp); the calibration depends on time control, hardware and Stockfish version.
- **Preferred method:** keep a ladder of **anchor engines with published CCRL ratings** (e.g. Vice 1.0, Blunder 8.5.5, Crafty 25.2, Laser 1.7, Stash 37, Weiss 2.0, plus a few strong ones), play gauntlets at fixed time control and fixed single thread, and fit with BayesElo/Ordo anchored to those published values; report the result as "CCRL-anchored, 40/15-equivalent estimate +/- error". Use Stockfish `UCI_Elo` only as a cheap sanity check, and report the time control. (Method is my recommendation; CCRL's own conditions: ponder off, general book, 3-4-5 piece tablebases, i7-4770k 40/15 equivalent: [CCRL 40/15](https://computerchess.org.uk/ccrl/4040/).)
- **Rating lists:** CCRL 40/15 and Blitz (above); an engine can submit for inclusion via CCRL (not verified this session).

### 5.4 Regression, fuzzing, bench conventions

- Stockfish convention: functional changes must pass SPRT on fishtest and the commit message must carry the new `bench` node count; non-functional changes must leave bench unchanged ([CONTRIBUTING.md](https://raw.githubusercontent.com/official-stockfish/Stockfish/master/CONTRIBUTING.md) lines 41 to 47, paraphrased). Adopt the same: a `bench` command that searches a fixed position set to fixed depth and prints total nodes + NPS; CI fails on unexpected node-count change.
- Test layers (my proposal): perft suite in CI; UCI conformance via fastchess `--compliance`; fuzz `position fen ...` and `go` with random/illegal FENs and truncated commands (engine must not crash; note SF19 chooses to exit with an error message); 1000-game smoke match per release against a fixed anchor with 0 illegal moves, 0 crashes, 0 time losses; SPRT for every functional change; keep PGNs of all test games.

---

## 6. Human move modelling

### 6.1 Maia (KDD 2020) ([arXiv 2006.01855](https://arxiv.org/abs/2006.01855), [code](https://github.com/CSSLab/maia-chess))

- **Task/data:** Lichess games, Bullet and HyperBullet excluded; first 10 ply of each game and any move made with less than 30 s on the clock are discarded; nine models for 100-point bins 1100 to 1900; training sets of about 12 million games per bin (validation 120,000 per bin), drawn from Jan 2016/Apr 2017 to Nov 2019, with Dec 2019 reserved for test (roughly 500,000 positions per bin test set) ([paper text, PDF](https://arxiv.org/pdf/2006.01855)).
- **Architecture/training:** AlphaZero/Leela-style residual CNN with 6 blocks x 64 filters, policy head (cross-entropy) + value head (MSE) equally weighted; batch 1024, 400,000 steps, lr 0.01 with burn-in and two 10x drops from step 200,000; a 24-block x 320-filter network gave only "a small performance boost at a significant" cost (same PDF). Maia-2's paper states each Maia-1 expert has 10.3M parameters (92M for all nine).
- **Rating conditioning:** none inside a model: **one model per rating bin**, trained only on games where both players are in that bin.
- **Accuracy:** Maia models range from 46% (1900-trained on 1100 players) up to "over 52%" top-1 move matching; Stockfish at any depth and Leela peak at about 46% and are flat across skill (same PDF).
- **Blunder prediction:** blunder = move that lowers the mover's win probability by >= 10 percentage points (Stockfish depth-15 eval mapped to empirical win rates); trained on games with Stockfish evals (10% of games), 182M blunders vs 272M non-blunders; random forest 56.4% (board only) / 63% (with metadata), residual CNN up to 71.7% (same PDF). Metadata includes player ratings and percentage of time remaining.
- **Licence:** code GPL-3.0; weights shipped as Lc0 `.pb.gz`, run through `lc0 ... go nodes 1` ([repo README](https://github.com/CSSLab/maia-chess)).

### 6.2 Maia-2 (NeurIPS 2024) ([arXiv 2409.20553](https://arxiv.org/abs/2409.20553), [code](https://github.com/CSSLab/maia2))

- **Architecture:** ResNet board encoder (12 backbone blocks) + **skill-aware attention** fusing categorical rating embeddings of the **active player and the opponent** (embedding dim 128; rating bins of 100 from <1100 up to >=2000) with the position; three heads: policy (move), auxiliary (multi-hot legal moves; piece moved/captured, from/to squares, gives-check), value (outcome -1/0/1); equal loss weighting; 23.3M parameters; batch 8192 positions, lr 1e-4, weight decay 1e-5; min ply 10, max 300, 30 s remaining-time threshold; Rapid games only ([paper PDF](https://arxiv.org/pdf/2409.20553) Table 5 and text). Rating is conditioned as a categorical embedding, not a number, "because player behavior ... [is] not linearly related to their rating" (same).
- **Data:** Lichess Jan 2013 to Nov 2023 except Dec 2019; 5.14B games consumed, balanced to **168.93M games / 9.15B positions** (games between unequal ratings are deliberately over-sampled); Maia-2subset (Maia-1's data) 930M consumed / 21.31M games / 1.18B positions (same PDF, Table 7).
- **Accuracy (Maia-1 test set, top-1, Skilled/Advanced/Master/Avg):** Maia-2 51.72 / 54.15 / 53.87 / **53.25**; Maia-1 1500 50.79 / 52.61 / 50.76 / 51.39; Maia-1 1900 average 51.32; Leela 3200 average 44.00; Stockfish about 38 to 40; Maia-2 beats Maia-1 by 1.9 points, ~73% attributed to architecture, ~27% to data; on a 100K-position grounded set Maia-2 treats 27% of positions monotonically in skill vs 1% for Maia-1 (same PDF).
- **Reproduction cost:** the README default trains May 2018 to Nov 2023 for three epochs at batch 8192; it states no GPU count or hours, and I found none in the paper text (**UNVERIFIED** compute) ([README](https://github.com/CSSLab/maia2)). Licence MIT (code and weights); Maia-3 is newer ([README](https://github.com/CSSLab/maia2)).

### 6.3 Newer work to be aware of (benchmarks are not comparable across papers)

- **Maia-3 / Chessformer** (ICLR 2026, arXiv 2605.19091): encoder-only transformer with one token per square and Geometric Attention Bias; "MAIA3 reaches 57.1%" move matching "with fewer than a quarter of the parameters"; released sizes 5M, 23M, 79M; UCI options `Elo`, `SelfElo`, `OppoElo`; **AGPL-3.0 including weights**; training code/data not in the inference repo ([arXiv](https://arxiv.org/abs/2605.19091), [repo](https://github.com/CSSLab/maia3)).
- **Allie** (arXiv 2410.03893): models human moves, pondering time and resignation; a learned per-position reward drives a time-adaptive MCTS; vs players rated 1000 to 2600 its adaptive search keeps an average skill gap of 49 Elo ([arXiv](https://arxiv.org/abs/2410.03893)). Peer-review status per the page: not indicated.
- **Otter** (arXiv 2608.05206, single-author preprint, not peer reviewed): 15.3M parameters, history of last 20 moves, time-control module, 6.1B positions from 117M Lichess rapid games, **30 days on a single T4 GPU**, 55.23% top-1, 90.95% top-5, peak 57.38% in the 1900 to 1999 bracket ([arXiv](https://arxiv.org/abs/2608.05206)). This is the only source I found that states a single-GPU budget for this task.

### 6.4 Training an equivalent on one 8 GB GPU (my estimate, anchored to the above)

- Model size: 15 to 25M parameters (Maia-2: 23.3M; Otter: 15.3M). Use bf16/fp16 autocast, batch 1024 to 2048 with gradient accumulation to emulate 8192; the 8 GB limit is not binding for these sizes, but peak memory at batch 8192 for Maia-2 is **UNVERIFIED**; profile it.
- Data budget: Otter's 6.1B positions on a T4 took 30 days; a 1B-position budget is roughly 5 days at similar throughput (linear extrapolation, my estimate; laptop RTX 5050 throughput vs T4 is **UNVERIFIED**). Maia-1 used about 410M samples per model (400,000 x 1024). A practical v1: 1 to 2B positions of Rapid (and Blitz) games, 1000 to 2200 range, with both-player rating embeddings, optional time-control embedding and clock features.
- Conditioning for TACKTIXS: categorical rating embeddings for self and opponent (Maia-2 recipe) + a time-control/rating-pool embedding (Maia-2 notes Lichess ratings of different game types are not comparable: "a rating of 1800 in Rapid is significantly weaker than a rating of 1800 in Blitz") + optional clock fraction (Maia-1 blunder model used percentage of time remaining; Otter has a time module).

### 6.5 The Lichess open database

- **Licence:** CC0-1.0 per the Lichess-owned Hugging Face dataset card ([HF card](https://huggingface.co/datasets/Lichess/standard-chess-games)); the same card says the underlying data come from the monthly dumps. I could not load [database.lichess.org](https://database.lichess.org/) from this network (TLS connection resets) so the licence wording there is **UNVERIFIED**; a mirror also says CC0 ([DataHub mirror](https://datahub.io/commons/lichess-database)). The exporter code is AGPL-3.0 ([lichess-org/database](https://github.com/lichess-org/database)), which does not cover the data.
- **Format:** monthly `lichess_db_standard_rated_YYYY-MM.pgn.zst` (PGN compressed with Zstandard); filename pattern from loaders and the Maia-2 fetch script ([maia2 README](https://github.com/CSSLab/maia2)). Headers include `WhiteElo`/`BlackElo` (Glicko-2), `TimeControl` like `600+8`, `Event`, `Termination`; `%clk` clock comments since April 2017; about 6% of games carry Stockfish `%eval` comments (always from White's perspective) ([HF card](https://huggingface.co/datasets/Lichess/standard-chess-games)).
- **Size:** HF parquet mirror: about 6.77 billion standard rated games, 4.94 TB, partitioned `year=/month=`; "work in progress", UCI-move column planned ([HF card](https://huggingface.co/datasets/Lichess/standard-chess-games)). Mirror figures (secondary): November 2026 file about 31 GB compressed with about 95 million games; about 8.4B rated standard games since January 2013 ([DataHub](https://datahub.io/commons/lichess-database)); decompressed PGN size and ratio were not stated (**UNVERIFIED**).
- **Filtering (verified building blocks):** Maia-2's pipeline keeps games with the exact `Rated` marker and `Rapid` or `Blitz` in the Event, drops BOT players and games without per-move clocks ([maia2 README](https://github.com/CSSLab/maia2)). Lichess speed classes by estimated duration in seconds: UltraBullet 0 to 29, Bullet 30 to 179, Blitz 180 to 479, Rapid 480 to 1499, Classical 1500 to 21599 ([scalachess Speed.scala](https://github.com/lichess-org/scalachess/blob/master/core/src/main/scala/Speed.scala)); how estimated duration is computed from base+increment was not shown (**UNVERIFIED**; commonly base + 40 x increment).
- **Cheaper route:** use the HF parquet partitions with predicate push-down on `WhiteElo`, `BlackElo`, `TimeControl`, `Event`, then parse only `movetext` for selected games; avoid decompressing months of PGN. I could not measure parse speed; benchmark `pgn-reader` (Rust, GPL-3.0+, usable as an offline tool), python-chess (v2.0 claims ~25% faster PGN parsing) and a custom SAN parser on one month before choosing.
- **Evaluations:** 416,442,401 positions (HF card), CC0, fields `fen, line, depth, knodes, cp, mate`, user-browser Stockfish at various depths, updated monthly ([HF card](https://huggingface.co/datasets/Lichess/chess-position-evaluations)). Only ~6% of games carry evals, so a blunder/difficulty labeller needs either this subset (Maia-1 used the 10% annotated games) or your own engine to label positions.
- **Disk/time:** with about 800 GB free, store 3 to 6 months of parquet/PGN (150 to 400 GB at the ~31 GB/month rate, if mirror figures hold) plus an on-disk token/array cache, and keep large data outside the OneDrive folder to avoid sync traffic (my recommendation). Preprocessing time is **UNVERIFIED**; measure on one month first.

### 6.6 Blunder probability, difficulty, opponent-aware move choice

- **Difficulty vs skill vs time:** analysing millions of games with tablebase ground truth, Anderson, Kleinberg and Mullainathan find "features measuring the inherent difficulty of a position are substantially more predictive of errors than features based on skill or time" (KDD 2016; defines blunder potential as the share of moves that are blunders) ([arXiv 1606.04956](https://arxiv.org/abs/1606.04956)).
- **Blunder models:** Maia-1 blunder classifier (above); a ResNet with player metadata reached 71.7% ([arXiv 2006.01855 PDF](https://arxiv.org/pdf/2006.01855)). Puzzle difficulty prediction as a rating-regression problem: GlickFormer, 4M+ puzzles ([arXiv 2410.11078](https://arxiv.org/abs/2410.11078)). A 2026 preprint finds engine-equal opening positions have reproducible human outcome skews with median |delta| about 0.018 (about two percentage points of White score) ([arXiv 2607.25655](https://arxiv.org/abs/2607.25655)); that is the closest evidence on how big practical-chance effects can be, and it is small.
- **Opponent-model search (the classic practical-chances machinery):** M* generalises minimax with a model of the opponent's evaluation and search depth and has an alpha-beta-style pruning variant `ab*` ([Carmel & Markovitch](https://aaai.org/?p=75745), [learning opponent depth](https://aaai.org/?p=69167)); **probabilistic opponent-model (PrOM) search** (Donkers, Uiterwijk, van den Herik) beat alpha-beta at equal depth in LOA tournaments, while plain OM search "sometimes did disastrously"; its cost grows quickly with depth ([Maastricht record](https://cris.maastrichtuniversity.nl/en/publications/probabilistic-opponent-model-search/)). Allie's time-adaptive MCTS with a human-policy prior is the modern chess instance ([arXiv 2410.03893](https://arxiv.org/abs/2410.03893)).

**Design implication (proposal):** Human Mode = (1) candidate set from the engine (MultiPV, K about 5 to 10, within an engine-score margin); (2) a depth-limited expectimax where **opponent nodes** are weighted by the rating-conditioned human policy (Maia-2-style, opponent rating = `OppoElo`) and **own future nodes** are weighted by the player's own rating-conditioned policy (this is how "how hard the move is for the player" enters: a move whose key follow-up has low `p_human` loses expected score); (3) leaf values from engine WDL mapped to expected score by an empirical calibration table per rating band built from Lichess game outcomes (Maia-1 used such a lookup from centipawns to win probability); (4) ranking by expected score, reporting `p_human`, blunder risk and difficulty as explanation fields. No reinforcement learning needed.

**Acceptance test design (proposal):** to avoid circularity (model graded by itself), test against opponents drawn from a **different** model than the one used for ranking, e.g. Maia-2 (MIT) as the referee and the owner's model for ranking, and vice versa, plus a held-out observational check on real games (do players who chose the recommended move score more than those who chose the engine's top move, controlling for rating and eval). Sample size, my arithmetic: to resolve a 1-point score difference between two arms (score variance about 0.25 per game) you need about 20,000 games per arm for a 2-sigma result; paired openings and common random numbers reduce this.

---

## 7. Licensing (not legal advice)

**Texts:** Stockfish is GPL-3.0 ([Copying.txt](https://raw.githubusercontent.com/official-stockfish/Stockfish/master/Copying.txt)); its README: "whenever you distribute Stockfish in some way, you MUST always include the license and the full source code (or a pointer to where the source code can be found) to generate the exact binary you are distributing. If you make any changes to the source code, these changes must also be made available under GPL v3" ([README](https://raw.githubusercontent.com/official-stockfish/Stockfish/master/README.md)). Lc0 is GPL-3.0-or-later with a section-7 additional permission for linking NVIDIA CUDA/cuDNN ([Lc0 README](https://raw.githubusercontent.com/LeelaChessZero/lc0/master/README.md), [COPYING](https://raw.githubusercontent.com/LeelaChessZero/lc0/master/COPYING)).

**(a) Reading source for ideas vs copying code.**
- Copyright "does not extend to any idea, procedure, process, system, method of operation, concept, principle, or discovery" ([17 U.S.C. 102(b)](https://www.law.cornell.edu/uscode/text/17/102)) (US law; other jurisdictions differ). Techniques like null-move pruning, LMR, SEE, NNUE structure are described in public literature and CPW; implementing them from the description is not copying.
- Copying code, or translating it line by line, creates a derivative work and pulls the engine under GPL-3.0+. Copying tables of tuned constants or the NNUE feature-index/quantisation code verbatim is the grey zone; the legal status of tuned numeric constants is **UNVERIFIED**.
- **Safe practice:** write from the CPW/paper description; keep a dated "clean-room log" (idea, source URL, your own implementation commit); derive your own constants by tuning (Texel/SPSA) rather than copying; do not paste snippets from search.cpp. Stockfish's own list of techniques (section 1.1) can be used as a checklist.

**(b) Reusing Stockfish nets or data.**
- Stockfish README: its nets are "trained on data provided by the Leela Chess Zero project ... made available under the Open Database License (ODbL)" ([README](https://raw.githubusercontent.com/official-stockfish/Stockfish/master/README.md)). It does not state a licence for the `.nnue` files themselves; a Debian packaging file says CC0, which is a packager's reading, not an upstream statement (**UNVERIFIED**). A net is only usable by an engine that implements the exact architecture, feature indexing and quantisation, which is the part tied to GPL code. **Recommendation: do not reuse Stockfish nets**; you are training your own anyway.
- Stockfish training data on Hugging Face (`official-stockfish/master-binpacks`, `master-smallnet-binpacks`, `fishtest_pgns`) shows no licence on the org page ([HF org](https://huggingface.co/official-stockfish)): **UNVERIFIED**, treat as not reusable. Because it derives from Lc0 data it inherits ODbL terms.
- Output of a GPL program is not covered by its licence "in general" ([GNU FAQ](https://www.gnu.org/licenses/gpl-faq.html#WhatCaseIsOutputGPL)); labelling positions with Stockfish therefore does not by itself make your data/net GPL, but it conflicts with the "from scratch" intent and with data-provenance hygiene; the owner should decide explicitly. The Lichess eval database (CC0, Stockfish-generated) avoids the question.

**(c) Lc0 networks and data.**
- Lc0 code: GPL (above). The Lc0 README makes **no statement** on the licence of network weights ([README](https://raw.githubusercontent.com/LeelaChessZero/lc0/master/README.md)): UNVERIFIED; do not embed or redistribute Lc0 nets without checking each net's provenance.
- Lc0 training data: ODbL 1.0; individual contents under the Database Contents License ([LICENSE.txt](https://storage.lczero.org/files/training_data/LICENSE.txt), [Lc0 blog](https://lczero.org/blog/2021/06/the-importance-of-open-data/)). ODbL text: using the database to create a "Produced Work" does not need the 4.2 notice but if you "Publicly Use a Produced Work" you must include a notice that content came from the database and is available under the ODbL (s4.3); share-alike (s4.4) applies to Derivative Databases, not to Produced Works (s4.5(b)), and internal use is outside share-alike (s4.5(c)) ([ODbL 1.0 text](https://opendatacommons.org/licenses/odbl/odbl-10.txt)). Whether a trained network is a "Produced Work" or something else is untested (**UNVERIFIED**, ask counsel if you ship an Lc0-trained net). Never commit or redistribute the data itself without ODbL terms.
- Maia/Maia-2/Maia-3: Maia-1 GPL-3.0, Maia-2 code+weights MIT, Maia-3 AGPL-3.0 with weights ([maia-chess](https://github.com/CSSLab/maia-chess), [maia2](https://github.com/CSSLab/maia2), [maia3](https://github.com/CSSLab/maia3)). Because you train your own, only the ideas are needed; if you reuse Maia-2 code, keep the MIT notice; avoid copying Maia-3 code into a permissively-licensed or closed project; use any of these weights only as **test referees**.

**(d) Distributing binaries that bundle or call these.**
- GNU FAQ: an "aggregate" of separate programs on the same medium is allowed; the line between one program and two is about mechanism and semantics of communication; "pipes, sockets and command-line arguments are communication mechanisms normally used between two separate programs"; same executable or shared address space "definitely"/"almost surely" means one combined program; intimate exchange of complex internal data structures could still make it one program ([GNU FAQ MereAggregation](https://www.gnu.org/licenses/gpl-faq.html#MereAggregation)).
- Consequences: (i) invoking `stockfish.exe` or `lc0.exe` over UCI as a separate process (e.g. as a reference opponent in tests) is normally fine; if you **ship** the binary you must ship the licence and offer the source; (ii) linking Stockfish/Lc0 code into your process, or copying it, makes your engine GPL-3.0+; (iii) GPL **libraries** (python-chess, shakmaty, pgn-reader) in the shipped engine would force GPL on it, but are fine in offline tooling; (iv) your own from-scratch code may use any licence, provided it contains no copied GPL code. Choose the licence deliberately (MIT/Apache for permissive; GPL-3.0 if the owner wants community contributions compatible with Stockfish-ecosystem tooling; AGPL-3.0 is what Reckless and Viridithas chose).

**Plain statement of what is safe for an independent from-scratch engine:** implementing published techniques from CPW/papers; training on CC0 Lichess data (games and evals); using Maia-2 (MIT) and Lichess data; running Stockfish/Lc0 as external processes for testing; using OpenBench/fastchess as tools. **Not safe:** copying Stockfish/Lc0 code or constants wholesale; linking their code; shipping their nets or the HF binpacks as your own assets without checking terms; embedding GPL libraries in a non-GPL engine.

---

## 8. Risks and milestones

### 8.1 Top risks (with evidence)

| # | Risk | Evidence | Mitigation |
|---|---|---|---|
| R1 | Scope/expectation: "Stockfish level" is unreachable | 178.8M CPU-hours, 10.1B games, hundreds of billions of training positions; SF improves about 80 Elo/year; top-3 independent engine took ~3 years with a test farm | Reword goal to a measured CCRL-anchored target; publish gap statement |
| R2 | NNUE training compute/storage | nnue-pytorch: 16 GB RAM, 8 GB VRAM "tight", >800 GB data; nettest: 4 to 5 days on a high-end GPU; laptop has 15.1 GB RAM and ~800 GB free | Small network first (768 -> 256..1024 x2 -> 1), bullet, subset data, measure throughput early |
| R3 | Data generation cost and tedium | akimbo: "hundreds of hours of compute, and got incredibly tedious" | Start from CC0 Lichess evals + own relabelling; automate datagen loop; accept slower iteration |
| R4 | Test throughput on one laptop | 8 cores/16 threads; SPRT needs thousands of games; Stockfish tests with 10+ billion games | Use fastchess concurrency, short TCs, tight-but-realistic SPRT bounds, regress only on meaningful changes |
| R5 | Human Mode acceptance test may be hard to win or statistically underpowered | practical-chance skew about 2 pp in engine-equal positions; need ~20,000 games per arm for 1 pp (my arithmetic) | Pre-register test, choose positions where engine eval is near-equal and complex, use paired designs |
| R6 | Circularity and model bias | Maia/Maia-2 predict modal moves: top-1 ceiling ~50 to 57%; one preprint says its model underpredicts blunders (search-snippet claim from arXiv 2608.05206, **UNVERIFIED** in paper text) | Independent referee model; observational validation on real games; report calibration |
| R7 | Rating-scale mismatch | Lichess Glicko-2 pools differ by time control; UCI_Elo is CCRL Blitz-anchored; CCRL is not FIDE/Lichess | Explicit scale metadata everywhere; pool-specific models; no cross-scale claims |
| R8 | Licence contamination | shakmaty, python-chess, pgn-reader all GPL; Stockfish/Lc0 code GPL | Own movegen, clean-room log, GPL libs tooling-only, decide the project's own licence early |
| R9 | Toolchain churn on Blackwell/Windows | Blackwell first supported in PyTorch 2.7; CUDA 13.5 now current; laptop sm_120 not listed on NVIDIA page; bullet needs CUDA Toolkit + `CUDA_PATH` | Pin versions; day-one smoke test of `torch.cuda` + a bullet build; keep CPU fallback |
| R10 | Data access/volume | database.lichess.org unreachable from this network (TLS reset); ~31 GB/month compressed | Use the HF parquet mirror; verify access before planning; store data off OneDrive |
| R11 | Search-correctness bugs and time losses | perft only catches movegen; search bugs show up as lost games | SPRT regression, bench signature, 1000-game smoke gauntlets |
| R12 | Solo-dev bandwidth: two products (engine + human model) | akimbo ~15 months from first release to 3583 Blitz; Reckless ~3 years to top 3 | Strict milestone gating; Human Mode v1 can initially use any engine candidates from a weaker TACKTIXS build |

### 8.2 Milestone ladder with measurable exit criteria

CCRL numbers are 40/15-equivalent, single thread, measured by anchor gauntlet (5.3). Targets are estimates drawn from the engine histories cited above; the first-attempt NNUE target is deliberately conservative relative to akimbo.

| # | Milestone | Exit criteria | Realistic target |
|---|---|---|---|
| M0 | Toolchain and repo | Rust (or C++) build, CI runs, fastchess + books + one anchor engine installed, GPU smoke test (`torch.cuda.is_available()`, arch list shows Blackwell) | n/a |
| M1 | Correct movegen | All 6 CPW positions match to the depths in 5.1 incl. start depth 6 (119,060,324) and Kiwipete depth 5 (193,690,690); `divide` tool | n/a |
| M2 | Legal UCI engine | Passes `fastchess --compliance`; 1000 games vs a weak anchor (Vice 1.0, 1997) with 0 illegal moves/crashes/time losses | any rating |
| M3 | Baseline search + eval | Alpha-beta, ID, qsearch, TT, MVV-LVA, material+PST | ~1800 to 2200 (Vice 1997, Blunder 5.0 2080) |
| M4 | Modern search + tuned HCE | PVS, NMP, LMR, history, aspiration, tuned eval; SPRT-gated; bench in CI | ~2700 to 3000 (Blunder 8.0 2674; akimbo 0.5.0 3026) |
| M5 | First NNUE | Own trainer pipeline works end to end; net beats M4 HCE by SPRT with >= +150 Elo | ~3100 to 3400 (akimbo NNUE 3335) |
| M6 | Iterated NNUE + SMP | Datagen -> train -> test loop automated; buckets/SCReLU/bigger L1; Lazy SMP | ~3350 to 3550; first honest published Elo vs anchors |
| M7 | Human model v1 | Own Maia-style model on Lichess data; top-1 on Maia test set >= Maia-1 band (about 51 to 52% for 1100 to 1900) and ideally approaches Maia-2's 53.25% macro-avg; calibration plot per rating band | 51 to 53% top-1 (Maia-1 over 52% peak; Maia-2 53.25%) |
| M8 | Human Mode v1 | Expectimax re-ranking with self and opponent models; blunder/difficulty heads | beats "engine top move" baseline in a pre-registered simulated match vs an independent referee model (score difference with 95% CI above 0; plan >= 20,000 games per arm) |
| M9 | UCI integration and release | Human Mode options (section 4), GUI-tested, docs, licence file, reproducible build | study/analysis use only |
| Stretch | Threat/pair features, bigger nets | SPRT-positive additions | +50 to 150 over M6 (speculative) |

---

## 9. Sources (consolidated)

**Stockfish / fishtest / NNUE**
- Stockfish releases: https://github.com/official-stockfish/Stockfish/releases (sf_19, sf_18, sf_17, sf_16.1, sf_14); latest API https://api.github.com/repos/official-stockfish/Stockfish/releases/latest
- Stockfish source: https://raw.githubusercontent.com/official-stockfish/Stockfish/master/src/search.cpp, .../search.h, .../history.h, .../engine.cpp, .../src/nnue/nnue_architecture.h, .../README.md, .../Copying.txt, .../CONTRIBUTING.md
- Fishtest CPU contributors: https://raw.githubusercontent.com/official-stockfish/Stockfish/master/Top%20CPU%20Contributors.txt
- Stockfish FAQ: https://official-stockfish.github.io/docs/stockfish-wiki/Stockfish-FAQ.html
- Introducing NNUE (2020): https://stockfishchess.org/blog/2020/introducing-nnue-evaluation/
- nnue-pytorch: https://github.com/official-stockfish/nnue-pytorch ; NNUE doc https://official-stockfish.github.io/docs/nnue-pytorch-wiki/docs/nnue.html ; training doc https://official-stockfish.github.io/docs/nnue-pytorch-wiki/docs/training.html ; architecture history https://raw.githubusercontent.com/official-stockfish/nnue-pytorch/master/docs/nnue_architecture_history.md
- nettest: https://github.com/vondele/nettest ; Stockfish HF org: https://huggingface.co/official-stockfish ; books: https://github.com/official-stockfish/books
- bullet: https://github.com/jw1912/bullet (docs https://raw.githubusercontent.com/jw1912/bullet/main/docs/2-getting-started.md, .../3-data.md)

**Chess Programming Wiki**
- https://www.chessprogramming.org/Perft , /Perft_Results , /Magic_Bitboards , /BMI2 , /Transposition_Table , /Null_Move_Pruning , /Late_Move_Reductions , /Singular_Extensions , /Lazy_SMP , /NNUE , /Sequential_Probability_Ratio_Test , /Texel's_Tuning_Method , /Alpha-Beta , /Move_Ordering (not retrievable this session) , /Stash , /Weiss

**Rating lists / engines**
- CCRL 40/15: https://computerchess.org.uk/ccrl/4040/ ; CCRL Blitz: https://computerchess.org.uk/ccrl/404/
- akimbo: https://github.com/jw1912/akimbo ; Blunder: https://github.com/deanmchris/blunder ; Reckless: https://github.com/codedeliveryservice/Reckless ; Viridithas: https://github.com/cosmobobak/viridithas ; Berserk: https://github.com/jhonnold/berserk ; Stash: https://github.com/mhouppin/stash-bot ; pawnocchio: https://github.com/JonathanHallstrom/pawnocchio
- GitHub repo metadata (language/licence): https://api.github.com/repos/<owner>/<repo> for each of the above

**Tools and libraries**
- fastchess: https://github.com/Disservin/fastchess (man.md https://github.com/Disservin/fastchess/blob/master/man.md) ; cutechess: https://github.com/cutechess/cutechess ; OpenBench: https://github.com/AndyGrant/OpenBench
- PyTorch 2.7 blog: https://pytorch.org/blog/pytorch-2-7/ ; PyPI torch: https://pypi.org/pypi/torch/json ; CUDA wheel index: https://download.pytorch.org/whl/cu132/torch/ ; CUDA release notes: https://docs.nvidia.com/cuda/cuda-toolkit-release-notes/index.html ; CUDA GPUs: https://developer.nvidia.com/cuda-gpus
- python-chess: https://github.com/niklasf/python-chess (README, CHANGELOG) ; shakmaty: https://github.com/niklasf/shakmaty ; crates.io API for shakmaty, pgn-reader, cozy-chess, pyo3 ; maturin: https://pypi.org/project/maturin/

**UCI**
- https://www.wbec-ridderkerk.nl/html/UCIProtocol.html

**Human modelling and data**
- Maia (KDD 2020): https://arxiv.org/abs/2006.01855 , https://arxiv.org/pdf/2006.01855 ; https://github.com/CSSLab/maia-chess
- Maia-2 (NeurIPS 2024): https://arxiv.org/abs/2409.20553 , https://arxiv.org/pdf/2409.20553 ; https://github.com/CSSLab/maia2
- Chessformer / Maia-3: https://arxiv.org/abs/2605.19091 ; https://github.com/CSSLab/maia3
- Allie: https://arxiv.org/abs/2410.03893 ; Otter: https://arxiv.org/abs/2608.05206 ; Anderson et al. 2016: https://arxiv.org/abs/1606.04956 ; GlickFormer: https://arxiv.org/abs/2410.11078 ; Park 2026: https://arxiv.org/abs/2607.25655
- Opponent-model search: https://aaai.org/?p=75745 , https://aaai.org/?p=69167 , https://cris.maastrichtuniversity.nl/en/publications/probabilistic-opponent-model-search/
- Lichess data: https://huggingface.co/datasets/Lichess/standard-chess-games , https://huggingface.co/datasets/Lichess/chess-position-evaluations , https://github.com/lichess-org/database , https://github.com/lichess-org/scalachess/blob/master/core/src/main/scala/Speed.scala , mirror https://datahub.io/commons/lichess-database (official page https://database.lichess.org/ not reachable from this network)

**Licensing**
- GNU GPL FAQ: https://www.gnu.org/licenses/gpl-faq.html ; 17 U.S.C. 102: https://www.law.cornell.edu/uscode/text/17/102 ; ODbL 1.0: https://opendatacommons.org/licenses/odbl/odbl-10.txt ; Lc0: https://github.com/LeelaChessZero/lc0 (README, COPYING) ; Lc0 data licence: https://storage.lczero.org/files/training_data/LICENSE.txt ; Lc0 open-data post: https://lczero.org/blog/2021/06/the-importance-of-open-data/

---

## 10. Unverified / open questions

1. **Official Lichess database page** (database.lichess.org) could not be loaded (TLS resets from this network); its exact licence wording, per-month sizes, and the eval-database count are unconfirmed. CC0 is confirmed only via the Lichess-owned Hugging Face dataset cards and a mirror. Eval-DB position count is inconsistent across sources (about 395M, 416M, 419M).
2. **Decompressed PGN size, PGN parse throughput and preprocessing time** per Lichess month: no primary figure; benchmark before planning.
3. **Laptop RTX 5050 specifics:** compute capability (NVIDIA's page lists only the desktop part), training throughput vs the "high-end GPU" in nettest, whether the PyPI Windows cp312 torch wheel is CPU-only, and Maia-2 peak memory at batch 8192.
4. **Maia-2 training compute** (GPU count/hours) is not stated in the paper text or README; Maia-3 training data/compute not in the inference repo; Allie's venue and parameter count not on its arXiv page.
5. **Per-technique Elo gains** for search features: CPW quotes none; the ordering in 1.4 is partly judgment. No primary head-to-head Rust vs C++ NPS evidence.
6. **How a modest-GPU NNUE trained on CC0 Lichess evals compares** with a self-play-generated one: no source; needs an experiment.
7. **Stockfish `.nnue` network licence** (Debian says CC0; upstream README is silent), licence of Stockfish HF binpacks, Lc0 network weights licence, whether a net trained on ODbL data is a "Produced Work": all untested/unstated. Legal status of copying tuned constants is untested.
8. **Lichess `estimateTotalSeconds` formula** (commonly base + 40 x increment) not confirmed; cutechess-cli SPRT support not confirmed from the fetched README; fastchess Windows build statement not confirmed; SPRT expected game counts not in CPW.
9. **Otter's claim of underpredicting blunders** is from a search-result summary of arXiv 2608.05206, not read in the paper; Otter is a single-author preprint.
10. **CCRL-to-Lichess/FIDE rating conversion:** no primary source tying CCRL engine Elo to human Elo or Lichess ratings; "far stronger than any human" for a ~3300 CCRL engine is plausible but not sourced. Stockfish's FAQ states only that Stockfish is stronger than any human.
11. **`python-chess` PyPI name 1.999** meaning (shim?) and whether CPW's Chess960 perft table covers needs; CPW Move Ordering page and CCRL submission rules not fetched.
12. **Akimbo README anomaly:** 1.0.0 CCRL 40/15 listed as 2474 vs 3473 on the live list; treated as a typo.
