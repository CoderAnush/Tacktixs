//! Transposition table: a hash table storing search results keyed by Zobrist hash.
//!
//! The table is shared by every search thread. Each entry is two relaxed atomics: the packed
//! data, and the hash XORed with that data. A reader that sees the halves of two different
//! writes fails the key check and treats the slot as empty, so no lock is needed.

use crate::types::Move;
use std::sync::atomic::{AtomicU8, AtomicU64, Ordering};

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

/// What a probe returns: a copy of the stored result.
#[derive(Clone, Copy)]
pub struct TtEntry {
    /// Best or refutation move found.
    pub best_move: Move,
    /// Search score.
    pub score: i16,
    /// Depth searched.
    pub depth: i8,
    /// Bound type.
    pub bound: Bound,
    /// Generation of the search that stored it.
    pub generation: u8,
}

impl TtEntry {
    fn pack(self) -> u64 {
        u64::from(self.best_move.bits())
            | u64::from(self.score as u16) << 16
            | u64::from(self.depth as u8) << 32
            | (self.bound as u64) << 40
            | u64::from(self.generation) << 48
    }

    fn unpack(data: u64) -> TtEntry {
        TtEntry {
            best_move: Move::from_bits(data as u16),
            score: (data >> 16) as u16 as i16,
            depth: (data >> 32) as u8 as i8,
            bound: match (data >> 40) as u8 {
                0 => Bound::Exact,
                1 => Bound::Lower,
                _ => Bound::Upper,
            },
            generation: (data >> 48) as u8,
        }
    }
}

/// Data of a slot that holds nothing: depth -1 marks it empty.
const EMPTY_DATA: u64 = 0xFF << 32;

struct Slot {
    key_xor_data: AtomicU64,
    data: AtomicU64,
}

impl Slot {
    fn empty() -> Slot {
        Slot {
            key_xor_data: AtomicU64::new(0),
            data: AtomicU64::new(EMPTY_DATA),
        }
    }

    fn load(&self, hash: u64) -> Option<TtEntry> {
        let data = self.data.load(Ordering::Relaxed);
        let key = self.key_xor_data.load(Ordering::Relaxed);
        (key ^ data == hash).then(|| TtEntry::unpack(data))
    }
}

/// The transposition table.
pub struct TranspositionTable {
    slots: Vec<Slot>,
    generation: AtomicU8,
}

fn slot_count(size_mb: usize) -> usize {
    ((size_mb * 1024 * 1024) / std::mem::size_of::<Slot>()).max(1)
}

fn empty_slots(count: usize) -> Vec<Slot> {
    (0..count).map(|_| Slot::empty()).collect()
}

impl TranspositionTable {
    /// Create a new TT with the given size in megabytes.
    pub fn new(size_mb: usize) -> TranspositionTable {
        TranspositionTable {
            slots: empty_slots(slot_count(size_mb)),
            generation: AtomicU8::new(0),
        }
    }

    /// Resize the table to the given size in megabytes.
    pub fn resize(&mut self, size_mb: usize) {
        self.slots = empty_slots(slot_count(size_mb));
        self.generation.store(0, Ordering::Relaxed);
    }

    /// Clear the table.
    pub fn clear(&mut self) {
        for slot in &self.slots {
            slot.key_xor_data.store(0, Ordering::Relaxed);
            slot.data.store(EMPTY_DATA, Ordering::Relaxed);
        }
        self.generation.store(0, Ordering::Relaxed);
    }

    /// Increment the generation counter (call at the start of each new search).
    pub fn new_search(&self) {
        self.generation.fetch_add(1, Ordering::Relaxed);
    }

    fn slot(&self, hash: u64) -> &Slot {
        &self.slots[(hash as usize) % self.slots.len()]
    }

    /// Probe the table for a position with the given hash.
    pub fn probe(&self, hash: u64) -> Option<TtEntry> {
        self.slot(hash).load(hash).filter(|entry| entry.depth >= 0)
    }

    /// Store a result in the table.
    pub fn store(&self, hash: u64, best_move: Move, score: i32, depth: i32, bound: Bound) {
        let slot = self.slot(hash);
        let generation = self.generation.load(Ordering::Relaxed);

        // Replace if: empty, same position, deeper search, or old generation.
        let old = TtEntry::unpack(slot.data.load(Ordering::Relaxed));
        let replace = old.depth < 0
            || slot.load(hash).is_some()
            || depth as i8 >= old.depth
            || old.generation != generation;

        if replace {
            let data = TtEntry {
                best_move,
                score: score.clamp(-32000, 32000) as i16,
                depth: depth.clamp(-1, 127) as i8,
                bound,
                generation,
            }
            .pack();
            slot.data.store(data, Ordering::Relaxed);
            slot.key_xor_data.store(hash ^ data, Ordering::Relaxed);
        }
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::types::Square;

    fn mv() -> Move {
        Move::new(Square::new(4, 1), Square::new(4, 3))
    }

    #[test]
    fn a_stored_result_is_found_with_every_field_intact() {
        let tt = TranspositionTable::new(1);
        tt.store(0xDEAD_BEEF_1234_5678, mv(), -321, 9, Bound::Lower);
        let entry = tt.probe(0xDEAD_BEEF_1234_5678).expect("stored entry");
        assert_eq!(entry.best_move, mv());
        assert_eq!(entry.score, -321);
        assert_eq!(entry.depth, 9);
        assert_eq!(entry.bound, Bound::Lower);
    }

    #[test]
    fn an_empty_table_and_a_different_hash_find_nothing() {
        let tt = TranspositionTable::new(1);
        assert!(tt.probe(42).is_none());
        tt.store(42, mv(), 0, 3, Bound::Exact);
        assert!(tt.probe(42 + tt.slots.len() as u64).is_none());
    }

    #[test]
    fn a_torn_entry_is_rejected_by_the_key_check() {
        let tt = TranspositionTable::new(1);
        tt.store(7, mv(), 10, 4, Bound::Exact);
        // Half of another write landing in the same slot.
        tt.slot(7).data.store(0x1234_5678, Ordering::Relaxed);
        assert!(tt.probe(7).is_none());
    }

    #[test]
    fn threads_can_store_and_probe_one_table_at_the_same_time() {
        let tt = TranspositionTable::new(1);
        std::thread::scope(|scope| {
            for t in 0..4u64 {
                let tt = &tt;
                scope.spawn(move || {
                    for i in 0..20_000u64 {
                        let hash = (i * 4 + t).wrapping_mul(0x9E37_79B9_7F4A_7C15);
                        tt.store(hash, mv(), (i % 100) as i32, (i % 20) as i32, Bound::Exact);
                        if let Some(entry) = tt.probe(hash) {
                            assert_eq!(entry.best_move, mv());
                            assert_eq!(entry.bound, Bound::Exact);
                        }
                    }
                });
            }
        });
    }
}
