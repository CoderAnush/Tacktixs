"""Check that the Tacktixs toolchain works on this machine.

Run with the venv's Python; see docs/dev-setup.md:

    C:\\data\\tacktixs\\venv\\Scripts\\python.exe scripts\\smoke_test.py

Exit code: 0 all checks pass, 1 something failed, 2 nothing failed but
something is blocked by a missing prerequisite or a Windows policy.
"""

import os
import pathlib
import re
import shutil
import subprocess
import sys
import time
from typing import NamedTuple

PASS, FAIL, BLOCKED = "PASS", "FAIL", "BLOCKED"

DATA_DIR = pathlib.Path(os.environ.get("TACKTIXS_DATA_DIR", r"C:\data\tacktixs"))
WORK_DIR = DATA_DIR / "smoke"
BULLET = DATA_DIR / "tools/bullet"
FASTCHESS = DATA_DIR / "tools/fastchess/fastchess-windows-x86-64/fastchess.exe"
# Third-party stand-ins until Tacktixs has its own engine.
ENGINES = {
    "akimbo-0.7.0": DATA_DIR / "tools/engines/akimbo-0.7.0/akimbo-0.7.0-win-avx2.exe",
    "akimbo-0.8.0": DATA_DIR / "tools/engines/akimbo-0.8.0/akimbo-0.8.0-avx2.exe",
}

BATCH_SIZE = 16_384  # the batch size of bullet's `simple` example
MAX_PIECES = 32


class Result(NamedTuple):
    check: str
    status: str
    detail: str


def failure(check, output):
    """A FAIL carrying the first error line, or BLOCKED if Windows refused to run a file."""
    if "error 4551" in output.lower() or "Application Control policy" in output:
        return Result(check, BLOCKED, "Smart App Control refused to run a file (error 4551); see docs/dev-setup.md")
    lines = [line.strip() for line in output.splitlines() if line.strip()]
    errors = [line for line in lines if "error" in line.lower()]
    return Result(check, FAIL, (errors or lines[-1:] or ["failed without output"])[0])


def exit_code(results):
    statuses = {result.status for result in results}
    return 1 if FAIL in statuses else 2 if BLOCKED in statuses else 0


def format_table(results):
    rows = [("Check", "Status", "Detail")] + [tuple(cell.replace("|", "\\|") for cell in row) for row in results]
    widths = [max(map(len, column)) for column in zip(*rows)]
    lines = ["| " + " | ".join(map(str.ljust, row, widths)) + " |" for row in rows]
    lines.insert(1, "|" + "|".join("-" * (width + 2) for width in widths) + "|")
    return "\n".join(lines)


def has_blackwell(arch_list):
    return "sm_120" in arch_list


def match_problem(output, expected_games):
    """Why a fastchess match does not count as finished, or None if it does."""
    finished = re.findall(r"^Finished game .*$", output, re.MULTILINE)
    for game in finished:
        if re.search(r"loses on time|illegal|disconnect|stall", game):
            return game
    if len(finished) != expected_games:
        return f"{len(finished)} of {expected_games} games finished"
    return None


def run(*command, cwd=None, target=None):
    """Run a command; return (succeeded, combined output)."""
    env = dict(os.environ)
    env["PATH"] = os.pathsep.join([str(pathlib.Path.home() / ".cargo/bin"), env["PATH"]])
    if target:
        env["CARGO_TARGET_DIR"] = str(DATA_DIR / "target" / target)
    program = shutil.which(str(command[0]), path=env["PATH"])
    if program is None:
        return False, f"error: {command[0]} not found"
    try:
        done = subprocess.run(
            [program, *map(str, command[1:])],
            cwd=cwd,
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            encoding="utf-8",
            errors="replace",
            timeout=1800,
        )
    except (OSError, subprocess.TimeoutExpired) as error:
        return False, f"error: {error}"
    return done.returncode == 0, done.stdout


def check_data_dir():
    name = "data directory"
    if not pathlib.Path(sys.prefix).resolve().is_relative_to(DATA_DIR.resolve()):
        return Result(name, FAIL, f"this Python is not the venv under {DATA_DIR}")
    missing = [folder for folder in ("data", "networks", "tools", "venv") if not (DATA_DIR / folder).is_dir()]
    if missing:
        return Result(name, FAIL, f"missing under {DATA_DIR}: {', '.join(missing)}")
    return Result(name, PASS, f"data, networks, tools and venv are under {DATA_DIR}")


def check_rust():
    """Compile, link and run a one-line program from scratch."""
    name = "Rust + MSVC build"
    probe = WORK_DIR / "rust-probe"
    (probe / "src").mkdir(parents=True, exist_ok=True)
    (probe / "Cargo.toml").write_text('[package]\nname = "probe"\nedition = "2024"\n\n[workspace]\n')
    (probe / "src/main.rs").write_text('fn main() {\n    println!("probe ran");\n}\n')
    for command in (["cargo", "clean"], ["cargo", "run", "--release"]):
        ok, output = run(*command, cwd=probe, target="rust-probe")
        if not ok:
            return failure(name, output)
    _, version = run("rustc", "-vV")
    if "probe ran" not in output or "pc-windows-msvc" not in version:
        return Result(name, FAIL, "the probe did not run, or rustc does not target MSVC")
    return Result(name, PASS, f"{version.splitlines()[0]}, MSVC target; built and ran a program")


def check_bullet_cpu():
    name = "bullet build (no GPU)"
    if not (BULLET / "Cargo.toml").exists():
        return Result(name, FAIL, f"no bullet checkout at {BULLET}")
    ok, output = run("cargo", "build", "--release", "--locked", "-p", "bullet-utils", cwd=BULLET, target="bullet")
    if ok:
        ok, output = run(DATA_DIR / "target/bullet/release/bullet-utils.exe", "help")
    if not ok:
        return failure(name, output)
    _, commit = run("git", "rev-parse", "--short=10", "HEAD", cwd=BULLET)
    return Result(name, PASS, f"commit {commit.strip()}; bullet-utils builds and runs")


def check_bullet_cuda():
    name = "bullet build (CUDA)"
    cuda_path = os.environ.get("CUDA_PATH")
    if not cuda_path or not pathlib.Path(cuda_path).is_dir():
        return Result(name, BLOCKED, "CUDA toolkit not installed, needs admin install (CUDA_PATH unset or missing)")
    ok, output = run(
        *("cargo", "build", "--release", "--locked", "-p", "bullet_lib", "--features", "cuda", "--example", "simple"),
        cwd=BULLET,
        target="bullet",
    )
    return Result(name, PASS, f"`simple` example built against {cuda_path}") if ok else failure(name, output)


def check_fastchess():
    name = "fastchess match"
    players = [arg for engine, path in ENGINES.items() for arg in ("-engine", f"cmd={path}", f"name={engine}")]
    WORK_DIR.mkdir(parents=True, exist_ok=True)
    ok, output = run(FASTCHESS, *players, "-each", "tc=5+0.05", "-rounds", "2", "-games", "2", cwd=WORK_DIR)
    if not ok:
        return failure(name, output)
    problem = match_problem(output, 4)
    if problem:
        return Result(name, FAIL, problem)
    return Result(name, PASS, f"4 games finished cleanly; stand-in engines {' vs '.join(ENGINES)}")


def check_gpu():
    name = "PyTorch GPU"
    try:
        import torch
    except (ImportError, OSError) as error:
        return failure(name, f"error: {error}")
    if torch.version.cuda is None:
        return Result(name, BLOCKED, f"torch {torch.__version__} is a CPU-only build; install the cu132 wheel")
    if not torch.cuda.is_available():
        return Result(name, FAIL, f"torch {torch.__version__} sees no CUDA device")
    arch_list = torch.cuda.get_arch_list()
    capability = "{}.{}".format(*torch.cuda.get_device_capability())
    if not has_blackwell(arch_list):
        return Result(name, FAIL, f"no Blackwell (sm_120) in {arch_list}")
    a, b = torch.rand(2, 1024, 1024)
    if not torch.allclose((a.cuda() @ b.cuda()).cpu(), a @ b, rtol=1e-3):
        return Result(name, FAIL, "GPU matrix multiply disagrees with the CPU")
    return Result(
        name,
        PASS,
        f"torch {torch.__version__}, {torch.cuda.get_device_name()}, compute capability {capability}, "
        f"archs {' '.join(arch_list)}; matrix multiply matches the CPU",
    )


def positions_per_second(hidden, device="cuda", seconds=5.0):
    """Training speed of a (768 -> hidden)x2 -> 1 network on synthetic positions already on the device."""
    import torch

    features = torch.randint(768, (2, BATCH_SIZE, MAX_PIECES), device=device)
    target = torch.rand(BATCH_SIZE, 1, device=device)
    accumulator = torch.nn.EmbeddingBag(768, hidden, mode="sum", device=device)
    bias = torch.nn.Parameter(torch.zeros(hidden, device=device))
    output = torch.nn.Linear(2 * hidden, 1, device=device)
    torch.nn.init.normal_(accumulator.weight, std=0.03)
    optimiser = torch.optim.AdamW([*accumulator.parameters(), bias, *output.parameters()])

    def train(steps):
        for _ in range(steps):
            sides = [(accumulator(side) + bias).clamp(0, 1).square() for side in features]
            loss = (output(torch.cat(sides, dim=1)).sigmoid() - target).square().mean()
            optimiser.zero_grad()
            loss.backward()
            optimiser.step()
        loss.item()  # waits for the GPU to finish

    train(20)
    steps, start = 0, time.perf_counter()
    while time.perf_counter() - start < seconds:
        train(20)
        steps += 20
    return steps * BATCH_SIZE / (time.perf_counter() - start)


def check_throughput(gpu):
    name = "training throughput"
    if gpu.status != PASS:
        return Result(name, BLOCKED, "needs the PyTorch GPU check to pass")
    try:
        speeds = [f"N={hidden}: {positions_per_second(hidden) / 1e6:.2f}M" for hidden in (128, 256, 512, 1024)]
    except RuntimeError as error:
        return failure(name, f"error: {error}")
    return Result(name, PASS, f"PyTorch proxy, not bullet; positions/s for (768->N)x2->1: {', '.join(speeds)}")


def main():
    gpu = check_gpu()
    results = [check_data_dir(), check_rust(), check_bullet_cpu(), check_bullet_cuda(), check_fastchess()]
    results += [gpu, check_throughput(gpu)]
    print(format_table(results))
    return exit_code(results)


if __name__ == "__main__":
    sys.exit(main())
