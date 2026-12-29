use std::io::{self, BufRead, Write};

const NAME: &str = concat!("Tacktixs ", env!("CARGO_PKG_VERSION"));
const AUTHOR: &str = env!("CARGO_PKG_AUTHORS");

fn main() {
    let mut input = io::stdin().lock();
    let mut out = io::stdout().lock();
    let mut raw = Vec::new();

    loop {
        raw.clear();
        // Read bytes, not `String`s: a GUI may send a line that is not valid UTF-8, and that
        // must be treated as an unknown command rather than ending the engine.
        match input.read_until(b'\n', &mut raw) {
            Ok(0) | Err(_) => break,
            Ok(_) => {}
        }
        let line = String::from_utf8_lossy(&raw);
        match line.trim() {
            "uci" => {
                let _ = writeln!(out, "id name {NAME}");
                let _ = writeln!(out, "id author {AUTHOR}");
                let _ = writeln!(out, "uciok");
                let _ = out.flush();
            }
            "isready" => {
                let _ = writeln!(out, "readyok");
                let _ = out.flush();
            }
            "quit" => break,
            _ => {}
        }
    }
}
