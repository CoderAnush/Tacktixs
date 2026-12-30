# Lazy SMP

`Threads` runs that many search threads over one shared transposition table. Thread 0 does the
iterative deepening, MultiPV and `info` output. Helpers search the same root silently; odd-numbered
helpers search one ply deeper than their iteration so the threads do not all walk the same tree.
The main thread's result is the answer, and finishing it stops the helpers.

The table is lock-free. Each slot is two relaxed atomics: the packed entry, and the hash XORed with
that entry. A reader that sees halves of two different writes fails the key check and treats the
slot as empty (the "lockless hashing" scheme from the Chess Programming Wiki). `bench` stays
single-threaded, so its signature is unaffected by `Threads`.

## Time to depth

Release build, 16 logical cores, `go depth 14`, three positions (start position, a quiet
middlegame, a tactical middlegame), total wall-clock for the three searches.

| Threads | Total ms | Speed-up |
|--------:|---------:|---------:|
| 1       | 32286    | 1.00x    |
| 2       | 18476    | 1.75x    |
| 4       | 13619    | 2.37x    |
| 8       | 11769    | 2.74x    |

Lazy SMP duplicates work, so the speed-up is below the thread count and flattens as threads are
added; that is the expected shape. Measured once on one machine, so treat the figures as
indicative.

## Strength at equal wall-clock

SPRT (fastchess, bounds [0, 15] Elo, alpha = beta = 0.05), `Threads=4` against `Threads=1` of the
same binary, time control 10+0.1, bundled opening set, two games at a time.

H1 accepted after 216 games: 72 wins, 16 losses, 128 draws, **+92 Elo ±29** (CCRL-independent
self-play figure; it says nothing about strength against other engines). No illegal moves,
disconnects or time losses.

Stability gauntlet: `Threads=8` against akimbo 0.7.0 (10+0.1), 40 games, all 40 ended with normal
termination: no illegal moves, crashes or time losses. The score (0 wins, 38 losses, 2 draws) is a
strength result, not a stability one: akimbo 0.7.0 is a far stronger engine than this
handcrafted-evaluation build today.
