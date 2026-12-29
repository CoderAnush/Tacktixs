//! Shared driver for the UCI process boundary: run the real engine binary and collect what it
//! prints.

use std::io::{Read, Write};
use std::process::{Command, Stdio};
use std::sync::mpsc;
use std::thread;
use std::time::{Duration, Instant};

/// Long enough for any command that should answer at once.
pub const PROMPT: Duration = Duration::from_secs(10);

/// Result of running the engine to completion.
pub struct Run {
    pub lines: Vec<String>,
    pub success: bool,
}

/// Start the engine, feed it `input`, close stdin, and collect everything it prints.
pub fn run_engine(input: &str) -> Run {
    run_engine_within(PROMPT, input.as_bytes())
}

/// Like [`run_engine`], for input that takes longer to answer or is not valid UTF-8.
/// Fails the test if the engine does not exit within `limit`, so a hang is a failure rather
/// than a stuck test run.
pub fn run_engine_within(limit: Duration, input: &[u8]) -> Run {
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

    let deadline = Instant::now() + limit;
    let status = loop {
        if let Some(status) = child.try_wait().expect("wait on engine") {
            break status;
        }
        if Instant::now() > deadline {
            let _ = child.kill();
            panic!(
                "engine did not exit within {limit:?} for input {:?}",
                String::from_utf8_lossy(input)
            );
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
