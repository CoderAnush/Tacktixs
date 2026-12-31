"""Run a paired simulated match: arm against baseline, both facing the referee model.

For every start position (near-equal, from the referee split's games) the arm and the baseline
each play one game with the same referee random draws. One line per pair goes to
<out>/results.jsonl as it finishes, so an interrupted run resumes with the same seeds and the
same positions; <out>/manifest.json records what the run depends on; <out>/summary.json holds
the paired score difference with its 95% interval overall and per rating band.

Arms are named "engine:<depth>" (the engine's top move at that search depth) or "recommend" (the
move Human Mode's recommend() ranks first, using --opponent as its Opponent model).

Usage
-----
    python run_match.py <out dir> --referee <model.pt> --opponent <model.pt> --positions <referee arrays>
        --engine <tacktixs.exe> --net <net.nnue> [--arm engine:2] [--baseline engine:6]
        [--bands 1100 1500 1900] [--pairs-per-band 100] [--seed 1] [--workers 8]
"""
from __future__ import annotations

import argparse
import json
import multiprocessing as mp
import platform
import subprocess
import sys
import time
from pathlib import Path

import numpy as np

import recommend
import referee as ref
import simulate as sim
import uci_client

_STATE: dict = {}
ARTIFACTS = Path(__file__).resolve().parent / "artifacts"
RULE_ENDINGS = {"checkmate", "draw"}


def recommend_policy(assessor, get_rating, **options):
    """The Human Mode arm: the move `recommend()` ranks first, with both sides at the user's rating."""
    def policy(board):
        rating = get_rating()
        return recommend.recommend(board, rating, rating, assessor=assessor, **options).candidates[0].move
    return policy


def make_policy(spec: str, config: dict, engines: dict):
    kind, _, value = spec.partition(":")
    if kind == "recommend":
        import assessor as asr
        import blunder_map
        import predictor
        engine = uci_client.Engine(config["engine"], depth=config["adjudicate_depth"], eval_file=config["net"])
        engines["recommend"] = engine
        model = predictor.OpponentPredictor.from_files(Path(config["opponent"]), ARTIFACTS / "calibration.json", "cpu")
        coefficients = json.loads((ARTIFACTS / "blunder-map.json").read_text())["coefficients"]
        built = asr.Assessor(engine, model, blunder_map=blunder_map.as_function(coefficients))
        return recommend_policy(built, lambda: _STATE["rating"])
    if kind != "engine" or not value.isdigit():
        raise ValueError(f"unknown arm {spec!r}; use engine:<depth> or recommend")
    depth = int(value)
    if depth not in engines:
        engines[depth] = uci_client.Engine(config["engine"], depth=depth, eval_file=config["net"])
    engine = engines[depth]
    return lambda board: engine.best_move(board.fen())[0]


def init_worker(config: dict) -> None:
    import torch
    torch.set_num_threads(1)
    engines: dict = {}
    _STATE["config"] = config
    _STATE["engines"] = engines
    _STATE["referee"] = ref.load_referee(config["referee"], config["opponent"])
    _STATE["arm"] = make_policy(config["arm"], config, engines)
    _STATE["baseline"] = make_policy(config["baseline"], config, engines)
    adjudicator = uci_client.Engine(config["engine"], depth=config["adjudicate_depth"], eval_file=config["net"])
    engines["adjudicator"] = adjudicator
    _STATE["evaluate"] = lambda board: adjudicator.best_move(board.fen())[1]
    _STATE["rules"] = sim.Rules(**config["rules"])


def play_one(task: dict) -> dict:
    started = time.time()
    _STATE["rating"] = task["rating"]
    arm, base = sim.play_pair(task["fen"], _STATE["arm"], _STATE["baseline"], _STATE["referee"],
                              _STATE["evaluate"], task["rating"], task["rating"], task["seed"], _STATE["rules"])
    return {"index": task["index"], "band": task["band"], "fen": task["fen"], "source": task["source"],
            "arm": arm.score, "baseline": base.score, "difference": arm.score - base.score,
            "arm_end": arm.termination, "baseline_end": base.termination,
            "arm_plies": arm.plies, "baseline_plies": base.plies, "seconds": round(time.time() - started, 2)}


def git_commit() -> str:
    try:
        return subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True,
                              cwd=Path(__file__).parent).stdout.strip()
    except OSError:
        return "unknown"


def limit_per_band(tasks: list[dict], limit: int | None) -> list[dict]:
    """Keep each band's first `limit` pairs; they keep their indices, so their seeds are unchanged."""
    return tasks if limit is None else [t for t in tasks if t["k"] < limit]


def tree_is_dirty() -> bool:
    """True if tracked files differ from the commit recorded in the manifest."""
    try:
        status = subprocess.run(["git", "status", "--porcelain", "--untracked-files=no"], capture_output=True,
                                text=True, cwd=Path(__file__).parent).stdout
    except OSError:
        return True
    return bool(status.strip())


def summarise(rows: list[dict]) -> dict:
    out = {"overall": sim.summarize([r["difference"] for r in rows])}
    out["by_band"] = {str(b): sim.summarize([r["difference"] for r in rows if r["band"] == b])
                      for b in sorted({r["band"] for r in rows})
                      if sum(r["band"] == b for r in rows) >= 2}
    by_rule = [r["difference"] for r in rows if r["arm_end"] in RULE_ENDINGS and r["baseline_end"] in RULE_ENDINGS]
    if len(by_rule) >= 2:
        out["rule_endings_only"] = sim.summarize(by_rule)  # pairs where both games ended by mate or a draw rule
    out["arm_mean_score"] = float(np.mean([r["arm"] for r in rows]))
    out["baseline_mean_score"] = float(np.mean([r["baseline"] for r in rows]))
    ends: dict[str, int] = {}
    for r in rows:
        for key in ("arm_end", "baseline_end"):
            ends[r[key]] = ends.get(r[key], 0) + 1
    out["game_endings"] = ends
    out["pairs_with_different_scores"] = int(sum(r["difference"] != 0 for r in rows))
    return out


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("out_dir", type=Path)
    ap.add_argument("--referee", type=Path, required=True)
    ap.add_argument("--opponent", type=Path, required=True)
    ap.add_argument("--positions", type=Path, required=True)
    ap.add_argument("--engine", type=Path, required=True)
    ap.add_argument("--net", type=Path, required=True)
    ap.add_argument("--arm", default="engine:2")
    ap.add_argument("--baseline", default="engine:6")
    ap.add_argument("--bands", type=int, nargs="+", default=[1100, 1500, 1900])
    ap.add_argument("--pairs-per-band", type=int, default=100)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--adjudicate-depth", type=int, default=6)
    ap.add_argument("--max-plies", type=int, default=160)
    ap.add_argument("--advice-taken", type=float, default=0.5)
    ap.add_argument("--limit-per-band", type=int, help="play only each band's first N pairs (same seeds)")
    args = ap.parse_args()
    args.out_dir.mkdir(parents=True, exist_ok=True)
    rules = sim.Rules(max_plies=args.max_plies, advice_taken=args.advice_taken)
    config = {"referee": str(args.referee), "opponent": str(args.opponent), "engine": str(args.engine),
              "net": str(args.net), "arm": args.arm, "baseline": args.baseline,
              "adjudicate_depth": args.adjudicate_depth, "rules": rules.__dict__}

    # fails early if the referee is not independent of the opponent model
    referee_info = ref.load_referee(args.referee, args.opponent).describe()
    results_path = args.out_dir / "results.jsonl"
    done = {}
    if results_path.exists():
        for line in results_path.read_text().splitlines():
            row = json.loads(line)
            done[row["index"]] = row

    selector = uci_client.Engine(str(args.engine), depth=args.adjudicate_depth, eval_file=str(args.net))
    tasks, index = [], 0
    for band in args.bands:
        found = sim.sample_start_positions(args.positions, band, args.pairs_per_band, args.seed + band,
                                           lambda board: selector.best_move(board.fen())[1])
        for k, position in enumerate(found):
            tasks.append({"index": index, "k": k, "band": band, "fen": position.fen, "rating": position.rating,
                          "source": position.source, "seed": args.seed * 1_000_003 + index})
            index += 1
    selector.close()
    tasks = limit_per_band(tasks, args.limit_per_band)

    manifest = {
        "started": time.strftime("%Y-%m-%d %H:%M:%S"), "git_commit": git_commit(),
        "working_tree_dirty": tree_is_dirty(),
        "python": platform.python_version(), "args": {k: str(v) for k, v in vars(args).items()},
        "rules": rules.__dict__, "referee": referee_info,
        "engine_sha256": ref.sha256(args.engine), "net_sha256": ref.sha256(args.net),
        "pairs": len(tasks), "already_done": len(done),
    }
    (args.out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2))

    todo = [t for t in tasks if t["index"] not in done]
    started = time.time()
    with open(results_path, "a") as sink, mp.get_context("spawn").Pool(
            args.workers, initializer=init_worker, initargs=(config,)) as pool:
        for n, row in enumerate(pool.imap_unordered(play_one, todo), 1):
            done[row["index"]] = row
            sink.write(json.dumps(row) + "\n")
            sink.flush()
            if n % 25 == 0 or n == len(todo):
                print(f"{n}/{len(todo)} pairs ({time.time() - started:.0f}s)", flush=True)

    rows = [done[t["index"]] for t in tasks]
    summary = summarise(rows)
    summary["seconds_per_pair_per_worker"] = float(np.mean([r["seconds"] for r in rows]))
    (args.out_dir / "summary.json").write_text(json.dumps(summary, indent=2))
    s = summary["overall"]
    print(f"{args.arm} minus {args.baseline}: {s['mean']:+.4f} (95% CI {s['ci_low']:+.4f} to {s['ci_high']:+.4f}) "
          f"over {s['n']} pairs; scores {summary['arm_mean_score']:.3f} v {summary['baseline_mean_score']:.3f}")


if __name__ == "__main__":
    sys.exit(main())
