#!/usr/bin/env python3
"""One command for the self-play loop: generate data, train a candidate, test it, promote it.

    python selfplay_loop.py --run-dir C:\\data\\tacktixs\\loop\\run1 [--generations 1] [options]

Each generation lives in `<run-dir>/gen-NNN/` and goes through four stages. A stage whose
output already exists is skipped, so an interrupted run resumes where it stopped:

    1. datagen   the engine (with the champion network, or the handcrafted evaluation before
                 there is one) plays itself at fixed nodes -> data/chunk-*.txt
                 (the engine itself skips finished chunks)
    2. prepare   chunks -> bullet format, shuffled              -> train.bullet
    3. train     bullet on the GPU, wrapped for the engine      -> candidate.nnue
    4. match     SPRT, candidate against the champion           -> result.json

Promotion rule: the candidate becomes the champion if and only if the SPRT accepts H1, that
is, it is shown to be at least `--elo1` Elo stronger than the champion (default H0: no gain,
H1: +10 Elo, alpha = beta = 0.05, time control 10+0.1, at most `--max-games` games). A match
that rejects H0 or runs out of games without deciding does not promote. The champion is
`<run-dir>/champion.nnue`, described by `champion.json`. An interrupted match restarts from
its first game.

The first champion is whichever candidate first beats the handcrafted evaluation. Elo here is
self-play between two versions of one engine, not a CCRL, UCI_Elo or Lichess rating.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

DATA = Path(r"C:\data\tacktixs")
HERE = Path(__file__).resolve().parent
CUDA_DEFAULT = r"C:\Program Files\NVIDIA GPU Computing Toolkit\CUDA\v13.5"


# --- decisions -------------------------------------------------------------------------


def parse_match(text: str) -> dict:
    """Read a fastchess SPRT report: verdict ("H1", "H0" or "inconclusive"), Elo, games."""
    games = re.findall(r"^Games: (\d+)", text, re.M)
    if not games:
        raise ValueError("no result in the match output")
    elo = re.findall(r"^Elo: ([-+\w.]+) \+/- ([-+\w.]+)", text, re.M)
    verdict = re.search(r"H([01]) was accepted", text)
    return {
        "verdict": f"H{verdict.group(1)}" if verdict else "inconclusive",
        "elo": float(elo[-1][0]) if elo else math.nan,
        "error": float(elo[-1][1]) if elo else math.nan,
        "games": int(games[-1]),
    }


def should_promote(result: dict) -> bool:
    return result["verdict"] == "H1"


def next_generation(run_dir: Path) -> int:
    """The generation to work on: the first without a result."""
    n = 1
    while (run_dir / f"gen-{n:03d}" / "result.json").exists():
        n += 1
    return n


def champion(run_dir: Path) -> Path | None:
    path = run_dir / "champion.nnue"
    return path if path.exists() else None


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def promote(run_dir: Path, generation: int, candidate: Path, result: dict) -> None:
    shutil.copyfile(candidate, run_dir / "champion.nnue.part")
    os.replace(run_dir / "champion.nnue.part", run_dir / "champion.nnue")
    record = {
        "generation": generation,
        "sha256": sha256(candidate),
        "bytes": candidate.stat().st_size,
        "match": result,
    }
    (run_dir / "champion.json").write_text(json.dumps(record, indent=2))


# --- stages ----------------------------------------------------------------------------


def run(cmd: list[str], log: Path, env: dict | None = None) -> str:
    """Run a command, saving its output to `log` as well as returning it."""
    print("  $", " ".join(str(c) for c in cmd), flush=True)
    done = subprocess.run(
        [str(c) for c in cmd], capture_output=True, text=True, env=env, errors="replace"
    )
    log.write_text(done.stdout + done.stderr)
    if done.returncode != 0:
        raise SystemExit(f"command failed ({done.returncode}), see {log}")
    return done.stdout


def stage_datagen(args, gen: Path, net: Path | None) -> None:
    cmd = [
        args.engine, "datagen", "--out", gen / "data", "--games", args.games,
        "--chunk-games", args.chunk_games, "--nodes", args.nodes, "--threads", args.threads,
        "--seed", args.seed + int(gen.name[4:]), "--hash", 16,
    ]
    if net:
        cmd += ["--net", net]
    print(f"[datagen] {args.games} games at {args.nodes} nodes with "
          f"{'the champion network' if net else 'the handcrafted evaluation'}")
    out = run(cmd, gen / "datagen.log")
    print("  " + out.strip().splitlines()[0])


def stage_prepare(args, gen: Path) -> Path:
    target = gen / "train.bullet"
    if target.exists():
        print("[prepare] already done")
        return target
    print("[prepare] converting and shuffling")
    text, raw = gen / "train.txt", gen / "train.raw.bullet"
    with text.open("wb") as out:
        for chunk in sorted((gen / "data").glob("chunk-*.txt")):
            with chunk.open("rb") as f:
                shutil.copyfileobj(f, out)
    run([args.bullet_utils, "convert", "--from", "text", "--input", text, "--output", raw,
         "--threads", args.threads], gen / "convert.log")
    partial = gen / "train.bullet.part"
    run([args.bullet_utils, "shuffle", "--input", raw, "--output", partial,
         "--mem-used-mb", 2000], gen / "shuffle.log")
    os.replace(partial, target)
    text.unlink()
    raw.unlink()
    return target


def stage_train(args, gen: Path, data: Path) -> Path:
    candidate = gen / "candidate.nnue"
    if candidate.exists():
        print("[train] already done")
        return candidate
    net_id = gen.name.replace("-", "")
    paths = ",".join([str(data), *args.extra_data])
    print(f"[train] {args.superbatches} superbatches, hidden {args.hidden}, wdl {args.wdl}")
    env = dict(os.environ)
    cuda = env.get("CUDA_PATH", CUDA_DEFAULT)
    env["CUDA_PATH"] = cuda
    env["PATH"] = str(Path(cuda) / "bin") + os.pathsep + env.get("PATH", "")
    run([args.trainer, paths, gen / "train", net_id, args.superbatches, args.hidden, args.wdl,
         args.buckets, args.activation], gen / "train.log", env)
    quantised = gen / "train" / f"{net_id}-{args.superbatches}" / "quantised.bin"
    out = run([sys.executable, HERE / "convert_net.py", quantised, candidate, "--hidden",
               args.hidden, "--buckets", args.buckets, "--activation", args.activation],
              gen / "convert_net.log")
    print("  " + out.strip().splitlines()[-1])
    return candidate


def stage_match(args, gen: Path, candidate: Path, net: Path | None) -> dict:
    print(f"[match] candidate against {'the champion' if net else 'the handcrafted evaluation'}"
          f", SPRT [{args.elo0}, {args.elo1}], up to {args.max_games} games")
    engine = gen / "tacktixs.exe"
    shutil.copyfile(args.engine, engine)  # both sides run the same binary
    cmd = [
        args.fastchess,
        "-engine", f"cmd={engine}", "name=candidate", f"option.EvalFile={candidate}",
        "-engine", f"cmd={engine}", "name=champion",
    ]
    if net:
        cmd.append(f"option.EvalFile={net}")
    cmd += [
        "-each", f"tc={args.tc}", "proto=uci",
        "-openings", f"file={args.openings}", "format=epd", "order=random",
        "-rounds", str(math.ceil(args.max_games / 2)), "-repeat", "-recover",
        "-sprt", f"elo0={args.elo0}", f"elo1={args.elo1}", "alpha=0.05", "beta=0.05",
        "-concurrency", str(args.match_concurrency),
        "-pgnout", f"file={gen / 'match.pgn'}",
    ]
    return parse_match(run(cmd, gen / "match.log"))


# --- driver ----------------------------------------------------------------------------


def run_generation(args, run_dir: Path, generation: int) -> dict:
    gen = run_dir / f"gen-{generation:03d}"
    (gen / "data").mkdir(parents=True, exist_ok=True)
    net = champion(run_dir)
    print(f"== generation {generation} ==", flush=True)
    stage_datagen(args, gen, net)
    data = stage_prepare(args, gen)
    candidate = stage_train(args, gen, data)
    result = stage_match(args, gen, candidate, net)
    promoted = should_promote(result)
    result.update(generation=generation, promoted=promoted, candidate_sha256=sha256(candidate),
                  against="champion" if net else "handcrafted evaluation")
    if promoted:
        promote(run_dir, generation, candidate, result)
    (gen / "result.json").write_text(json.dumps(result, indent=2))
    print(f"generation {generation}: Elo {result['elo']:+.1f} +/- {result['error']:.1f} over "
          f"{result['games']} games against the {result['against']}, SPRT {result['verdict']} "
          f"-> {'PROMOTED to champion' if promoted else 'not promoted'}")
    return result


def parse_args(argv: list[str]) -> argparse.Namespace:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--run-dir", type=Path, required=True)
    ap.add_argument("--generations", type=int, default=1)
    ap.add_argument("--engine", default=str(DATA / "target/release/tacktixs.exe"))
    ap.add_argument("--trainer", default=str(DATA / "target-trainer/release/tacktixs-trainer.exe"))
    ap.add_argument("--bullet-utils", default=str(DATA / "target-bullet/release/bullet-utils.exe"))
    ap.add_argument("--fastchess", default=str(
        DATA / "tools/fastchess/fastchess-windows-x86-64/fastchess.exe"))
    ap.add_argument("--openings", default=str(
        DATA / "tools/fastchess/fastchess-windows-x86-64/app/tests/data/openings.epd"))
    g = ap.add_argument_group("data generation")
    g.add_argument("--games", type=int, default=20000)
    g.add_argument("--chunk-games", type=int, default=200)
    g.add_argument("--nodes", type=int, default=5000)
    g.add_argument("--threads", type=int, default=max(1, (os.cpu_count() or 4) - 2))
    g.add_argument("--seed", type=int, default=0)
    t = ap.add_argument_group("training")
    t.add_argument("--superbatches", type=int, default=40)
    t.add_argument("--hidden", type=int, default=256)
    t.add_argument("--buckets", type=int, default=1, choices=[1, 8], help="output buckets")
    t.add_argument("--activation", default="screlu", choices=["screlu", "crelu"])
    t.add_argument("--wdl", type=float, default=0.25,
                   help="weight of the game result in the target (0 = score only)")
    t.add_argument("--extra-data", nargs="*", default=[],
                   help="more .bullet files to train on (they must carry real results, or "
                        "--wdl must be 0)")
    m = ap.add_argument_group("match")
    m.add_argument("--elo0", type=float, default=0.0)
    m.add_argument("--elo1", type=float, default=10.0)
    m.add_argument("--max-games", type=int, default=2000)
    m.add_argument("--tc", default="10+0.1")
    m.add_argument("--match-concurrency", type=int, default=4)
    args = ap.parse_args(argv)
    if args.extra_data and args.wdl > 0:
        ap.error("--extra-data usually has no real results (result 0.5); use --wdl 0")
    return args


def main(argv: list[str] | None = None) -> None:
    args = parse_args(sys.argv[1:] if argv is None else argv)
    args.run_dir.mkdir(parents=True, exist_ok=True)
    started = time.time()
    for _ in range(args.generations):
        run_generation(args, args.run_dir, next_generation(args.run_dir))
    best = champion(args.run_dir)
    print(f"champion: {best if best else 'none yet (nothing beat the handcrafted evaluation)'}"
          f"  [{time.time() - started:.0f}s]")


if __name__ == "__main__":
    main()
