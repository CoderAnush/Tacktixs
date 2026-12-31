"""Simulated matches: an arm that picks its moves by some rule against the referee model.

One game: a start position, an arm (the side to move at the start) whose moves come from a
policy, and a referee that plays the other side by sampling from its move probabilities. The arm
is a simulated user: on each turn it plays the policy's advice with probability
Rules.advice_taken and otherwise a move sampled from the referee at the user's own rating, so a
user of rating R is helped by the advice rather than replaced by an engine. Two arms
(Human Mode and the follow-the-engine baseline) are played from the same start position with the
same random draws for the referee, so their scores can be compared pair by pair.

Scores are from the arm's point of view: 1 win, 0.5 draw, 0 loss. A game ends at checkmate or a
draw by rule, or earlier by adjudication (see Rules); the preregistration fixes the numbers.
"""
from __future__ import annotations

import glob
import sys
from dataclasses import dataclass, field
from pathlib import Path

import chess
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "opponent"))
import encoding as enc  # noqa: E402
import encoding_tools as enct  # noqa: E402  (python-chess: tooling only)


@dataclass(frozen=True)
class Rules:
    max_plies: int = 160   # plies played from the start position before the game is scored by evaluation
    win_cp: int = 800      # the arm's evaluation this far from level ...
    win_streak: int = 3    # ... at this many of its consecutive turns decides the game
    cap_cp: int = 300      # at the move cap, an evaluation this far from level counts as a win or loss
    advice_taken: float = 1.0  # chance that the simulated user plays the advised move on a turn


@dataclass
class GameResult:
    score: float
    termination: str
    plies: int
    moves: list[str] = field(default_factory=list)


def referee_move(referee, board: chess.Board, mover_elo: int, opp_elo: int, seed: int, ply: int) -> str:
    """Sample the referee's move. The draw depends only on (seed, ply), so equal positions give equal moves."""
    probs = referee.probabilities(board, mover_elo, opp_elo)
    legal = {m.uci() for m in board.legal_moves}
    if not probs or set(probs) - legal:
        raise ValueError(f"the referee named a move that is not legal: {sorted(set(probs) - legal)}")
    moves = sorted(probs)
    weights = np.array([probs[m] for m in moves], dtype=float)
    cdf = np.cumsum(weights / weights.sum())
    u = np.random.default_rng(np.random.SeedSequence([seed, ply])).random()
    return moves[min(int(np.searchsorted(cdf, u, side="right")), len(moves) - 1)]


def play_game(start_fen: str, policy, referee, evaluate, arm_elo: int, opp_elo: int, seed: int,
              rules: Rules = Rules()) -> GameResult:
    """Play one game. `policy(board) -> uci` moves for the arm; `evaluate(board) -> cp` for the side to move."""
    board = chess.Board(start_fen)
    arm = board.turn
    moves: list[str] = []
    ahead = behind = 0
    while True:
        outcome = board.outcome(claim_draw=True)
        if outcome is not None:
            if outcome.winner is None:
                return GameResult(0.5, "draw", len(moves), moves)
            return GameResult(1.0 if outcome.winner == arm else 0.0, "checkmate", len(moves), moves)
        if len(moves) >= rules.max_plies:
            cp = evaluate(board) * (1 if board.turn == arm else -1)
            if cp >= rules.cap_cp:
                return GameResult(1.0, "cap-win", len(moves), moves)
            if cp <= -rules.cap_cp:
                return GameResult(0.0, "cap-loss", len(moves), moves)
            return GameResult(0.5, "cap-draw", len(moves), moves)
        if board.turn == arm:
            cp = evaluate(board)
            ahead = ahead + 1 if cp >= rules.win_cp else 0
            behind = behind + 1 if cp <= -rules.win_cp else 0
            if ahead >= rules.win_streak:
                return GameResult(1.0, "adjudicated-win", len(moves), moves)
            if behind >= rules.win_streak:
                return GameResult(0.0, "adjudicated-loss", len(moves), moves)
            take = np.random.default_rng(np.random.SeedSequence([seed, len(moves), 1])).random() < rules.advice_taken
            uci = policy(board) if take else referee_move(referee, board, arm_elo, opp_elo, seed, len(moves))
        else:
            uci = referee_move(referee, board, opp_elo, arm_elo, seed, len(moves))
        move = chess.Move.from_uci(uci)
        if move not in board.legal_moves:
            who = "the policy" if board.turn == arm else "the referee"
            raise ValueError(f"{who} played an illegal move {uci} in {board.fen()}")
        board.push(move)
        moves.append(uci)


def play_pair(start_fen: str, arm_policy, baseline_policy, referee, evaluate, arm_elo: int,
              opp_elo: int, seed: int, rules: Rules = Rules()) -> tuple[GameResult, GameResult]:
    """The same start position and referee draws for both arms."""
    return (play_game(start_fen, arm_policy, referee, evaluate, arm_elo, opp_elo, seed, rules),
            play_game(start_fen, baseline_policy, referee, evaluate, arm_elo, opp_elo, seed, rules))


def summarize(differences) -> dict:
    """Mean paired score difference (arm minus baseline) with a 95% interval (1.96 standard errors)."""
    d = np.asarray(differences, dtype=float)
    if len(d) < 2:
        raise ValueError("need at least two pairs")
    mean = float(d.mean())
    se = float(d.std(ddof=1) / np.sqrt(len(d)))
    return {"n": int(len(d)), "mean": mean, "se": se, "ci_low": mean - 1.96 * se,
            "ci_high": mean + 1.96 * se, "above_zero": bool(mean - 1.96 * se > 0)}


@dataclass(frozen=True)
class StartPosition:
    fen: str      # the position, with the arm to move
    rating: int   # both sides' rating in this game
    source: str   # file and row it came from


def sample_start_positions(folder: Path, band: int, count: int, seed: int, evaluate,
                           max_abs_cp: int = 100, min_moves: int = 20, min_ply: int = 12,
                           max_ply: int = 60) -> list[StartPosition]:
    """Near-equal, non-trivial positions from the games of one rating band.

    The arrays store every position with the mover as White; alternate accepted positions are
    mirrored so that the arm plays Black in half of the games. `evaluate(board)` is the engine's
    score for the side to move; positions further from level than `max_abs_cp` are skipped.
    """
    files = sorted(glob.glob(str(Path(folder) / f"band{band}_part-*.npz")))
    if not files:
        raise FileNotFoundError(f"no band{band} arrays in {folder}")
    rng = np.random.default_rng(seed)
    found: list[StartPosition] = []
    examined = 0
    for path in rng.permutation(files):
        data = np.load(path)
        rows = np.flatnonzero((data["ply"] >= min_ply) & (data["ply"] <= max_ply))
        for row in rng.permutation(rows):
            examined += 1
            if examined > 400 * count:
                raise RuntimeError(f"only {len(found)} of {count} positions qualified in {examined} tried")
            board = enct.board_from_encoding(data["pieces"][row], int(data["castle"][row]), int(data["ep"][row]))
            if len(found) % 2:
                board = board.mirror()
            if board.is_game_over() or len(list(board.legal_moves)) < min_moves:
                continue
            if abs(evaluate(board)) > max_abs_cp:
                continue
            found.append(StartPosition(board.fen(), band + 50, f"{Path(path).name}:{int(row)}"))
            if len(found) == count:
                return found
    raise RuntimeError(f"only {len(found)} of {count} positions qualified")
