# The frontend is a Streamlit analysis board, local first

The original spec left a graphical board out of v1 ("a UCI GUI covers this") and listed hosted web services as out of scope. The owner has asked for a frontend, so both lines are reversed for one thing: an **Analysis board**, built as a Streamlit app with a small custom board component so pieces can be dragged. It runs on the user's own PC first; a public Streamlit Community Cloud deployment is the last ticket and is gated on a measured memory figure well under that platform's limit, a Linux engine build, and the study-and-analysis-only notice staying visible. The alternatives were a native desktop window (no good board widget available here) and relying on third-party UCI GUIs only (no side-by-side Human Mode view).

The frontend takes positions only by moving or placing pieces, or by pasting or opening text and files. It has no import from a live game site, a browser extension or screen reading, so it cannot become live-game assistance (CLAUDE.md hard rule).

## Consequences

The package stays MIT (ADR 0004): UI libraries must be permissively licensed, and Human Mode's runtime stops importing python-chess (GPL-3.0) in favour of a small in-house Python board module. That module is tested against python-chess, which remains allowed in tests, and `recommend()` must return the same candidates before and after the swap so the acceptance result still describes the shipped code. The board component was expected to need a Node build step and a third-party board library; in ticket #58 it was written as plain JavaScript in the repository instead, so neither exists (see `docs/data-licences.md`). Playing against Tacktixs, accounts and stored games are not part of this decision.
