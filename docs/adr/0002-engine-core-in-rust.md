# The engine core is written in Rust

The engine is a standalone UCI executable written in Rust (stable toolchain, `unsafe` confined to bitboard and NNUE hot paths). Rust shares a language with the `bullet` NNUE trainer so board code can serve both datagen and training, and two of the top three engines on CCRL 40/15 are Rust. The research found no primary-source speed difference between Rust and C++, so the choice rests on tooling, memory safety for make/unmake and transposition-table code, and trainer reuse.

## Considered Options

- **C++**: the language of Stockfish and most reference code, and `g++` is already installed; rejected for the tooling and safety reasons above.
- **Python plus a native extension**: rejected; GUIs and `fastchess` spawn engine processes, so the core must be a standalone executable.

## Consequences

Rust and the MSVC build tools are required on every development machine. Python is used only for the human model, data ETL and orchestration over UCI.
