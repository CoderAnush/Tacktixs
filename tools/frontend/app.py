"""The Tacktixs analysis board: a position you can play moves on, and Engine Mode's best lines for it.

    python -m streamlit run tools/frontend/app.py

For study and analysis only; not for assistance in live rated games.
"""
from __future__ import annotations

import functools
import re
import sys
import time
from pathlib import Path

import streamlit as st

HERE = Path(__file__).resolve().parent
for folder in (HERE, HERE.parent / "board"):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

import board_component  # noqa: E402
import config  # noqa: E402
import engine_lines  # noqa: E402
import game_review  # noqa: E402
import human_mode  # noqa: E402
import loader  # noqa: E402
import tboard as tb  # noqa: E402
import view  # noqa: E402

REVIEW_MIN_CANDIDATES = 3   # Game review always compares at least this many candidates, whatever "Lines to show" says
ECHO_SECONDS = 2.0          # text the page has just replaced in the FEN box, sent back within this long, is an echo, not typing
STUDY_NOTE = ("For study and analysis only. Tacktixs must not be used for help during a live rated game, "
              "on any site, by anyone.")


# --- the position: where it started (`root`) and the moves played since (`played`, UCI). The board is derived. ---

START_PLACEMENT = tb.STARTING_FEN.split()[0]
PLACEMENT = re.compile(r"^([pnbrqkPNBRQK1-8]+/){7}[pnbrqkPNBRQK1-8]+$")


LICHESS_NOTE = "Ratings are on the Lichess scale, the scale the models were trained on."
CHESSCOM_NOTE = ("Chess.com ratings are converted to the Lichess scale with +200: a community rule of thumb, "
                 "not an official conversion. The real gap varies with level and time control.")
HUMAN_CAPTION = ("Engine: pawns, from the side to move. Practical score: the expected score (1 = win, 0.5 = draw, "
                 "0 = loss) against the Opponent model, ranked highest first. Blunder risk, Move difficulty and "
                 "Played (the chance a player of your rating plays the move) are from 0 to 1.")


def _init_state() -> None:
    for key, value in (("setup_placement", START_PLACEMENT), ("setup_turn", "White"), ("setup_ep", "-"),
                       ("setup_K", True), ("setup_Q", True), ("setup_k", True), ("setup_q", True),
                       ("editing", False), ("open_message", None), ("paste_text", "")):
        st.session_state.setdefault(key, value)
    st.session_state.setdefault("root", tb.STARTING_FEN)
    st.session_state.setdefault("played", [])
    st.session_state.setdefault("line", None)        # the whole opened game (UCI), while the board's moves are part of it
    st.session_state.setdefault("line_note", None)
    st.session_state.setdefault("last_event", None)
    st.session_state.setdefault("fen", st.session_state["root"])


def _start_game(root: str, played: list[str], line: list[str] | None = None) -> None:
    """Begin from `root` with `played` on the board. `line` is the whole opened game to step through, if there is one."""
    state = st.session_state
    state["root"], state["played"], state["line"], state["line_note"] = root, played, line, None


def _leave_line_if_departed() -> None:
    """Playing a move that is not the game's own move ends the opened game: its remaining moves are no longer kept."""
    state = st.session_state
    line = state["line"]
    if line is not None and line[:len(state["played"])] != state["played"]:
        state["line"] = None
        state["line_note"] = "You played a different move, so the rest of the opened game is no longer kept."


def _step() -> None:
    """Show the opened game as it stood after the chosen half-move; the rest of the game stays."""
    state = st.session_state
    if state["line"] is None:
        return
    state["played"] = state["line"][:state["step_ply"]]
    board, _ = _position()
    _show_in_box(board)


def _position():
    """(board, problems): the board after the played moves, or why there is none."""
    text = st.session_state["root"].strip()
    if not text:
        return None, []
    problems = tb.fen_problems(text)
    if problems:
        return None, problems
    board = tb.Board(text)
    for uci in st.session_state["played"]:
        board.push(tb.Move.from_uci(uci))
    return board, []


def _now() -> float:
    return st.session_state.get("clock", time.monotonic)()   # the page's clock seam: tests give it a stand-in


def _write_fen(text: str) -> None:
    """Put a position in the FEN box, remembering what it replaced and when: the page wrote this, not the user."""
    state = st.session_state
    now = _now()
    replaced = state.setdefault("fen_replaced", {})
    for old in [f for f, t in replaced.items() if now - t > ECHO_SECONDS]:
        del replaced[old]
    if state.get("fen") != text:
        replaced[state.get("fen")] = now
    state["fen"] = text


def _show_in_box(board) -> None:
    _write_fen(board.fen())


def _on_fen_typed() -> None:
    """The user typed a FEN. Not if it is a FEN the page wrote moments ago: dragging the slider fast makes the browser
    send the box's previous text again before it has the new one, and that must not restart the game."""
    state = st.session_state
    replaced_at = state.get("fen_replaced", {}).get(state["fen"])
    if replaced_at is not None and _now() - replaced_at <= ECHO_SECONDS:
        return
    _start_game(state["fen"], [])


def _take_back() -> None:
    if st.session_state["played"]:
        st.session_state["played"].pop()
        board, _ = _position()
        _show_in_box(board)


def _reset() -> None:
    _start_game(tb.STARTING_FEN, [])
    _write_fen(tb.STARTING_FEN)


def _valid_placement(text) -> bool:
    if not isinstance(text, str) or not PLACEMENT.match(text):
        return False
    return all(sum(int(c) if c.isdigit() else 1 for c in rank) == 8 for rank in text.split("/"))


def _load_into_setup(fen_text: str) -> None:
    """Put a position's pieces, side to move, castling and en passant into the Set up position controls."""
    parts = fen_text.split()
    if len(parts) < 2 or not _valid_placement(parts[0]):
        parts = tb.STARTING_FEN.split()
    st.session_state["setup_placement"] = parts[0]
    st.session_state["setup_turn"] = "Black" if parts[1] == "b" else "White"
    rights = parts[2] if len(parts) > 2 else "-"
    for letter in "KQkq":
        st.session_state[f"setup_{letter}"] = letter in rights
    st.session_state["setup_ep"] = parts[3] if len(parts) > 3 else "-"


def _setup_fen() -> str:
    state = st.session_state
    rights = "".join(letter for letter in "KQkq" if state[f"setup_{letter}"]) or "-"
    ep = state["setup_ep"].strip() or "-"
    return f"{state['setup_placement']} {'b' if state['setup_turn'] == 'Black' else 'w'} {rights} {ep} 0 1"


def _toggle_editing() -> None:
    if st.session_state["editing"]:
        board, _ = _position()
        _load_into_setup(board.fen() if board is not None else st.session_state["root"])
    else:  # leaving: the position set up becomes the position being analysed
        _start_game(_setup_fen(), [])
        _write_fen(st.session_state["root"])


def _clear_board() -> None:
    st.session_state["setup_placement"] = "8/8/8/8/8/8/8/8"
    st.session_state["setup_K"] = st.session_state["setup_Q"] = st.session_state["setup_k"] = st.session_state["setup_q"] = False
    st.session_state["setup_ep"] = "-"


def _start_board() -> None:
    _load_into_setup(tb.STARTING_FEN)


def _open(text: str) -> None:
    """Open a pasted or uploaded FEN or PGN as the position, with its moves, and say what happened."""
    try:
        loaded = loader.read_text(text)
    except loader.LoadError as error:
        st.session_state["open_message"] = ("error", str(error))
        return
    st.session_state["editing"] = False
    _start_game(loaded.root, list(loaded.moves), list(loaded.moves) or None)
    board, _ = _position()
    _show_in_box(board)
    what = f"Opened a game of {len(loaded.moves)} moves." if loaded.moves else "Opened the position."
    st.session_state["open_message"] = ("success", " ".join((what,) + loaded.notes))


def _open_pasted() -> None:
    _open(st.session_state["paste_text"])


def _open_file() -> None:
    _open_upload(st.session_state.get("open_file"))


def _open_upload(uploaded) -> None:
    """Open an uploaded .pgn, .fen or .txt file; a file that is too large or is not text is refused with a reason."""
    if uploaded is None:
        return
    raw = uploaded.getvalue()
    if len(raw) > loader.MAX_CHARS:
        st.session_state["open_message"] = ("error", "That file is too large to open here.")
        return
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        st.session_state["open_message"] = ("error", "That file is not text. Open a .pgn, .fen or .txt file.")
        return
    _open(text)


def _apply_edit(event) -> bool:
    """Take the piece placement the board reports in Set up position mode, once. True if it changed."""
    if not isinstance(event, dict) or event.get("id") == st.session_state.get("last_edit"):
        return False
    st.session_state["last_edit"] = event.get("id")
    placement = event.get("placement")
    if not _valid_placement(placement) or placement == st.session_state["setup_placement"]:
        return False
    st.session_state["setup_placement"] = placement
    return True


def _apply_drop(board, event) -> bool:
    """Play the move the board component reports, once, if it is legal here. True if the position changed."""
    if not isinstance(event, dict) or event.get("id") == st.session_state["last_event"]:
        return False
    st.session_state["last_event"] = event.get("id")
    try:
        move = tb.Move.from_uci(str(event.get("move", "")))
    except ValueError:
        return False
    if not board.is_legal(move):
        return False
    st.session_state["played"].append(move.uci())
    _leave_line_if_departed()
    board.push(move)
    _show_in_box(board)
    return True


def main() -> None:
    st.set_page_config(page_title="Tacktixs analysis board", layout="wide")
    st.title("Tacktixs analysis board")
    st.info(STUDY_NOTE, icon="📚")  # first on the page, outside every branch below: it is there in every state

    _init_state()
    depth = st.sidebar.slider("Engine depth", 1, 24, 12, help="Deeper is slower and stronger.")
    count = st.sidebar.slider("Lines to show", 1, 5, 3, key="count", help="Lines for Engine Mode, candidates for Human Mode.")
    st.sidebar.divider()
    st.sidebar.subheader("Human Mode")
    my_rating = st.sidebar.number_input("Your rating", 100, 4000, 1500, step=50, key="my_rating")
    opponent_rating = st.sidebar.number_input("Opponent rating", 100, 4000, 1500, step=50, key="opp_rating")
    chesscom = st.sidebar.checkbox("These are Chess.com ratings", key="chesscom",
                                   help="The models were trained on Lichess games, so Chess.com ratings are converted.")
    st.sidebar.caption(CHESSCOM_NOTE if chesscom else LICHESS_NOTE)
    human_depth = st.sidebar.slider("Human Mode search depth", 1, 12, 6, key="human_depth",
                                    help="How deep the engine looks at each move Human Mode considers. Deeper is slower.")

    box = st.container()
    left, right, human = st.columns([5, 4, 5])
    with box:
        editing = st.toggle("Set up position", key="editing", on_change=_toggle_editing,
                            help="Place, move and remove pieces freely, then choose whose move it is and who may castle.")

    if editing:
        with left:
            if _apply_edit((st.session_state.get("editor_component") or board_component.editor)(
                    placement=st.session_state["setup_placement"], key="editor")):
                st.rerun()
            _setup_controls()
        _start_game(_setup_fen(), [])
        _write_fen(st.session_state["root"])
    board, problems = _position()

    outcome = None
    if board is not None and not editing:
        with left:
            component = st.session_state.get("board_component") or board_component.board  # tests give a stand-in
            played = st.session_state["played"]
            event = component(fen=board.fen(), legal=[m.uci() for m in board.legal_moves()],
                              last_move=played[-1] if played else None, key="board")
            if _apply_drop(board, event):
                st.rerun()
            st.caption(("White" if board.turn else "Black") + " to move")
            back, reset = st.columns(2)
            back.button("Take back", on_click=_take_back, disabled=not played, use_container_width=True)
            reset.button("Reset to start position", on_click=_reset, use_container_width=True)
            if played:
                root = tb.Board(st.session_state["root"].strip())
                st.caption("Moves: " + view.san_line(root, tuple(played), limit=len(played)))
            line = st.session_state["line"]
            if line:
                st.session_state["step_ply"] = len(played)   # before the slider exists, so a move or take-back moves it
                st.slider("Step through the game: half-moves shown", 0, len(line), key="step_ply", on_change=_step)
            if st.session_state["line_note"]:
                st.caption(st.session_state["line_note"])
    if board is not None:
        outcome = board.outcome()

    with box:  # drawn above the board, created after the board component so a move can update it
        st.text_input("Position (FEN)", key="fen", on_change=_on_fen_typed, disabled=editing)
        _open_panel()

    with left:
        if board is not None:
            _copy_panel(board)

    with right:
        if board is None:
            if problems:
                st.error("This is not a position that can be analysed:\n\n" + "\n".join(f"- {p}" for p in problems))
            else:
                st.info("Enter a position as a FEN to see it and the engine's lines.")
            return
        if outcome is not None:
            st.success(f"The game is over: {outcome.termination.replace('_', ' ')} ({outcome.result()}). "
                       "There are no lines to show.")
            return
        _show_lines(board, depth, count)
    if board is not None and outcome is None:
        with human:
            _show_human(board, my_rating, opponent_rating, "chesscom" if chesscom else "lichess", count, human_depth)
    _review_panel(my_rating, opponent_rating, "chesscom" if chesscom else "lichess", count, human_depth)


def _human_files():
    """(settings, what is missing) for the engine, network and Opponent model that Human Mode and the review need."""
    settings = config.load_config()
    return settings, list(settings.problems) + ([settings.model_problem] if settings.model_problem else [])


def _show_human(board, my_rating: int, opponent_rating: int, scale: str, count: int, depth: int) -> None:
    st.subheader("Human Mode")
    provider = st.session_state.get("human_provider")  # the page's Human Mode seam: tests give it a stand-in answer
    ready, settings = True, None
    if provider is None:
        settings, missing = _human_files()
        if missing:
            st.warning("Human Mode is not set up:\n\n" + "\n".join(f"- {p}" for p in missing))
            ready = False
        else:
            provider = functools.partial(human_mode.run, engine=settings.engine, net=settings.net, model=settings.model)
    # an answer is kept per position, ratings and settings: stepping back to a position shows it again at once
    cache = st.session_state.setdefault("human_cache", {})
    key = (board.fen(), my_rating, opponent_rating, scale, count, depth,
           None if settings is None else (str(settings.engine), str(settings.net), str(settings.model)))
    asked = st.button("Analyse", key="analyse", disabled=not ready,
                      help="Rank the engine's best moves by how they are likely to work out against this opponent.")
    if asked and ready and key not in cache:
        try:
            with st.spinner("Human Mode is working…"):
                cache[key] = provider(board.fen(), my_rating, opponent_rating, scale=scale, candidates=count, depth=depth)
        except human_mode.HumanModeError as error:
            st.error(str(error))  # not cached: asking again tries again
            return
        while len(cache) > 32:
            cache.pop(next(iter(cache)))
    result = cache.get(key)
    if result is None:
        if ready:
            st.info("Press Analyse to rank the candidate moves for this position against the Opponent model at "
                    "these ratings.")
        return
    st.caption(f"Ratings: you {result.my_rating}, opponent {result.opponent_rating} (Lichess scale). {result.scale_note}")
    for warning in result.warnings:
        st.warning(warning)
    st.table([{"Move": c.san, "Engine": "mate" if abs(c.engine_cp) >= 10_000 else f"{c.engine_cp / 100:+.2f}",
               "Practical score": f"{c.practical_score:.2f}", "Blunder risk": f"{c.blunder_risk:.2f}",
               "Move difficulty": f"{c.difficulty:.2f}", "Played": f"{c.play_probability:.2f}"}
              for c in result.candidates])
    st.caption(HUMAN_CAPTION)


def _review_panel(my_rating: int, opponent_rating: int, scale: str, count: int, depth: int) -> None:
    """Game review: mark one side's moves of the game on the board as Objective best, Practical move, Blunder or Other."""
    count = max(count, REVIEW_MIN_CANDIDATES)   # with one candidate the Practical move would always be the best move
    state = st.session_state
    root = state["root"].strip()
    game = list(state["line"] or state["played"])   # the whole opened game, even if the board is stepped back in it
    st.divider()
    st.subheader("Review game")
    provider, settings, ready = state.get("review_provider"), None, True
    if provider is None:
        settings, missing = _human_files()
        if missing:
            st.warning("Game review is not set up:\n\n" + "\n".join(f"- {p}" for p in missing))
            ready = False
        else:
            provider = functools.partial(human_mode.run_review, engine=settings.engine, net=settings.net,
                                         model=settings.model)
    st.caption("Marks each move of one side of the game now on the board at your rating, one position at a time "
               "(about as long as one Analyse per move, comparing at least 3 candidate moves each). It runs in the background; nothing is stored or sent anywhere.")
    side = st.radio("Review the moves of", ["White", "Black"], key="review_side", horizontal=True)
    cache = state.setdefault("review_cache", {})
    key = (root, tuple(game), side == "White", my_rating, opponent_rating, scale, count, depth,
           None if settings is None else (str(settings.engine), str(settings.net), str(settings.model)))
    _collect_review(cache)   # before the button is drawn, so a finished review frees it at once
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
                return provider(root, line, white, my_rating, opponent_rating, scale=scale, candidates=count,
                                depth=depth, cancel=cancel, progress=progress)

            state["review"] = {"key": key, "root": root, "line": line, "job": game_review.ReviewJob(work).start()}
        running = state["review"].get("job") is not None
    review = state.get("review")
    if review is None:
        return
    job = review.get("job")
    if job is not None:   # running: always shown and cancellable, even if the board has since moved to another game
        if not _is_this_game(review):
            st.caption("A review of another game is still running.")
        st.button("Cancel review", key="review_cancel", on_click=job.cancel)
        st.fragment(run_every=1)(_review_progress)(job)
        return
    message = review.get("message")
    if message:
        (st.error if message[0] == "error" else st.info)(message[1])
    result = review.get("result")
    if not _is_this_game(review):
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


def _collect_review(cache: dict) -> None:
    """If the background review has finished, take what it produced: the result (kept per game and ratings), or why not."""
    review = st.session_state.get("review")
    job = None if review is None else review.get("job")
    if job is None or job.running:
        return
    review["job"] = None
    if job.result is not None:
        review["result"] = cache[review["key"]] = job.result
        while len(cache) > 16:
            cache.pop(next(iter(cache)))
    elif job.cancelled:
        review["message"] = ("info", "Review cancelled. Nothing was kept.")
    else:
        review["message"] = ("error", job.error)


def _review_progress(job) -> None:
    """Redrawn every second while the review runs; when it ends, the whole page is redrawn to show the result."""
    done, total = job.progress
    if not job.running:
        st.rerun(scope="app")
    st.progress(done / total if total else 0.0)
    st.caption(f"Reviewing: {done} of {total} positions done")


def _is_this_game(review) -> bool:
    """The review is of the game on the board: same start, and the board's moves are the start of the reviewed line."""
    state = st.session_state
    return review["root"] == state["root"].strip() and review["line"][:len(state["played"])] == state["played"]


def _setup_controls() -> None:
    st.radio("Side to move", ["White", "Black"], key="setup_turn", horizontal=True)
    st.caption("Castling still allowed")
    a, b, c, d = st.columns(4)
    a.checkbox("White O-O", key="setup_K")
    b.checkbox("White O-O-O", key="setup_Q")
    c.checkbox("Black O-O", key="setup_k")
    d.checkbox("Black O-O-O", key="setup_q")
    st.text_input("En passant square (or -)", key="setup_ep", max_chars=2)
    clear, start = st.columns(2)
    clear.button("Clear board", on_click=_clear_board, use_container_width=True)
    start.button("Start position", on_click=_start_board, use_container_width=True)


def _open_panel() -> None:
    with st.expander("Open a position or a game"):
        st.caption("Paste a FEN, or a PGN (the main line is opened), or open a file. "
                   "Links to game sites are not opened; paste the text itself.")
        st.text_area("FEN or PGN text", key="paste_text", height=120)
        st.button("Open", on_click=_open_pasted)
        st.file_uploader("…or open a .pgn, .fen or .txt file", type=["pgn", "fen", "txt"], key="open_file",
                         on_change=_open_file)
        message = st.session_state.get("open_message")
        if message:
            (st.error if message[0] == "error" else st.success)(message[1])


def _copy_panel(board) -> None:
    with st.expander("Copy the position or the game"):
        st.caption("FEN (use the copy icon in the corner of the box)")
        st.code(board.fen(), language=None)
        st.caption("PGN")
        st.code(loader.to_pgn(st.session_state["root"].strip(), st.session_state["played"]), language=None)


def _show_lines(board, depth: int, count: int) -> None:
    provider = st.session_state.get("analysis_provider")  # the page's analysis seam: tests give it a stand-in answer
    kwargs = {"depth": depth, "count": count}
    if provider is None:
        settings = config.load_config()
        if settings.problems:
            st.error("Engine Mode is not set up:\n\n" + "\n".join(f"- {p}" for p in settings.problems))
            return
        provider = engine_lines.analyse
        kwargs.update(engine=settings.engine, net=settings.net)
    # a position is analysed once per setting: reruns (a slider, an illegal drop, a take-back) reuse the answer
    cache = st.session_state.setdefault("analysis_cache", {})
    key = (board.fen(), depth, count, str(kwargs.get("engine")), str(kwargs.get("net")))
    if key not in cache:
        try:
            with st.spinner("Analysing…"):
                cache[key] = provider(board.fen(), **kwargs)
        except engine_lines.EngineError as error:
            st.error(str(error))
            return
        while len(cache) > 64:
            cache.pop(next(iter(cache)))
    lines = cache[key]
    white = board.turn
    st.subheader("Engine Mode")
    st.table([{"#": line.rank, "Score": view.score_text(line.cp, line.mate, white),
               "Depth": line.depth, "Line": view.san_line(board, line.pv)} for line in lines])
    st.caption("Scores are from White's point of view: positive is better for White, #3 means White mates in 3.")


main()
