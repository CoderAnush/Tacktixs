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

**Opponent model**:
A description, conditioned on the opponent's rating, of how a human opponent is likely to reply and where they are likely to err.
_Avoid_: Opponent AI, bot

**Move difficulty**:
How hard a move, and the line it begins, is for a player of a given rating to find and then play safely.
_Avoid_: Complexity, trickiness
