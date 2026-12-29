//! Transposition table: a hash table storing search results keyed by Zobrist hash.

use crate::types::Move;

/// The type of bound stored in a TT entry.
#[derive(Clone, Copy, PartialEq, Eq, Debug)]
#[repr(u8)]
pub enum Bound {
    /// The score is exact (a PV node).
    Exact = 0,
    /// The score is a lower bound (a cut node, beta cutoff).
    Lower = 1,
    /// The score is an upper bound (an all node, failed low).
    Upper = 2,
}

/// A transposition table entry. Packed to 16 bytes for cache efficiency.
#[derive(Clone, Copy)]
#[repr(C)]
pub struct TtEntry {
    /// Upper 32 bits of the Zobrist key (the lower bits are the index).
    pub key32: u32,
    /// Best or refutation move found.
    pub best_move: Move,
    /// Search score.
    pub score: i16,
    /// Depth searched.
    pub depth: i8,
    /// Bound type.
    pub bound: Bound,
    /// Generation counter for replacement.
    pub generation: u8,
    _pad: [u8; 3],
}

const _: () = assert!(std::mem::size_of::<TtEntry>() == 16);

impl TtEntry {
    const EMPTY: TtEntry = TtEntry {
        key32: 0,
        best_move: Move::new(
            crate::types::Square::new(0, 0),
            crate::types::Square::new(0, 0),
        ),
        score: 0,
        depth: -1,
        bound: Bound::Exact,
        generation: 0,
        _pad: [0; 3],
    };
}

/// The transposition table.
pub struct TranspositionTable {
    entries: Vec<TtEntry>,
    generation: u8,
}

impl TranspositionTable {
    /// Create a new TT with the given size in megabytes.
    pub fn new(size_mb: usize) -> TranspositionTable {
        let entry_size = std::mem::size_of::<TtEntry>();
        let count = (size_mb * 1024 * 1024) / entry_size;
        let count = count.max(1);
        TranspositionTable {
            entries: vec![TtEntry::EMPTY; count],
            generation: 0,
        }
    }

    /// Resize the table to the given size in megabytes.
    pub fn resize(&mut self, size_mb: usize) {
        let entry_size = std::mem::size_of::<TtEntry>();
        let count = (size_mb * 1024 * 1024) / entry_size;
        let count = count.max(1);
        self.entries = vec![TtEntry::EMPTY; count];
        self.generation = 0;
    }

    /// Clear the table.
    pub fn clear(&mut self) {
        self.entries.fill(TtEntry::EMPTY);
        self.generation = 0;
    }

    /// Increment the generation counter (call at the start of each new search).
    pub fn new_search(&mut self) {
        self.generation = self.generation.wrapping_add(1);
    }

    fn index(&self, hash: u64) -> usize {
        // Use the lower bits as the index.
        (hash as usize) % self.entries.len()
    }

    /// Probe the table for a position with the given hash.
    pub fn probe(&self, hash: u64) -> Option<&TtEntry> {
        let idx = self.index(hash);
        let entry = &self.entries[idx];
        let key32 = (hash >> 32) as u32;
        if entry.key32 == key32 && entry.depth >= 0 {
            Some(entry)
        } else {
            None
        }
    }

    /// Store a result in the table.
    pub fn store(&mut self, hash: u64, best_move: Move, score: i32, depth: i32, bound: Bound) {
        let idx = self.index(hash);
        let key32 = (hash >> 32) as u32;
        let entry = &mut self.entries[idx];

        // Replace if: empty, same position, deeper search, or old generation.
        let dominated = entry.depth < 0
            || entry.key32 == key32
            || depth as i8 >= entry.depth
            || entry.generation != self.generation;

        if dominated {
            entry.key32 = key32;
            entry.best_move = best_move;
            entry.score = score.clamp(-32000, 32000) as i16;
            entry.depth = depth.clamp(-1, 127) as i8;
            entry.bound = bound;
            entry.generation = self.generation;
        }
    }
}
