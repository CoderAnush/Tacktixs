# Coding standards (judgement calls)

Read by `/code-review`. Mechanical rules are checks, not text: `cargo fmt`/`clippy`, ruff's unused-and-undefined-name rules and the test suites all run in CI (`.github/workflows/ci.yml`), and `scripts/release.ps1` loads the staged page. Only what no check can decide is here.

## Tests

- A test reaches code through a module's public names or through the page (AppTest), never by running a source file to get its private functions. The one exception is a scan that only looks for words in source (the "stores and sends nothing" test).
- A test file imports another test file's data, never its test class: unittest collects the class again and runs it twice.

## The analysis page (`tools/frontend`)

- One module per reason to change. `app.py` is layout and the drop handler; a panel's state, widgets and caching live in that panel's module, and position state lives in `game_state.py`.
- A widget that the page also writes to (the FEN box, a slider bound to session state) must tolerate the browser sending back the value it held a moment ago. `game_state.write_fen` and `on_fen_typed` are the pattern: text the page has just replaced is an echo, not typing.
- A change to layout, session state or widgets records a real-browser check in the PR (`docs/agents/browser-check.md`), and names what was not checked.

## Claims

- A number in a README or doc names its scale and its source document. A figure that was not measured is not written.
