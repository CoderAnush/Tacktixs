"""Game review: mark one side's moves of the game as Objective best, Practical move, Blunder or Other, in the background."""
from __future__ import annotations

import functools

import streamlit as st

import config
import game_review
import game_state as gs
import human_mode

REVIEW_MIN_CANDIDATES = 3   # Game review always compares at least this many candidates, whatever "Lines to show" says


def show(settings: human_mode.HumanSettings) -> None:
    """Game review: mark one side's moves of the game on the board as Objective best, Practical move, Blunder or Other."""
    settings = settings.for_review(REVIEW_MIN_CANDIDATES)
    state = st.session_state
    root = state["root"].strip()
    game = list(state["line"] or state["played"])   # the whole opened game, even if the board is stepped back in it
    st.divider()
    st.subheader("Review game")
    provider, files, ready = state.get("review_provider"), None, True
    if provider is None:
        files, missing = config.human_files()
        if missing:
            st.warning("Game review is not set up:\n\n" + "\n".join(f"- {p}" for p in missing))
            ready = False
        else:
            provider = functools.partial(human_mode.run_review, engine=files.engine, net=files.net, model=files.model)
    st.caption("Marks each move of one side of the game now on the board at your rating, one position at a time "
               "(about as long as one Analyse per move, comparing at least 3 candidate moves each). It runs in the background; nothing is stored or sent anywhere.")
    side = st.radio("Review the moves of", ["White", "Black"], key="review_side", horizontal=True)
    cache = state.setdefault("review_cache", {})
    key = (root, tuple(game), side == "White", settings,
           None if files is None else (str(files.engine), str(files.net), str(files.model)))
    collect(cache)   # before the button is drawn, so a finished review frees it at once
    running = state.get("review") is not None and state["review"].get("job") is not None
    if not game:
        st.caption("Play or open a game to review it.")
    if st.button("Review game", key="review_start", disabled=not (ready and game) or running):
        state["line"] = list(game)   # the reviewed game is kept, so it can be stepped through whatever the board shows next
        if key in cache:
            state["review"] = {"key": key, "root": root, "line": list(game), "result": cache[key]}
        else:
            white = side == "White"
            line = list(game)

            def work(cancel, progress, line=line, white=white):
                return provider(root, line, white, settings.my_rating, settings.opponent_rating, scale=settings.scale,
                                candidates=settings.candidates, depth=settings.depth, cancel=cancel, progress=progress)

            state["review"] = {"key": key, "root": root, "line": line, "job": game_review.ReviewJob(work).start()}
    review = state.get("review")
    if review is None:
        return
    job = review.get("job")
    if job is not None:   # running: always shown and cancellable, even if the board has since moved to another game
        if not is_this_game(review):
            st.caption("A review of another game is still running.")
        st.button("Cancel review", key="review_cancel", on_click=job.cancel)
        st.fragment(run_every=1)(progress)(job)
        return
    message = review.get("message")
    if message:
        (st.error if message[0] == "error" else st.info)(message[1])
    result = review.get("result")
    if not is_this_game(review):
        if result is not None:
            st.caption("The review below is of another game; press Review game to review this one.")
        return
    if result is None:
        return
    st.markdown(result.summary())
    st.caption(f"{result.scale_note} Expected score is 1 for a win, 0.5 for a draw and 0 for a loss; "
               f"a Blunder gives up at least {game_review.BLUNDER_LOSS:.2f} of it against the best move.")
    st.table([{"Move": f"{m.number} {m.san}", "Mark": m.label, "Expected score given up": f"{m.loss:.2f}",
               "Objective best move": m.best_san, "Practical move": m.practical_san} for m in result.marks])


def collect(cache: dict) -> None:
    """If the background review has finished, take what it produced: the result (kept per game and ratings), or why not."""
    review = st.session_state.get("review")
    job = None if review is None else review.get("job")
    if job is None or job.running:
        return
    review["job"] = None
    if job.result is not None:
        review["result"] = job.result
        gs.remember(cache, review["key"], job.result, limit=16)
    elif job.cancelled:
        review["message"] = ("info", "Review cancelled. Nothing was kept.")
    else:
        review["message"] = ("error", job.error)


def progress(job) -> None:
    """Redrawn every second while the review runs; when it ends, the whole page is redrawn to show the result."""
    done, total = job.progress
    if not job.running:
        st.rerun(scope="app")
    st.progress(done / total if total else 0.0)
    st.caption(f"Reviewing: {done} of {total} positions done")


def is_this_game(review) -> bool:
    """The review is of the game on the board: same start, and the board's moves are the start of the reviewed line."""
    state = st.session_state
    return review["root"] == state["root"].strip() and review["line"][:len(state["played"])] == state["played"]
