"""Human Mode for the page: one call that returns ranked candidates or raises `HumanModeError` with a sentence to show.

    run(fen, my_rating, opponent_rating, *, scale, candidates, depth, engine, net, model) -> Recommendations

The ranking itself is `tools/humanmode/recommend.py`; this adds what a page needs around it: the real engine and the
Opponent model are built here (the model once per process, the engine per call and closed afterwards), and anything that
goes wrong becomes one `HumanModeError`, so the page shows a message instead of a stack trace. Ratings are Lichess
ratings; `scale="chesscom"` applies the rule-of-thumb conversion in `ratings.py` and the result says so.

For analysis and study only; not for assistance in live rated games.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

HUMANMODE = Path(__file__).resolve().parents[1] / "humanmode"
sys.path.insert(0, str(HUMANMODE))
import recommend as rec  # noqa: E402

_PREDICTORS: dict = {}


class HumanModeError(RuntimeError):
    """Human Mode could not give an answer; the message says why, in a sentence for the person using the page."""


def _predictor(model: Path):
    key = str(model)
    if key not in _PREDICTORS:
        import predictor  # imports torch: only when Human Mode is first used
        _PREDICTORS[key] = predictor.OpponentPredictor.from_files(model, rec.ARTIFACTS / "calibration.json", "cpu")
    return _PREDICTORS[key]


class _Real:
    """The real engine process and the cached model, as the assessor the ranking needs."""

    def __init__(self, engine: Path, net: Path, model: Path, depth: int) -> None:
        import assessor as asr
        import blunder_map
        import uci_client
        self.engine = uci_client.Engine(str(engine), depth=depth, eval_file=str(net))
        try:
            coefficients = json.loads((rec.ARTIFACTS / "blunder-map.json").read_text())["coefficients"]
            self._inner = asr.Assessor(self.engine, _predictor(model), blunder_map=blunder_map.as_function(coefficients))
        except BaseException:
            self.engine.close()
            raise

    def assess(self, *args, **kwargs):
        return self._inner.assess(*args, **kwargs)

    def close(self) -> None:
        self.engine.close()


def _check_files(engine, net, model) -> None:
    for what, path in (("engine", engine), ("network", net), ("Opponent model", model)):
        if path is None or not Path(path).is_file():
            raise HumanModeError(f"The {what} was not found{'' if path is None else f' at {path}'}, so Human Mode "
                                 "cannot run. Engine Mode is not affected.")


def run(fen, my_rating, opponent_rating, *, scale: str = "lichess", candidates: int = 3, depth: int = 6,
        engine=None, net=None, model=None, assessor=None):
    """Rank the candidates; `assessor` is the test seam (a stand-in for the engine and the models)."""
    owned = assessor is None
    try:
        if owned:
            _check_files(engine, net, model)
            assessor = _Real(Path(engine), Path(net), Path(model), depth)
        return rec.recommend(fen, my_rating, opponent_rating, assessor=assessor, scale=scale, candidates=candidates)
    except HumanModeError:
        raise
    except ValueError as error:   # an impossible or finished position, a rating out of range
        raise HumanModeError(str(error)) from None
    except Exception as error:    # the engine died, the model file is unreadable, the GPU/CPU ran out of memory
        raise HumanModeError(f"Human Mode failed: {type(error).__name__}: {error}") from error
    finally:
        close = getattr(assessor, "close", None)
        if close is not None:
            close()


def run_review(root, moves, white, my_rating, opponent_rating, *, scale: str = "lichess", candidates: int = 3,
               depth: int = 6, engine=None, net=None, model=None, assessor=None,
               cancel=lambda: False, progress=lambda done, total: None):
    """Review one side's moves of a game (see game_review.py) with one engine for the whole job, closed at the end."""
    import game_review
    owned = assessor is None
    try:
        if owned:
            _check_files(engine, net, model)
            assessor = _Real(Path(engine), Path(net), Path(model), depth)
        return game_review.review_game(root, moves, white, my_rating, opponent_rating, assessor=assessor, scale=scale,
                                       candidates=candidates, cancel=cancel, progress=progress)
    except (HumanModeError, game_review.Cancelled):
        raise
    except ValueError as error:
        raise HumanModeError(str(error)) from None
    except Exception as error:  # noqa: BLE001
        raise HumanModeError(f"Game review failed: {type(error).__name__}: {error}") from error
    finally:
        close = getattr(assessor, "close", None)
        if close is not None:
            close()

