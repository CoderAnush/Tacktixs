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
  * Move difficulty = 1 - (1 - find difficulty) * (1 - blunder risk);
  * practical score = the same replies' average of the value of the player's next turn, where the
    player's own next move is drawn from the opponent model at the player's rating (so it counts
    the player's own slips); a game that ends on the move or the reply is worth 1, 0.5 or 0.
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
    practical_score: float  # expected score after the opponent's likely replies and the player's own next move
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
               moves: list[str] | None = None, top: int = 5,
               max_loss: float | None = None) -> list[Candidate]:
        """Assess `moves`, or the engine's `top` moves that lose at most `max_loss` expected score."""
        root_scores = self.engine.score_all_moves(board.fen())
        if moves is None:
            moves = sorted(root_scores, key=lambda m: -root_scores[m])
            if max_loss is not None:
                floor = pr.expected_score(root_scores[moves[0]]) - max_loss
                moves = [m for m in moves if pr.expected_score(root_scores[m]) >= floor - 1e-12]
            moves = moves[:top]
        for move in moves:
            if move not in root_scores:
                raise ValueError(f"illegal move {move} in position {board.fen()}")
        play = self.predictor.probabilities(board, my_elo, opp_elo)
        out = []
        for move in moves:
            risk, practical = self._line(board, move, my_elo, opp_elo)
            find = pr.find_difficulty(play, root_scores, move)
            out.append(Candidate(move, root_scores[move], pr.expected_score(root_scores[move]), practical,
                                 play[move], find, risk, pr.move_difficulty(find, risk)))
        return out

    def _line(self, board: chess.Board, move: str, my_elo: int, opp_elo: int) -> tuple[float, float]:
        """(blunder risk, practical score) of the line the move begins."""
        me = board.turn
        after = board.copy()
        after.push_uci(move)
        if after.is_game_over():
            return 0.0, _result_for(after, me)
        replies = sorted(self.predictor.probabilities(after, opp_elo, my_elo).items(),
                         key=lambda item: -item[1])
        followups, values, covered = [], [], 0.0
        for reply, q in replies:
            if covered >= self.reply_mass - 1e-9 or len(followups) >= self.max_replies:
                break
            covered += q
            line = after.copy()
            line.push_uci(reply)
            if line.is_game_over():
                followups.append((q, 0.0))
                values.append((q, _result_for(line, me)))
            else:
                chance, value = self._next_turn(line, my_elo, opp_elo)
                followups.append((q, chance))
                values.append((q, value))
        mass = sum(q for q, _ in values)
        return pr.line_blunder_risk(followups), sum(q * v for q, v in values) / mass if mass > 0 else 0.5

    def _next_turn(self, board: chess.Board, my_elo: int, opp_elo: int) -> tuple[float, float]:
        """The player's blunder chance and expected score when it is their turn in `board`."""
        scores = self.engine.score_all_moves(board.fen())
        probs = self.predictor.probabilities(board, my_elo, opp_elo)
        chance = pr.blunder_probability(probs, scores)
        seen = {m: p for m, p in probs.items() if m in scores}
        total = sum(seen.values())
        value = (sum(p * pr.expected_score(scores[m]) for m, p in seen.items()) / total
                 if total > 0 else pr.expected_score(max(scores.values())))
        return (self.blunder_map(chance, my_elo) if self.blunder_map else chance), value


def _result_for(board: chess.Board, me: chess.Color) -> float:
    outcome = board.outcome()
    if outcome is None or outcome.winner is None:
        return 0.5
    return 1.0 if outcome.winner == me else 0.0
