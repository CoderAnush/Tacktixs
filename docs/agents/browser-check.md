# Real-browser check of the Analysis board

Page tests (Streamlit's AppTest) cannot see what a browser does: widget values echoed back late, reruns that queue, the packaged file layout. Real Chrome found two bugs the suites missed (the game wiped when the slider was dragged fast; a stale engine table while reruns queued). **A change to the page's layout, session state or widgets is done when it has passed this check**, and the PR says what it did and did not check.

## Start the page with the real engine

Port 8532 is free by convention (the packaged app uses 8530). Run from the repo root:

```
TACKTIXS_ENGINE=C:/data/tacktixs/target/release/tacktixs.exe \
TACKTIXS_NET=C:/data/tacktixs/nets/big512/net1.nnue \
TACKTIXS_MODEL=C:/data/tacktixs/opponent/full-64x8-stage2/model.pt \
  C:/data/tacktixs/venv/Scripts/python.exe -m streamlit run tools/frontend/app.py \
  --server.port 8532 --server.address localhost --server.headless true --browser.gatherUsageStats false
```

Without the three variables Engine Mode and Human Mode show "not set up", which is enough for layout work but not for Analyse or Review.

## Drive it (Claude in Chrome)

Done when each item below has been seen on screen, not inferred from the code.

1. Open a game: expand "Open a position or a game", type `1. e4 e5 2. Nf3 Nc6 3. Bb5 a6`, press Open. Expect "Opened a game of 6 moves."
2. Find elements with `find`, then act on the returned refs. Refs change after every reload, so `find` again after `navigate`.
3. Bursts: press a key with `repeat: 4`, then wait 10 s. Each rerun with the real engine takes a few seconds and four queued reruns take about twenty, so an early read shows the old table. Wait until the status widget is idle.
4. Read state with JavaScript instead of screenshots: the FEN box is `input[aria-label="Position (FEN)"]`; captions are `[data-testid=stCaptionContainer]`; the engine table rows are `[data-testid=stTable] tbody tr`. A screenshot taken mid-rerun shows a half-drawn page.
5. Cover the paths the change touches, then the neighbours: stepping fast, an illegal drop, Analyse, a review with Cancel, a finished game (`1. f3 e5 2. g4 Qh4#`).

## Stop what you started

Close the tab with `tabs_close_mcp`. Stop the server by its port, so nothing shared is touched:

```
$c = Get-NetTCPConnection -LocalPort 8532 -State Listen; taskkill /T /F /PID ($c.OwningProcess | Select-Object -Unique)
```

The acceptance run (`scripts/acceptance-status.ps1`) shares this machine and is never stopped for a browser check.
