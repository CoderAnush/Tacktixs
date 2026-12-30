"""Expected score, blunder risk and Move difficulty for candidate moves.

For a candidate move m played by a player of rating `my_elo` against `opp_elo`:
  * the engine scores every legal move (from the mover's side) -> cp and expected score;
  * the opponent model gives the chance the player plays m, or any move as good -> find
    difficulty = 1 - that chance;
  * after m, the opponent model (ratings swapped) gives the likeliest replies, enough of them to
    cover `reply_mass` of its probability (at most `max_replies`); after each reply the engine
    scores the player's options and the model says how likely the player is to blunder there;
  * blunder risk = the average of those chances (rescaled by `blunder_map` when one is given,
    see blunder_map.py) weighted by the replies' probabilities;
  * Move difficulty = 1 - (1 - find difficulty) * (1 - blunder risk).
Definitions: GLOSSARY.md and practical.py.
"""
from __future__ import annotations

from dataclasses import dataclass

import chess

import practical as pr


@dataclass(frozen=True)
class Candidate:
    move: str  # UCI text
    cp: int  # engine score from the mover's side
    expected_score: float
    play_probability: float  # how likely a player of this rating is to play it
    find_difficulty: float
    blunder_risk: float
    difficulty: float


class Assessor:
    def __init__(self, engine, predictor, reply_mass: float = 0.9, max_replies: int = 3,
                 blunder_map=None) -> None:
        self.engine = engine
        self.predictor = predictor
        self.reply_mass = reply_mass
        self.max_replies = max_replies
        self.blunder_map = blunder_map  # optional (chance, mover_elo) -> recalibrated chance

    def assess(self, board: chess.Board, my_elo: int, opp_elo: int,
               moves: list[str] | None = None, top: int = 5) -> list[Candidate]:
        root_scores = self.engine.score_all_moves(board.fen())
        if moves is None:
            moves = sorted(root_scores, key=lambda m: -root_scores[m])[:top]
        for move in moves:
            if move not in root_scores:
                raise ValueError(f"illegal move {move} in position {board.fen()}")
        play = self.predictor.probabilities(board, my_elo, opp_elo)
        out = []
        for move in moves:
            risk = self._line_risk(board, move, my_elo, opp_elo)
            find = pr.find_difficulty(play, root_scores, move)
            out.append(Candidate(move, root_scores[move], pr.expected_score(root_scores[move]),
                                 play[move], find, risk, pr.move_difficulty(find, risk)))
        return out

    def _line_risk(self, board: chess.Board, move: str, my_elo: int, opp_elo: int) -> float:
        after = board.copy()
        after.push_uci(move)
        if after.is_game_over():
            return 0.0
        replies = sorted(self.predictor.probabilities(after, opp_elo, my_elo).items(),
                         key=lambda item: -item[1])
        followups, covered = [], 0.0
        for reply, q in replies:
            if covered >= self.reply_mass - 1e-9 or len(followups) >= self.max_replies:
                break
            covered += q
            line = after.copy()
            line.push_uci(reply)
            followups.append((q, 0.0 if line.is_game_over() else self._blunder_chance(line, my_elo, opp_elo)))
        return pr.line_blunder_risk(followups)

    def _blunder_chance(self, board: chess.Board, my_elo: int, opp_elo: int) -> float:
        scores = self.engine.score_all_moves(board.fen())
        chance = pr.blunder_probability(self.predictor.probabilities(board, my_elo, opp_elo), scores)
        return self.blunder_map(chance, my_elo) if self.blunder_map else chance
