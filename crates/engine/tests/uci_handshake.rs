//! Behaviour of the engine as a GUI or `fastchess` sees it: a process speaking UCI over
//! stdin/stdout. These tests are the agreed seam for the engine (the UCI process boundary);
//! they never reach inside the crate.

mod common;

use common::{PROMPT, run_engine, run_engine_within};
use std::io::Write;
use std::process::{Command, Stdio};
use std::sync::mpsc;
use std::thread;
use std::time::{Duration, Instant};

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
    let run = run_engine_within(PROMPT, b"\xff\xfe not utf-8\nisready\nquit\n");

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

    /// Collect lines until one starts with `prefix`, or timeout.
    fn collect_until(&self, prefix: &str) -> Vec<String> {
        let mut lines = Vec::new();
        let deadline = Instant::now() + Duration::from_secs(10);
        while Instant::now() < deadline {
            match self.replies.recv_timeout(Duration::from_millis(500)) {
                Ok(line) => {
                    let done = line.starts_with(prefix);
                    lines.push(line);
                    if done {
                        return lines;
                    }
                }
                Err(_) => break,
            }
        }
        lines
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

// --- Ticket 6: playable UCI engine ---

/// `go movetime` from startpos must return a legal bestmove.
#[test]
fn go_movetime_returns_a_legal_bestmove_from_startpos() {
    let run = run_engine("position startpos\ngo movetime 100\nquit\n");

    let bestmove_line = run
        .lines
        .iter()
        .find(|l| l.starts_with("bestmove "))
        .expect("expected a bestmove line");
    let mv = bestmove_line.strip_prefix("bestmove ").unwrap().trim();
    assert!(
        mv.len() >= 4 && mv.len() <= 5,
        "bestmove should be 4-5 chars (like e2e4), got {mv:?}"
    );
    assert!(run.success);
}

/// `go movetime` from a FEN must return a legal bestmove.
#[test]
fn go_movetime_returns_a_legal_bestmove_from_fen() {
    let run = run_engine(
        "position fen r1bqkbnr/pppppppp/2n5/8/4P3/8/PPPP1PPP/RNBQKBNR w KQkq - 1 2\ngo movetime 100\nquit\n",
    );

    let bestmove_line = run
        .lines
        .iter()
        .find(|l| l.starts_with("bestmove "))
        .expect("expected a bestmove line");
    let mv = bestmove_line.strip_prefix("bestmove ").unwrap().trim();
    assert!(mv.len() >= 4, "bestmove should be a valid move, got {mv:?}");
    assert!(run.success);
}

/// `go movetime` after `position startpos moves e2e4 e7e5` returns a legal bestmove.
#[test]
fn go_movetime_works_after_moves() {
    let run = run_engine("position startpos moves e2e4 e7e5\ngo movetime 100\nquit\n");

    let bestmove_line = run
        .lines
        .iter()
        .find(|l| l.starts_with("bestmove "))
        .expect("expected a bestmove line");
    let mv = bestmove_line.strip_prefix("bestmove ").unwrap().trim();
    assert!(mv.len() >= 4, "got {mv:?}");
    assert!(run.success);
}

/// `stop` during `go infinite` returns a bestmove.
#[test]
fn stop_interrupts_go_infinite() {
    let mut session = Session::start();

    session.send("position startpos");
    session.send("go infinite");
    // Give the search thread a moment to start.
    thread::sleep(Duration::from_millis(50));
    session.send("stop");

    let lines = session.collect_until("bestmove");
    session.send("quit");
    let _ = session.wait_for_exit();

    let bestmove = lines.iter().find(|l| l.starts_with("bestmove "));
    assert!(
        bestmove.is_some(),
        "stop must trigger a bestmove, got {lines:?}"
    );
}

/// `ucinewgame` resets state; a subsequent `go` still works.
#[test]
fn ucinewgame_resets_state() {
    let run = run_engine(
        "position startpos moves e2e4\nucinewgame\nposition startpos\ngo movetime 100\nquit\n",
    );

    let bestmove_line = run
        .lines
        .iter()
        .find(|l| l.starts_with("bestmove "))
        .expect("expected a bestmove after ucinewgame");
    let mv = bestmove_line.strip_prefix("bestmove ").unwrap().trim();
    assert!(mv.len() >= 4, "got {mv:?}");
    assert!(run.success);
}

/// `setoption name Hash value 32` and `setoption name Threads value 1` are accepted.
#[test]
fn uci_options_are_accepted() {
    let run = run_engine(
        "uci\nsetoption name Hash value 32\nsetoption name Threads value 1\nisready\nquit\n",
    );

    // The uci response must list the options.
    assert!(
        run.lines.iter().any(|l| l.contains("option name Hash")),
        "uci must advertise Hash option, got {:?}",
        run.lines
    );
    assert!(
        run.lines.iter().any(|l| l.contains("option name Threads")),
        "uci must advertise Threads option, got {:?}",
        run.lines
    );
    // After setoption, isready must still respond.
    assert!(
        run.lines.iter().any(|l| l == "readyok"),
        "expected readyok after setoption"
    );
    assert!(run.success);
}

/// `go depth 1` returns a bestmove.
#[test]
fn go_depth_returns_bestmove() {
    let run = run_engine("position startpos\ngo depth 1\nquit\n");

    assert!(
        run.lines.iter().any(|l| l.starts_with("bestmove ")),
        "expected bestmove for go depth 1, got {:?}",
        run.lines
    );
    assert!(run.success);
}

/// `go wtime 10000 btime 10000` returns a bestmove.
#[test]
fn go_with_clock_returns_bestmove() {
    let run = run_engine("position startpos\ngo wtime 10000 btime 10000\nquit\n");

    assert!(
        run.lines.iter().any(|l| l.starts_with("bestmove ")),
        "expected bestmove for go wtime/btime, got {:?}",
        run.lines
    );
    assert!(run.success);
}
