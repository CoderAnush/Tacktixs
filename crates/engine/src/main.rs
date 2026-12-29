use std::io::{self, BufRead, Write};

const NAME: &str = concat!("Tacktixs ", env!("CARGO_PKG_VERSION"));
const AUTHOR: &str = "CoderAnush";

fn main() {
    let stdin = io::stdin();
    let mut out = io::stdout().lock();
    for line in stdin.lock().lines() {
        let Ok(line) = line else { break };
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
