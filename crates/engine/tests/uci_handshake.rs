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
    run_engine_bytes(input.as_bytes())
}

/// Like [`run_engine`], for input that is not valid UTF-8.
fn run_engine_bytes(input: &[u8]) -> Run {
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
    let _ = stdin.write_all(input);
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

#[test]
fn a_line_that_is_not_valid_utf8_is_ignored_like_any_unknown_command() {
    let run = run_engine_bytes(b"\xff\xfe not utf-8\nisready\nquit\n");

    assert_eq!(run.lines, vec!["readyok"]);
    assert!(run.success);
}

/// Start the engine and keep its pipes open, the way a GUI does.
struct Session {
    child: std::process::Child,
    stdin: std::process::ChildStdin,
    replies: mpsc::Receiver<String>,
}

impl Session {
    fn start() -> Session {
        use std::io::{BufRead, BufReader};

        let mut child = Command::new(env!("CARGO_BIN_EXE_tacktixs"))
            .stdin(Stdio::piped())
            .stdout(Stdio::piped())
            .stderr(Stdio::null())
            .spawn()
            .expect("engine binary should start");
        let stdin = child.stdin.take().expect("piped stdin");
        let stdout = child.stdout.take().expect("piped stdout");

        let (tx, replies) = mpsc::channel();
        thread::spawn(move || {
            for line in BufReader::new(stdout).lines().map_while(Result::ok) {
                if tx.send(line).is_err() {
                    break;
                }
            }
        });
        Session {
            child,
            stdin,
            replies,
        }
    }

    fn send(&mut self, line: &str) {
        writeln!(self.stdin, "{line}").expect("send command");
        self.stdin.flush().expect("flush stdin");
    }

    fn next_reply(&self) -> Option<String> {
        self.replies.recv_timeout(Duration::from_secs(5)).ok()
    }

    /// Wait for the engine to exit on its own; kills it and returns `None` on timeout.
    fn wait_for_exit(&mut self) -> Option<std::process::ExitStatus> {
        let deadline = Instant::now() + Duration::from_secs(5);
        while Instant::now() < deadline {
            if let Some(status) = self.child.try_wait().expect("wait on engine") {
                return Some(status);
            }
            thread::sleep(Duration::from_millis(10));
        }
        let _ = self.child.kill();
        None
    }
}

/// A GUI keeps the pipe open and waits for each reply before sending more. Replies must
/// therefore be flushed immediately, not when the engine exits.
#[test]
fn replies_arrive_while_stdin_is_still_open() {
    let mut session = Session::start();

    session.send("isready");
    let reply = session.next_reply();

    session.send("quit");
    let exited = session.wait_for_exit();

    assert_eq!(
        reply.as_deref(),
        Some("readyok"),
        "readyok must arrive before stdin is closed"
    );
    assert!(exited.is_some_and(|s| s.success()));
}

/// `quit` must end the engine by itself; a GUI does not close the pipe first.
#[test]
fn quit_exits_the_engine_even_though_stdin_is_still_open() {
    let mut session = Session::start();

    session.send("quit");
    let exited = session.wait_for_exit();

    assert!(
        exited.is_some_and(|s| s.success()),
        "engine must exit with status 0 after `quit`, without waiting for end of input"
    );
}
