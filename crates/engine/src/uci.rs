//! The UCI protocol: commands in, replies out.

use crate::fen;
use crate::perft::divide;
use crate::position::Position;
use std::io::{self, BufRead, Write};

const NAME: &str = concat!("Tacktixs ", env!("CARGO_PKG_VERSION"));
const AUTHOR: &str = env!("CARGO_PKG_AUTHORS");

/// Answer commands until `quit` or the end of input.
pub fn run(mut input: impl BufRead, mut out: impl Write) -> io::Result<()> {
    let mut position: Position = fen::START.parse().expect("the start position is valid");
    let mut raw = Vec::new();

    loop {
        raw.clear();
        // Read bytes, not `String`s: a GUI may send a line that is not valid UTF-8, and that
        // must be treated as an unknown command rather than ending the engine.
        if input.read_until(b'\n', &mut raw)? == 0 {
            return Ok(());
        }
        let line = String::from_utf8_lossy(&raw);
        let words: Vec<&str> = line.split_whitespace().collect();
        match words[..] {
            ["uci"] => {
                writeln!(out, "id name {NAME}")?;
                writeln!(out, "id author {AUTHOR}")?;
                writeln!(out, "uciok")?;
            }
            ["isready"] => writeln!(out, "readyok")?,
            ["position", "fen", ref fen @ ..] => {
                if let Ok(new) = fen.join(" ").parse() {
                    position = new;
                }
            }
            ["go", "perft", depth] => {
                if let Ok(depth) = depth.parse() {
                    go_perft(&mut position, depth, &mut out)?;
                }
            }
            ["quit"] => return Ok(()),
            _ => {}
        }
        // A GUI waits for each reply before it sends more.
        out.flush()?;
    }
}

fn go_perft(position: &mut Position, depth: u32, out: &mut impl Write) -> io::Result<()> {
    let mut total = 0;
    for (m, nodes) in divide(position, depth) {
        writeln!(out, "{m}: {nodes}")?;
        total += nodes;
    }
    writeln!(out, "\nNodes searched: {total}")
}
