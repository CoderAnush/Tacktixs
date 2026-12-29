//! The UCI protocol: commands in, replies out.

use crate::fen;
use crate::movegen::legal_moves;
use crate::perft::divide;
use crate::position::Position;
use std::io::{self, BufRead, Write};

const NAME: &str = concat!("Tacktixs ", env!("CARGO_PKG_VERSION"));
const AUTHOR: &str = env!("CARGO_PKG_AUTHORS");

/// Answer commands until `quit` or the end of input.
pub fn run(mut input: impl BufRead, mut out: impl Write) -> io::Result<()> {
    // After a rejected `position` there is nothing to analyse until a valid one arrives;
    // answering for the previous position instead would mislead.
    let mut position = parse_position(&["startpos"]);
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
            ["position", ref setup @ ..] => {
                position =
                    parse_position(setup).map_err(|error| format!("invalid position: {error}"));
                if let Err(error) = &position {
                    writeln!(out, "info string {error}")?;
                }
            }
            ["go", "perft", ref depth @ ..] => match (depth, &mut position) {
                (_, Err(error)) => writeln!(out, "info string {error}")?,
                ([depth], Ok(position)) if let Ok(depth) = depth.parse() => {
                    go_perft(position, depth, &mut out)?;
                }
                _ => writeln!(out, "info string usage: go perft <depth>")?,
            },
            ["quit"] => return Ok(()),
            _ => {}
        }
        // A GUI waits for each reply before it sends more.
        out.flush()?;
    }
}

/// The position described by the words after `position`.
fn parse_position(setup: &[&str]) -> Result<Position, String> {
    let end = setup.iter().position(|&word| word == "moves");
    let (start, moves) = setup.split_at(end.unwrap_or(setup.len()));
    let mut position: Position = match start {
        ["startpos"] => fen::START.parse()?,
        ["fen", fields @ ..] => fields.join(" ").parse()?,
        _ => return Err("expected `startpos` or `fen <FEN>`".to_owned()),
    };
    for text in moves.iter().skip(1) {
        let m = *legal_moves(&position)
            .iter()
            .find(|m| m.to_string() == *text)
            .ok_or_else(|| format!("illegal move {text}"))?;
        position.make(m);
    }
    Ok(position)
}

fn go_perft(position: &mut Position, depth: u32, out: &mut impl Write) -> io::Result<()> {
    if depth == 0 {
        // Nothing to divide: the only leaf is the position itself.
        return writeln!(out, "Nodes searched: 1");
    }
    let mut total = 0;
    for (m, nodes) in divide(position, depth) {
        writeln!(out, "{m}: {nodes}")?;
        total += nodes;
    }
    writeln!(out, "\nNodes searched: {total}")
}
