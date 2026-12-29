# Development setup (Windows 11)

How to set up a machine for Tacktixs, and how to check that it worked. Everything large lives under `C:\data\tacktixs`, outside OneDrive ([ADR 0005](adr/0005-data-and-build-output-live-outside-onedrive.md)). To use another folder, set `TACKTIXS_DATA_DIR`.

## Check the toolchain

From the repo root:

```powershell
C:\data\tacktixs\venv\Scripts\python.exe scripts\smoke_test.py
```

It takes about two minutes the first time and prints one row per check.

| Status | Meaning | Exit code |
|---|---|---|
| PASS | The tool works | 0 if every check passes |
| FAIL | The tool is broken | 1 if any check fails |
| BLOCKED | A prerequisite is missing, or Windows refused to run a file | 2 if nothing fails but something is blocked |

The script's own tests run with `C:\data\tacktixs\venv\Scripts\python.exe -m unittest discover -s scripts`.

## Tool versions

These are the versions the results below were measured with, except where a row says otherwise.

| Tool | Version | Location |
|---|---|---|
| Rust (via rustup 1.29.3) | 1.101.0, `x86_64-pc-windows-msvc` | `%USERPROFILE%\.cargo\bin` |
| Visual Studio Build Tools 2022 | 17.14, MSVC 14.44.35207, Windows SDK 10.0.26100.0 | default |
| Python | 3.12.10 | venv at `C:\data\tacktixs\venv` |
| uv | 0.13.1 | on `PATH` |
| PyTorch | 2.16.0+cu132 needed; the CPU-only 2.16.0 is installed so far | in the venv |
| NVIDIA driver | 617.42 | system |
| CUDA Toolkit | 13.5 | not installed yet (see [step 5](#install-steps)) |
| bullet (MIT) | commit `70eebb8db94f873a35cfe9e6b617cece8a3ea2ec` | `C:\data\tacktixs\tools\bullet` |
| fastchess (MIT) | 1.8.3 (release `v1.8.3-alpha`) | `C:\data\tacktixs\tools\fastchess` |
| akimbo (MIT), stand-in engines | 0.7.0 and 0.8.0 | `C:\data\tacktixs\tools\engines` |

## Install steps

1. **Turn Smart App Control off.** Native development on Windows needs this. While it is on, Windows can refuse to run any unsigned program, including ones `cargo` has just built. The symptom is `An Application Control policy has blocked this file. (os error 4551)`, and it is intermittent: the same small program ran twice and was blocked on its third build. The owner turned it off on this machine on 2026-12-30. The setting is under Windows Security > App & browser control > Smart App Control. It is a system-wide protection, so this is the machine owner's decision.

2. **Install Rust, the MSVC build tools and uv**, then open a new terminal.

   ```powershell
   winget install --id Microsoft.VisualStudio.2022.BuildTools --exact --override "--passive --wait --add Microsoft.VisualStudio.Workload.VCTools --includeRecommended"
   winget install --id Rustlang.Rustup --exact
   winget install --id astral-sh.uv --exact
   rustup default stable-x86_64-pc-windows-msvc
   ```

3. **Create the data directory and venv.**

   ```powershell
   mkdir C:\data\tacktixs\data, C:\data\tacktixs\networks, C:\data\tacktixs\tools
   uv venv --python 3.12 C:\data\tacktixs\venv
   ```

4. **Install the CUDA build of PyTorch.** A plain `pip install torch` gives a CPU-only build on Windows. The long timeout matters on a slow connection, because the NVIDIA libraries are large.

   ```powershell
   $env:UV_HTTP_TIMEOUT = 900; $env:UV_HTTP_RETRIES = 8
   uv pip install --python C:\data\tacktixs\venv\Scripts\python.exe torch==2.16.0+cu132 numpy --default-index https://pypi.org/simple --index https://download.pytorch.org/whl/cu132 --index-strategy unsafe-best-match
   ```

5. **Install the CUDA Toolkit** from an administrator terminal, then open a new terminal so that `CUDA_PATH` is set. `bullet` links against the toolkit; PyTorch does not need it.

   ```powershell
   winget install --id Nvidia.CUDA --version 13.5 --exact
   ```

6. **Get bullet.**

   ```powershell
   git clone https://github.com/jw1912/bullet C:\data\tacktixs\tools\bullet
   git -C C:\data\tacktixs\tools\bullet checkout 70eebb8db94f873a35cfe9e6b617cece8a3ea2ec
   ```

7. **Get fastchess.** Download [`fastchess-windows-x86-64.zip`](https://github.com/Disservin/fastchess/releases/tag/v1.8.3-alpha) (SHA-256 `e4c66cceec4122d0638022da55e6841487a1dd9a4819685893749dbd7c645033`) and extract it so that the program is at `C:\data\tacktixs\tools\fastchess\fastchess-windows-x86-64\fastchess.exe`.

8. **Get the stand-in engines.** The smoke test plays two releases of [akimbo](https://github.com/jw1912/akimbo) against each other until Tacktixs has its own engine.

   | Download | Save under `C:\data\tacktixs\tools\engines` as | SHA-256 |
   |---|---|---|
   | [0.7.0](https://github.com/jw1912/akimbo/releases/download/v0.7.0/akimbo-0.7.0-win-avx2.exe) | `akimbo-0.7.0\akimbo-0.7.0-win-avx2.exe` | `b88c36d18e8052c8d8dae14a8dafc3b30eb299096d15e843b1185275c66c5932` |
   | [0.8.0](https://github.com/jw1912/akimbo/releases/download/v0.8.0/akimbo-0.8.0-avx2.exe) | `akimbo-0.8.0\akimbo-0.8.0-avx2.exe` | `4ba40b7372f4ba410fddeb14acb898a7dfb11043509900599efb5ac1645c93d9` |

## Results on the owner's machine (2026-12-30)

RTX 5050 Laptop GPU (8 GB), Ryzen 7 260, Smart App Control off. Four checks pass and three are blocked:

| Check                 | Status  | Detail                                                                       |
|-----------------------|---------|------------------------------------------------------------------------------|
| data directory        | PASS    | data, networks, tools and venv are under C:\data\tacktixs                    |
| Rust + MSVC build     | PASS    | rustc 1.101.0 (4fe83d837 2026-12-22), MSVC target; built and ran a program   |
| bullet build (no GPU) | PASS    | commit 70eebb8db9; bullet-utils builds and runs                              |
| bullet build (CUDA)   | BLOCKED | CUDA toolkit not installed, needs admin install (CUDA_PATH unset or missing) |
| fastchess match       | PASS    | 4 games finished cleanly; stand-in engines akimbo-0.7.0 vs akimbo-0.8.0      |
| PyTorch GPU           | BLOCKED | torch 2.16.0+cpu is a CPU-only build; install the cu132 wheel                |
| training throughput   | BLOCKED | needs the PyTorch GPU check to pass                                          |

### Still to do

The GPU checks are deferred until the CUDA Toolkit is installed. The GPU code in the smoke test has not run on a GPU yet.

1. Finish the CUDA Toolkit install (step 5).
2. Finish the PyTorch CUDA install (step 4). The last attempt stopped on 2026-12-30 with four NVIDIA packages not downloaded: `nvidia-cublas`, `nvidia-cusolver`, `nvidia-cusparse` and `nvidia-cufft`. The finished packages are cached, so running the command again continues from there. Setting `UV_CONCURRENT_DOWNLOADS=1` may help on a slow connection.
3. Run the smoke test in a new terminal, then replace the table above and record the arch list and training throughput here.

The throughput check is a **proxy**, not a `bullet` measurement. It trains a (768 → N)x2 → 1 network in PyTorch at batch size 16,384 on synthetic positions already in GPU memory, so it leaves out data loading. Once `bullet` builds with CUDA, its own training log reports `pos/sec`, which is the number to plan training runs with.

## Open questions from the research report

These settle the toolchain part of item 3 in section 10 of the [research report](research/tacktixs-engine-and-human-model.md).

| Question | Answer | Evidence |
|---|---|---|
| Compute capability of the laptop RTX 5050 | **12.0** (`sm_120`, Blackwell), the same as the desktop card | `nvidia-smi --query-gpu=name,compute_cap --format=csv`, driver 617.42 |
| Is the PyPI Windows wheel of PyTorch CPU-only? | **Yes**, for 2.16.0 on Python 3.12 | The installed PyPI wheel reports `2.16.0+cpu` and `torch.version.cuda` is `None`. The wheel is 132 MB, against 570 MB for `+cu132`, and its CUDA dependencies apply to Linux only. |
| Training throughput on this GPU | **Not measured yet** | Blocked, see [Still to do](#still-to-do) |
