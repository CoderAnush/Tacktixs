mod attacks;
mod eval;
mod fen;
mod magic;
mod movegen;
mod nnue;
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
    // Run UCI on a thread with 8 MB stack to accommodate deep search recursion.
    let builder = std::thread::Builder::new().stack_size(8 * 1024 * 1024);
    let handler = builder
        .spawn(|| {
            let _ = uci::run(io::stdin().lock(), io::stdout().lock());
        })
        .expect("spawn UCI thread");
    handler.join().expect("UCI thread panicked");
}
