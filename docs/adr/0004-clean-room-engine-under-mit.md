# The engine is clean-room and MIT-licensed

Tacktixs is released under the MIT licence. To keep that valid, engine code is written clean-room: Stockfish and Lc0 source (GPL-3.0) may be read for ideas, but no code, tuned constants or files from them are copied, and move generation is written in-house. GPL libraries (`python-chess`, `shakmaty`, `pgn-reader`) may be used only in test and data tooling that is never shipped with the engine. Stockfish and Lc0 are called only as separate processes over UCI.

## Consequences

Any copied snippet would force the engine to GPL-3.0+, so contributors and agents must not paste upstream code. The status of copying tuned constants and of reusing Stockfish/Lc0 network files is unsettled upstream; treat both as off-limits.
