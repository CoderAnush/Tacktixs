//! Behaviour of the engine as a GUI or `fastchess` sees it: a process speaking UCI over
//! stdin/stdout. These tests are the agreed seam for the engine (the UCI process boundary);
//! they never reach inside the crate.

use std::io::{Read, Write};
use std::process::{Command, Stdio};
use std::sync::mpsc;
use std::thread;
use std::time::{Duration, Instant};

/// Result of running the engine to completion.
struct Run {
    lines: Vec<String>,
    success: bool,
}

/// Start the engine, feed it `input`, close stdin, and collect everything it prints.
/// Fails the test if the engine does not exit within the timeout, so a hang is a failure
/// rather than a stuck test run.
fn run_engine(input: &str) -> Run {
    let mut child = Command::new(env!("CARGO_BIN_EXE_tacktixs"))
        .stdin(Stdio::piped())
        .stdout(Stdio::piped())
        .stderr(Stdio::null())
        .spawn()
        .expect("engine binary should start");

    let mut stdin = child.stdin.take().expect("piped stdin");
    let mut stdout = child.stdout.take().expect("piped stdout");

    let (tx, rx) = mpsc::channel();
    let reader = thread::spawn(move || {
        let mut text = String::new();
        stdout.read_to_string(&mut text).ok();
        tx.send(text).ok();
    });

    // The engine may legitimately quit before reading everything; ignore broken pipes.
    let _ = stdin.write_all(input.as_bytes());
    drop(stdin);

    let deadline = Instant::now() + Duration::from_secs(10);
    let status = loop {
        if let Some(status) = child.try_wait().expect("wait on engine") {
            break status;
        }
        if Instant::now() > deadline {
            let _ = child.kill();
            panic!("engine did not exit within 10s for input {input:?}");
        }
        thread::sleep(Duration::from_millis(10));
    };

    let text = rx
        .recv_timeout(Duration::from_secs(5))
        .expect("engine output");
    reader.join().expect("reader thread");
    Run {
        lines: text.lines().map(str::to_owned).collect(),
        success: status.success(),
    }
}

#[test]
fn uci_command_identifies_the_engine_and_ends_with_uciok() {
    let run = run_engine("uci\nquit\n");

    assert!(
        run.lines.iter().any(|l| l.starts_with("id name Tacktixs")),
        "expected an `id name Tacktixs ...` line, got {:?}",
        run.lines
    );
    assert!(
        run.lines.iter().any(|l| l.starts_with("id author ")),
        "expected an `id author ...` line, got {:?}",
        run.lines
    );
    assert_eq!(run.lines.last().map(String::as_str), Some("uciok"));
    assert!(run.success, "engine should exit with status 0");
}

#[test]
fn isready_is_answered_with_readyok() {
    let run = run_engine("isready\nquit\n");

    assert_eq!(run.lines, vec!["readyok"]);
    assert!(run.success, "engine should exit with status 0");
}

#[test]
fn unknown_commands_are_ignored_and_the_engine_keeps_answering() {
    let run = run_engine("frobnicate 1 2 3\n\n   \nisready\nquit\n");

    assert_eq!(run.lines, vec!["readyok"]);
    assert!(run.success);
}

#[test]
fn quit_stops_the_engine_before_later_commands_are_read() {
    let run = run_engine("quit\nisready\nuci\n");

    assert!(run.lines.is_empty(), "nothing after quit may be answered");
    assert!(run.success);
}

#[test]
fn engine_exits_cleanly_when_input_ends_without_quit() {
    let run = run_engine("isready\n");

    assert_eq!(run.lines, vec!["readyok"]);
    assert!(run.success);
}

#[test]
fn surrounding_whitespace_and_windows_line_endings_are_tolerated() {
    let run = run_engine("  isready  \r\nquit\r\n");

    assert_eq!(run.lines, vec!["readyok"]);
    assert!(run.success);
}
