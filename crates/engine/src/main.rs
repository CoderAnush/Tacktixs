mod attacks;
mod eval;
mod fen;
mod magic;
mod movegen;
mod perft;
mod position;
mod search;
mod tt;
mod types;
mod uci;
mod zobrist;

use std::io;

fn main() {
    magic::init();
    // An error here means the GUI has closed its end of the pipe: nobody is left to tell.
    let _ = uci::run(io::stdin().lock(), io::stdout().lock());
}
