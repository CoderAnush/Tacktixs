"""Record what Human Mode answers on a fixed set of positions, so a later change can prove it answers the same.

    python record_baseline.py --engine tacktixs.exe --net net1.nnue --model model.pt --out artifacts/recommend-baseline.json

The positions are real positions from Lichess games (replayed with the clean-room board, so the set does not depend on
which board library Human Mode itself uses) plus hand-picked special cases, with a spread of ratings. For each it stores
the opponent model's move probabilities and the full `recommend()` answer. Run it at the commit you want to be the
reference; `test_baseline.py` replays the file against whatever code is checked out.
"""
from __future__ import annotations

import argparse
import glob
import json
import subprocess
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "board"))
sys.path.insert(0, str(HERE.parent / "opponent"))

import tboard as tb  # noqa: E402

GAMES = r"C:\data\tacktixs\data\games\gap300-all\band=1500\split=test\*.parquet"
RATINGS = [(1100, 1200), (1500, 1500), (1900, 1700), (900, 1600), (2300, 2100), (1300, 1800), (1700, 1100)]
SPECIAL = [  # castling both ways, en passant, promotion, a single forced move, mate in one, a position in check
    "r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq - 0 1",
    "4k3/8/8/3pP3/8/8/8/4K3 w - d6 0 1",
    "1n5k/2P5/8/8/8/8/8/K7 w - - 0 1",
    "R6k/6pp/5n2/8/8/8/8/K7 b - - 0 1",  # in check, two ways to block
    "6k1/5ppp/8/8/8/8/8/R3K3 w - - 0 1",
    "rnbqkbnr/ppp2ppp/8/3pp3/4P3/5N2/PPPP1PPP/RNBQKB1R w KQkq d6 0 3",
]


def real_positions(count: int) -> list[str]:
    import pyarrow.parquet as pq
    games = pq.read_table(sorted(glob.glob(GAMES))[0], columns=["moves"]).slice(0, 400).column("moves").to_pylist()
    fens = []
    for index, text in enumerate(games):
        moves = text.split()
        if len(moves) < 30:
            continue
        board = tb.Board()
        stop = 8 + (index * 7) % (len(moves) - 12)
        for san in moves[:stop]:
            board.push(board.parse_san(san))
        if not board.problems() and board.outcome() is None:
            fens.append(board.fen())
        if len(fens) == count:
            break
    return fens


def forced_positions(count: int) -> list[str]:
    """Positions from real games where the side to move has exactly one legal move."""
    import pyarrow.parquet as pq
    games = pq.read_table(sorted(glob.glob(GAMES))[0], columns=["moves"]).slice(0, 400).column("moves").to_pylist()
    found = []
    for text in games:
        board = tb.Board()
        for san in text.split():
            board.push(board.parse_san(san))
            if board.outcome() is None and len(board.legal_moves()) == 1:
                found.append(board.fen())
                break
        if len(found) == count:
            break
    return found


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--engine", type=Path, required=True)
    ap.add_argument("--net", type=Path, required=True)
    ap.add_argument("--model", type=Path, required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--recommend-count", type=int, default=14)
    ap.add_argument("--probability-count", type=int, default=40)
    args = ap.parse_args()

    import blunder_map
    import predictor
    import recommend as rec
    import uci_client
    import assessor as asr

    engine = uci_client.Engine(str(args.engine), depth=6, eval_file=str(args.net))
    model = predictor.OpponentPredictor.from_files(args.model, rec.ARTIFACTS / "calibration.json", "cpu")
    coefficients = json.loads((rec.ARTIFACTS / "blunder-map.json").read_text())["coefficients"]
    assessor = asr.Assessor(engine, model, blunder_map=blunder_map.as_function(coefficients))

    positions = SPECIAL + forced_positions(2) + real_positions(max(args.recommend_count, args.probability_count))
    out = {"recorded_at_commit": subprocess.run(["git", "rev-parse", "HEAD"], capture_output=True, text=True,
                                                cwd=HERE).stdout.strip(),
           "engine_sha256": None, "probabilities": [], "recommend": []}
    for i, fen in enumerate(positions[:args.probability_count]):
        mine, theirs = RATINGS[i % len(RATINGS)]
        try:
            board = rec.parse_position(fen)
        except rec.InvalidPosition:
            continue
        out["probabilities"].append({"fen": fen, "my": mine, "opp": theirs,
                                     "probs": model.probabilities(board, mine, theirs)})
    for i, fen in enumerate(positions[:args.recommend_count + len(SPECIAL) + 2]):
        mine, theirs = RATINGS[(i + 2) % len(RATINGS)]
        try:
            answer = rec.recommend(fen, mine, theirs, assessor=assessor).to_dict()
        except rec.InvalidPosition as error:
            answer = {"refused": str(error)}
        out["recommend"].append({"fen": fen, "my": mine, "opp": theirs, "answer": answer})
        print(f"{i + 1}/{args.recommend_count + len(SPECIAL) + 2} {fen}", flush=True)
    first = out["recommend"][0]
    again = rec.recommend(first["fen"], first["my"], first["opp"], assessor=assessor).to_dict()
    out["repeatable"] = again == first["answer"]
    engine.close()
    args.out.write_text(json.dumps(out, indent=1), encoding="utf-8")
    print(f"wrote {args.out}; repeatable={out['repeatable']}")


if __name__ == "__main__":
    main()
