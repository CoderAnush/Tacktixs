"""Human Mode beside the board: the sidebar's ratings and the ranked candidates for the position."""
from __future__ import annotations

import functools

import streamlit as st

import config
import game_state as gs
import human_mode
import paths

paths.use("humanmode")
import practical  # noqa: E402

LICHESS_NOTE = "Ratings are on the Lichess scale, the scale the models were trained on."
CHESSCOM_NOTE = ("Chess.com ratings are converted to the Lichess scale with +200: a community rule of thumb, "
                 "not an official conversion. The real gap varies with level and time control.")
HUMAN_CAPTION = ("Engine: pawns, from the side to move. Practical score: the expected score (1 = win, 0.5 = draw, "
                 "0 = loss) against the Opponent model, ranked highest first. Blunder risk, Move difficulty and "
                 "Played (the chance a player of your rating plays the move) are from 0 to 1.")


def sidebar(count: int) -> human_mode.HumanSettings:
    """The sidebar's Human Mode controls: the two ratings, whose site they are from, and how deep to look."""
    st.sidebar.divider()
    st.sidebar.subheader("Human Mode")
    my_rating = st.sidebar.number_input("Your rating", 100, 4000, 1500, step=50, key="my_rating")
    opponent_rating = st.sidebar.number_input("Opponent rating", 100, 4000, 1500, step=50, key="opp_rating")
    chesscom = st.sidebar.checkbox("These are Chess.com ratings", key="chesscom",
                                   help="The models were trained on Lichess games, so Chess.com ratings are converted.")
    st.sidebar.caption(CHESSCOM_NOTE if chesscom else LICHESS_NOTE)
    depth = st.sidebar.slider("Human Mode search depth", 1, 12, 6, key="human_depth",
                              help="How deep the engine looks at each move Human Mode considers. Deeper is slower.")
    return human_mode.HumanSettings(my_rating, opponent_rating, "chesscom" if chesscom else "lichess", count, depth)


def show_human(board, settings: human_mode.HumanSettings) -> None:
    st.subheader("Human Mode")
    provider = st.session_state.get("human_provider")  # the page's Human Mode seam: tests give it a stand-in answer
    ready, files = True, None
    if provider is None:
        files, missing = config.human_files()
        if missing:
            st.warning("Human Mode is not set up:\n\n" + "\n".join(f"- {p}" for p in missing))
            ready = False
        else:
            provider = functools.partial(human_mode.run, engine=files.engine, net=files.net, model=files.model)
    # an answer is kept per position, ratings and settings: stepping back to a position shows it again at once
    cache = st.session_state.setdefault("human_cache", {})
    key = (board.fen(), settings, None if files is None else (str(files.engine), str(files.net), str(files.model)))
    asked = st.button("Analyse", key="analyse", disabled=not ready,
                      help="Rank the engine's best moves by how they are likely to work out against this opponent.")
    if asked and ready and key not in cache:
        try:
            with st.spinner("Human Mode is working…"):
                answer = provider(board.fen(), settings.my_rating, settings.opponent_rating, scale=settings.scale,
                                  candidates=settings.candidates, depth=settings.depth)
        except human_mode.HumanModeError as error:
            st.error(str(error))  # not cached: asking again tries again
            return
        gs.remember(cache, key, answer, limit=32)
    result = cache.get(key)
    if result is None:
        if ready:
            st.info("Press Analyse to rank the candidate moves for this position against the Opponent model at "
                    "these ratings.")
        return
    st.caption(f"Ratings: you {result.my_rating}, opponent {result.opponent_rating} (Lichess scale). {result.scale_note}")
    for warning in result.warnings:
        st.warning(warning)
    st.table([{"Move": c.san, "Engine": "mate" if abs(c.engine_cp) >= practical.MATE_CP else f"{c.engine_cp / 100:+.2f}",
               "Practical score": f"{c.practical_score:.2f}", "Blunder risk": f"{c.blunder_risk:.2f}",
               "Move difficulty": f"{c.difficulty:.2f}", "Played": f"{c.play_probability:.2f}"}
              for c in result.candidates])
    st.caption(HUMAN_CAPTION)
