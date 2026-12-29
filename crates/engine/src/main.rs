mod attacks;
mod fen;
mod movegen;
mod perft;
mod position;
mod search;
mod types;
mod uci;

use std::io;

fn main() {
    // An error here means the GUI has closed its end of the pipe: nobody is left to tell.
    let _ = uci::run(io::stdin().lock(), io::stdout().lock());
}
