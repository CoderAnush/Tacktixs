"""Where the analysis board finds the engine and its network: configuration, never hard-coded paths.

Order, for each of the two files: an environment variable, then next to the package (the release layout), then
(the engine only) the PATH. `Config.problems` says in words what is missing and where it looked.
"""
from __future__ import annotations

import os
import shutil
from dataclasses import dataclass, field
from pathlib import Path

HERE = Path(__file__).resolve().parent
ENGINE_VARIABLE = "TACKTIXS_ENGINE"
NET_VARIABLE = "TACKTIXS_NET"
MODEL_VARIABLE = "TACKTIXS_MODEL"
MODEL_NAMES = ("opponent-model.pt", "model.pt")   # the release layout, then the name the training tools write


@dataclass(frozen=True)
class Config:
    engine: Path | None
    net: Path | None
    problems: tuple[str, ...] = field(default=())   # what Engine Mode needs; Human Mode's model is reported apart
    model: Path | None = None                        # the Opponent model, needed by Human Mode only
    model_problem: str = ""


def _beside_the_package() -> list[Path]:
    # release layout: <package>/frontend/config.py with tacktixs.exe in <package>; the repository: two levels up
    return [HERE.parent, HERE.parents[1]]


def load_config(env=None) -> Config:
    env = os.environ if env is None else env
    problems: list[str] = []

    engine = None
    named = env.get(ENGINE_VARIABLE, "").strip()
    if named:
        engine = Path(named)
        if not engine.is_file():
            problems.append(f"{ENGINE_VARIABLE} points at {engine}, which is not a file.")
            engine = None
    else:
        candidates = [folder / name for folder in _beside_the_package() for name in ("tacktixs.exe", "tacktixs")]
        engine = next((p for p in candidates if p.is_file()), None)
        if engine is None:
            on_path = shutil.which("tacktixs")
            engine = Path(on_path) if on_path else None
        if engine is None:
            problems.append(f"The engine was not found. Set {ENGINE_VARIABLE} to the path of tacktixs.exe, or put it "
                            "next to the package or on the PATH.")

    net = None
    named = env.get(NET_VARIABLE, "").strip()
    if named:
        net = Path(named)
        if not net.is_file():
            problems.append(f"{NET_VARIABLE} points at {net}, which is not a file.")
            net = None
    else:
        net = next((p for p in (folder / "net1.nnue" for folder in _beside_the_package()) if p.is_file()), None)
        if net is None:
            problems.append(f"The network was not found. Set {NET_VARIABLE} to the path of net1.nnue, or put it next "
                            "to the package.")

    model, model_problem = None, ""
    named = env.get(MODEL_VARIABLE, "").strip()
    if named:
        model = Path(named)
        if not model.is_file():
            model_problem = f"{MODEL_VARIABLE} points at {model}, which is not a file."
            model = None
    else:
        model = next((p for p in (folder / name for folder in _beside_the_package() for name in MODEL_NAMES)
                      if p.is_file()), None)
        if model is None:
            model_problem = (f"The Opponent model was not found. Set {MODEL_VARIABLE} to the path of the model file, "
                             "or put opponent-model.pt next to the package.")
    return Config(engine, net, tuple(problems), model, model_problem)


def human_files(env=None) -> tuple[Config, list[str]]:
    """(settings, what is missing) for the engine, network and Opponent model that Human Mode and Game review need."""
    settings = load_config(env)
    return settings, list(settings.problems) + ([settings.model_problem] if settings.model_problem else [])
