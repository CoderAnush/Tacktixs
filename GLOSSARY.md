# Tacktixs

A chess recommendation engine that answers two different questions about a position: what is objectively best, and what is best for a specific human player to actually play.

## Language

**Engine Mode**:
The mode that recommends the **Objective best move** for a position, judged by the strongest available chess analysis.
_Avoid_: Strongest mode, computer mode

**Human Mode**:
The mode that recommends the **Practical move** for a given player, ranking candidate moves by expected result against a rating-conditioned **Opponent model**, adjusted for **Move difficulty** at the player's own rating.
_Avoid_: Beginner mode, human-like mode (it is not an imitation of human play)

**Objective best move**:
The move **Engine Mode** recommends: the strongest by analysis, regardless of who is playing or how hard it is to find.
_Avoid_: Best move (ambiguous between the two modes), strongest move

**Practical move**:
The move **Human Mode** recommends: the one that gives the player the best expected result in practice, which may differ from the **Objective best move**.
_Avoid_: Human move, safe move

**Practical score**:
A candidate move's expected result against the **Opponent model**: the opponent's likely replies, then the player's own next move as the model says a player of their rating would choose it, so the player's own slips count. **Human Mode** ranks candidates by it.
_Avoid_: Swindle score, human eval

**Opponent model**:
A description, conditioned on the opponent's rating, of how a human opponent is likely to reply and where they are likely to err.
_Avoid_: Opponent AI, bot

**Move difficulty**:
How hard a move, and the line it begins, is for a player of a given rating to find and then play safely. It is the chance that the player either does not find the move (or another move as good) or blunders in the line it begins, so it is never lower than the move's **Blunder risk**.
_Avoid_: Complexity, trickiness

**Blunder**:
A move that costs the mover a large share of their expected result compared with the best available move (in practice, at least a fifth of a point of expected score).
_Avoid_: Mistake, inaccuracy (smaller errors are not blunders here)

**Blunder risk**:
How likely a player of a given rating is to play a **Blunder** on their next turn after a candidate move, given the replies the **Opponent model** expects. It is about the line the move begins, not about the move itself.
_Avoid_: Danger, safety score

**Analysis board**:
The frontend's one page: a board on which the user reaches a position, by moving pieces (**Play moves**) or by placing them (**Set up position**), and sees **Engine Mode**'s and **Human Mode**'s answers for it side by side. It is for study and analysis only.
_Avoid_: Game screen, play screen (it does not play against the user), live assistant

**Set up position**:
Putting pieces on the **Analysis board** freely, or loading a position from text or a file, to study a position that did not arise from the moves played so far.
_Avoid_: Edit mode, import (importing from a live game site is not offered)

**Game review**:
Marking each move one side played in a finished game, at a given rating, as the **Objective best move**, the **Practical move**, both, a **Blunder** (it gives up at least a fifth of a point of expected score against the best move, whatever the rating), or neither ("Other"). The rating decides which move is the **Practical move**; it does not move the Blunder line. The marks are estimates from the engine and the **Opponent model**, not verdicts.
_Avoid_: Accuracy score, brilliancy, "best move" on its own

**Opened game**:
A game loaded from a FEN or PGN, or reviewed, whose whole move list the page keeps while the board is stepped back and forward through it. Playing a different move, Reset or opening another position ends it; the page says so.
_Avoid_: Replay, history

**Play moves**:
Moving pieces on the **Analysis board** by legal moves only, from the current position, with take-back and reset.
_Avoid_: Play mode (the user is not playing a game against Tacktixs)
