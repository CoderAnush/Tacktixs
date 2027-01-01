# Memory of the Analysis board: idle and one full Analyse

Measured 2026-12-31 for ticket #62, to judge the public deploy (#64) on a number. Study and analysis only.

## Method

- Machine: the author's laptop, AMD Ryzen 7 260, 15.1 GB RAM, Windows 11. Python 3.12, `torch 2.14.1+cu130` (the CUDA build, run on the CPU: `device="cpu"`), Streamlit 1.69.0, Chrome.
- Server started from the repository with the real engine (`tacktixs.exe`), network (`net1.nnue`) and Opponent model (`model.pt`):
  `python -m streamlit run tools/frontend/app.py --server.address localhost` (one session, one browser tab).
- `tools/frontend/measure_memory.ps1` sampled every 0.4 s the **working set** summed over the server process and every process it started (the engine, which lives only while an Analyse runs). A phase label, appended by hand before each step, is stored in each sample. Working set counts RAM the process holds now; pages shared between processes count in each, so the sum slightly over-counts.
- Cross-check: Windows' own **peak working set** of the server process (`Get-Process ... PeakWorkingSet64`), which cannot miss a spike between two samples.
- Steps: server started, no page open; page opened (Engine Mode's lines shown, nothing else); **Analyse 1** (cold: loads the Opponent model, starts an engine, Engine Mode's lines were already shown); idle; **Analyse 2** (warm: rating changed so it is not served from the cache); idle. Start position, default settings (engine depth 12, 3 lines, Human Mode depth 6, 1500 vs 1500). Raw samples: `docs/memory-measurement-2026-12-31.csv`.
- A first version of the sampler also summed private bytes; the figure was wrong once the model was loaded (a median of 1 MB beside a peak near 1 GB), so that column was dropped and is not reported. Windows reported for the server process alone: private bytes 1,065 MB now and a peak commit of 1,129 MB, read once at the end.

## Results (MB)

| Phase | Samples | Working set, median | Working set, peak |
|---|---|---|---|
| Server started, no page open | 26 | 62 | 62 |
| Page open, idle (Engine Mode lines shown) | 26 | 125 | 145 |
| Analyse 1 (cold) | 72 | 670 | 691 |
| Idle after Analyse 1 | 12 | 670 | 670 |
| Analyse 2 (warm) | 33 | 641 | 697 |
| Idle after Analyse 2 | 93 | 641 | 641 |

- The CSV also holds 36 further rows under the last label with `0` (the server had already been stopped); they are left out of the last row above.
- **Peak of the whole run: 697 MB** (server plus engine). The server process alone peaked at **675 MB** by Windows' own record (read by hand at the end of the run: the committed CSV has the four columns of the sampler as it was then, and `measure_memory.ps1` now also writes that peak into every line, so this figure is not in the CSV), so the engine adds about 20 MB while it runs (inferred from the difference, not measured on its own).
- The model stays loaded after the first Analyse (it is cached per process), so memory does not fall back to the idle-page figure; it stays near 640 to 670 MB.
- Concurrency was **not** measured. By construction the model is shared by every session in the process, and each Analyse starts its own engine, so several people analysing at once should add roughly the engine's ~20 MB each plus their session state; that is an expectation, not a measurement.

## The limit it is compared with

- Source: Streamlit's documentation, "Manage your app", section "App resources and limits", https://docs.streamlit.io/deploy/streamlit-community-cloud/manage-your-app, read 2026-12-31. It gives, "as of February 2024" and approximately: memory **690 MB minimum, 2.7 GB maximum**; CPU 0.078 cores minimum, 2 cores maximum; storage 50 GB maximum. It says these limits may change at any time without notice, that an app at its limits may be throttled or stop working, and that all Community Cloud users have the same limits. The page carries no later date, so the figures are almost three years old and must be checked in the live Community Cloud settings before deploying. The page does not mention a GPU.
- Older forum posts quote 1 GB; the page above is the first-party source and is used here.

## Verdict

**Fits under the published maximum, but not with a margin against the published minimum.** The peak of 697 MB is about a quarter of the 2.7 GB maximum, and the cold load of the model is the peak, not something that grows; but it is slightly above the 690 MB minimum, and the limits are almost three years old. Two honest qualifications:

1. 697 MB is slightly above the *minimum* figure of 690 MB. If the host gives an app only its minimum under load, this would be tight; the documentation describes the 2.7 GB as the maximum an app may use, not a guarantee.
2. This was measured on Windows with the CUDA build of `torch` on the CPU. A Linux CPU-only `torch` will differ (likely smaller, not measured) and the cloud's accounting of memory may differ from a Windows working set.

## What this does not settle for #64

Memory is not the only question. This measurement says nothing about: the engine (`tacktixs.exe`) is a Windows build, so the cloud would need a Linux build of it; the network (0.8 MB) and Opponent model (38 MB) are not in git and would have to come from somewhere the cloud app can read; the `torch` install on the cloud; start-up time on 2 CPU cores (an Analyse took about 20 s here the first time); and the owner's login and the decision to publish. Those stay with ticket #64.
