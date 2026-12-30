//! Self-play data generation, at the process boundary: `tacktixs datagen ...` writes training
//! data in chunk files that `bullet-utils convert --from text` reads, and can be stopped and
//! restarted without redoing finished work.

use std::fs;
use std::path::{Path, PathBuf};
use std::process::{Command, Output};

/// A scratch directory unique to one test, removed when dropped.
struct Scratch(PathBuf);

impl Scratch {
    fn new(name: &str) -> Scratch {
        let dir =
            std::env::temp_dir().join(format!("tacktixs-datagen-{}-{name}", std::process::id()));
        let _ = fs::remove_dir_all(&dir);
        fs::create_dir_all(&dir).unwrap();
        Scratch(dir)
    }

    fn path(&self) -> &Path {
        &self.0
    }
}

impl Drop for Scratch {
    fn drop(&mut self) {
        let _ = fs::remove_dir_all(&self.0);
    }
}

fn datagen(out: &Path, extra: &[&str]) -> Output {
    Command::new(env!("CARGO_BIN_EXE_tacktixs"))
        .arg("datagen")
        .args(["--out", out.to_str().unwrap()])
        .args([
            "--nodes",
            "300",
            "--chunk-games",
            "2",
            "--seed",
            "11",
            "--threads",
            "2",
        ])
        .args(extra)
        .output()
        .expect("engine binary should start")
}

fn chunk_names(dir: &Path) -> Vec<String> {
    let mut names: Vec<String> = fs::read_dir(dir)
        .unwrap()
        .map(|e| e.unwrap().file_name().into_string().unwrap())
        .filter(|n| n.starts_with("chunk-") && n.ends_with(".txt"))
        .collect();
    names.sort();
    names
}

#[test]
fn writes_bullet_text_lines_with_a_white_relative_score_and_a_game_result() {
    let scratch = Scratch::new("format");
    let output = datagen(scratch.path(), &["--games", "4"]);
    assert!(output.status.success(), "{output:?}");

    let names = chunk_names(scratch.path());
    assert_eq!(names, ["chunk-000000.txt", "chunk-000001.txt"]);

    let mut lines = 0;
    for name in names {
        for line in fs::read_to_string(scratch.path().join(name))
            .unwrap()
            .lines()
        {
            let fields: Vec<&str> = line.split(" | ").collect();
            assert_eq!(fields.len(), 3, "FEN | score | result expected: {line}");
            assert_eq!(
                fields[0].split(' ').count(),
                6,
                "complete FEN expected: {line}"
            );
            let score: i32 = fields[1]
                .parse()
                .unwrap_or_else(|_| panic!("score in {line}"));
            assert!(
                score.abs() < 3000,
                "mate-range scores are filtered out: {line}"
            );
            assert!(
                ["0.0", "0.5", "1.0"].contains(&fields[2]),
                "result in {line}"
            );
            lines += 1;
        }
    }
    assert!(
        lines > 20,
        "four games should give more than {lines} positions"
    );
}

#[test]
fn the_same_seed_gives_the_same_data() {
    let first = Scratch::new("seed-a");
    let second = Scratch::new("seed-b");
    assert!(datagen(first.path(), &["--games", "4"]).status.success());
    assert!(datagen(second.path(), &["--games", "4"]).status.success());
    let names = chunk_names(first.path());
    assert_eq!(names, chunk_names(second.path()));
    assert!(!names.is_empty());
    for name in names {
        assert_eq!(
            fs::read(first.path().join(&name)).unwrap(),
            fs::read(second.path().join(&name)).unwrap(),
            "{name} differs between runs"
        );
    }
}

#[test]
fn a_restart_skips_finished_chunks_and_only_plays_the_missing_ones() {
    let scratch = Scratch::new("resume");
    assert!(datagen(scratch.path(), &["--games", "2"]).status.success());
    let finished = scratch.path().join("chunk-000000.txt");
    let before = fs::read(&finished).unwrap();

    // A half-written chunk from an interrupted run must not count as finished.
    fs::write(scratch.path().join("chunk-000001.txt.tmp"), "garbage").unwrap();

    let output = datagen(scratch.path(), &["--games", "6"]);
    assert!(output.status.success(), "{output:?}");
    let stdout = String::from_utf8_lossy(&output.stdout);
    assert!(stdout.contains("1 chunks already finished"), "{stdout}");

    assert_eq!(
        fs::read(&finished).unwrap(),
        before,
        "finished chunk was rewritten"
    );
    assert_eq!(
        chunk_names(scratch.path()),
        ["chunk-000000.txt", "chunk-000001.txt", "chunk-000002.txt"]
    );
    assert!(!scratch.path().join("chunk-000001.txt.tmp").exists());
}

#[test]
fn an_unreadable_network_is_an_error_not_a_silent_fallback() {
    let scratch = Scratch::new("badnet");
    let output = datagen(
        scratch.path(),
        &["--games", "2", "--net", "does-not-exist.nnue"],
    );
    assert!(!output.status.success());
    assert!(chunk_names(scratch.path()).is_empty());
}
