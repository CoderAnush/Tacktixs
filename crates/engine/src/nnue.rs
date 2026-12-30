//! NNUE evaluation: (768 -> HIDDEN) x 2 -> 1 with quantised integer inference
//! and incremental accumulator updates.
//!
//! Architecture: one 768-input accumulator per side, a SCReLU or CReLU activation, the side to
//! move's accumulator first, then one output neuron chosen from several "output buckets" by
//! how many pieces are on the board. This is the layout `bullet` trains and saves (see
//! `tools/trainer`), so its quantised weights load without any transformation.
//!
//! Features: 768 = 2 colours x 6 piece types x 64 squares, from each side's own point of view.
//! Feature index = (colour * 6 + piece_type) * 64 + square, where colour is 0 for the
//! perspective's own pieces and 1 for the opponent's, and the board is flipped for Black.
//!
//! Quantisation (QA = 255, QB = 64, eval scale 400):
//! - Feature weights and biases: i16, scaled by QA
//! - Output weights: i16, scaled by QB
//! - Output biases: i16, scaled by QA * QB
//! - Accumulators: i16, updated incrementally
//! - SCReLU activation: clamp to [0, QA], then square; CReLU: clamp only
//! - Output bucket: (pieces on the board - 2) / ceil(32 / buckets), as in bullet's
//!   `MaterialCount`
//!
//! File: a 24-byte header (`TACK`, version, input size, hidden size, output buckets,
//! activation: 0 = CReLU, 1 = SCReLU; little-endian u32s), then feature weights
//! (feature-major, `HIDDEN` values per feature), feature biases, output weights (bucket-major,
//! `2 * HIDDEN` per bucket, side to move first), one output bias per bucket. No padding.

use crate::position::Position;
use crate::types::{Color, Move, PieceKind, Square, squares};
use std::fs;
use std::path::Path;

const QA: i32 = 255;
const QB: i32 = 64;
/// Maps the network output to centipawns.
const SCALE: i64 = 400;
/// Evaluations are clamped to this many centipawns, far below the mate scores (30000 minus
/// the distance to mate) that search reserves, so a wild network can never look like a mate.
const MAX_EVAL: i32 = 20_000;

/// Network file magic bytes.
const MAGIC: [u8; 4] = *b"TACK";
const FORMAT_VERSION: u32 = 3;
const HEADER_BYTES: usize = 24;

/// Most output buckets a file may declare.
const MAX_OUTPUT_BUCKETS: usize = 64;

/// How the hidden layer is squashed before the output layer.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Activation {
    CReLU,
    SCReLU,
}

/// Maximum hidden layer size we support.
const MAX_HIDDEN: usize = 512;

const INPUT_SIZE: usize = 768;

/// Largest output-layer weight magnitude accepted. bullet clips them to 127 during training.
const MAX_OUTPUT_WEIGHT: i32 = 128;

/// Feature index for a piece on a square, from a given perspective.
pub fn feature_index(
    perspective: Color,
    piece_color: Color,
    piece_kind: PieceKind,
    sq: Square,
) -> usize {
    let rel_color = if piece_color == perspective { 0 } else { 1 };
    let sq_idx = match perspective {
        Color::White => sq.index(),
        Color::Black => sq.index() ^ 56,
    };
    (rel_color * 6 + piece_kind as usize) * 64 + sq_idx
}

/// Every piece on the board, as the input to a full accumulator refresh.
pub fn collect_pieces(position: &Position) -> Vec<(Color, PieceKind, Square)> {
    const KINDS: [PieceKind; 6] = [
        PieceKind::Pawn,
        PieceKind::Knight,
        PieceKind::Bishop,
        PieceKind::Rook,
        PieceKind::Queen,
        PieceKind::King,
    ];
    let mut out = Vec::with_capacity(32);
    for color in [Color::White, Color::Black] {
        for kind in KINDS {
            for sq in squares(position.pieces(color, kind)) {
                out.push((color, kind, sq));
            }
        }
    }
    out
}

/// A loaded NNUE network with quantised weights.
pub struct Network {
    hidden_size: usize,
    feature_weights: Vec<i16>, // [hidden_size][INPUT_SIZE], row-major
    feature_biases: Vec<i16>,  // [hidden_size]
    output_weights: Vec<i16>,  // [output_buckets][hidden_size * 2] (us concat them)
    output_biases: Vec<i32>,   // [output_buckets]
    output_buckets: usize,
    activation: Activation,
}

impl Network {
    /// Load a network from a file. Returns an error message on failure.
    pub fn load(path: &Path) -> Result<Network, String> {
        let data = fs::read(path).map_err(|e| format!("cannot read {}: {e}", path.display()))?;
        Self::from_bytes(&data)
    }

    /// Parse a network from raw bytes.
    pub fn from_bytes(data: &[u8]) -> Result<Network, String> {
        if data.len() < HEADER_BYTES {
            return Err("file too short for header".into());
        }
        if data[0..4] != MAGIC {
            return Err(format!(
                "bad magic: expected {:?}, got {:?}",
                MAGIC,
                &data[0..4]
            ));
        }
        let version = u32::from_le_bytes(data[4..8].try_into().unwrap());
        if version != FORMAT_VERSION {
            return Err(format!(
                "unsupported version {version}, expected {FORMAT_VERSION}"
            ));
        }
        let input_size = u32::from_le_bytes(data[8..12].try_into().unwrap()) as usize;
        let hidden_size = u32::from_le_bytes(data[12..16].try_into().unwrap()) as usize;
        let output_buckets = u32::from_le_bytes(data[16..20].try_into().unwrap()) as usize;
        let activation = match u32::from_le_bytes(data[20..24].try_into().unwrap()) {
            0 => Activation::CReLU,
            1 => Activation::SCReLU,
            other => {
                return Err(format!(
                    "unknown activation {other} (0 = CReLU, 1 = SCReLU)"
                ));
            }
        };

        if input_size != INPUT_SIZE {
            return Err(format!("input size {input_size} != {INPUT_SIZE}"));
        }
        if hidden_size == 0 || hidden_size > MAX_HIDDEN {
            return Err(format!(
                "hidden size {hidden_size} out of range 1..{MAX_HIDDEN}"
            ));
        }

        if output_buckets == 0 || output_buckets > MAX_OUTPUT_BUCKETS {
            return Err(format!(
                "output buckets {output_buckets} out of range 1..{MAX_OUTPUT_BUCKETS}"
            ));
        }

        let fw_count = hidden_size * INPUT_SIZE;
        let fb_count = hidden_size;
        let ow_count = hidden_size * 2 * output_buckets;

        let expected_bytes = HEADER_BYTES
            + fw_count * 2  // feature weights (i16)
            + fb_count * 2  // feature biases (i16)
            + ow_count * 2  // output weights (i16)
            + output_buckets * 2; // output biases (i16)

        if data.len() != expected_bytes {
            return Err(format!(
                "file is {} bytes, expected exactly {expected_bytes} for hidden size {hidden_size}",
                data.len()
            ));
        }

        let mut offset = HEADER_BYTES;

        let feature_weights = read_i16_vec(&data[offset..], fw_count);
        offset += fw_count * 2;

        let feature_biases = read_i16_vec(&data[offset..], fb_count);
        offset += fb_count * 2;

        let output_weights = read_i16_vec(&data[offset..], ow_count);
        offset += ow_count * 2;

        let output_biases: Vec<i32> = read_i16_vec(&data[offset..], output_buckets)
            .into_iter()
            .map(i32::from)
            .collect();

        if let Some(w) = output_weights
            .iter()
            .find(|w| i32::from(**w).abs() > MAX_OUTPUT_WEIGHT)
        {
            return Err(format!(
                "output weights too large: {w} exceeds +-{MAX_OUTPUT_WEIGHT}"
            ));
        }

        // The inference loop sums squared activations (at most QA^2) times a bucket's weights
        // in i32; this bound makes that overflow-free for any input.
        for bucket in output_weights.chunks(hidden_size * 2) {
            let weight_mass: i64 = bucket.iter().map(|&w| i64::from(w).abs()).sum();
            if weight_mass * i64::from(QA * QA) > i64::from(i32::MAX) {
                return Err(format!(
                    "output weights too large: absolute sum {weight_mass} in one bucket, limit {}",
                    i64::from(i32::MAX) / i64::from(QA * QA)
                ));
            }
        }

        Ok(Network {
            hidden_size,
            feature_weights,
            feature_biases,
            output_weights,
            output_biases,
            output_buckets,
            activation,
        })
    }

    pub fn hidden_size(&self) -> usize {
        self.hidden_size
    }

    /// Which output bucket scores a board with `piece_count` pieces.
    fn bucket(&self, piece_count: usize) -> usize {
        let divisor = 32usize.div_ceil(self.output_buckets);
        (piece_count.saturating_sub(2) / divisor).min(self.output_buckets - 1)
    }
}

fn read_i16_vec(data: &[u8], count: usize) -> Vec<i16> {
    let mut out = Vec::with_capacity(count);
    for i in 0..count {
        let lo = data[i * 2] as u16;
        let hi = data[i * 2 + 1] as u16;
        out.push((lo | hi << 8) as i16);
    }
    out
}

/// Per-perspective accumulator, one per side.
#[derive(Clone)]
pub struct Accumulator {
    values: Vec<i16>,
}

impl Accumulator {
    fn new(hidden_size: usize) -> Accumulator {
        Accumulator {
            values: vec![0; hidden_size],
        }
    }
}

/// NNUE state tracked alongside a Position.
#[derive(Clone)]
pub struct NnueState {
    pub accumulators: [Accumulator; 2], // [White, Black]
    hidden_size: usize,
    /// Pieces on the board, which picks the output bucket.
    piece_count: usize,
}

impl NnueState {
    pub fn new(hidden_size: usize) -> NnueState {
        NnueState {
            accumulators: [Accumulator::new(hidden_size), Accumulator::new(hidden_size)],
            hidden_size,
            piece_count: 0,
        }
    }

    /// Reset both accumulators to biases and add all pieces.
    pub fn refresh(&mut self, net: &Network, pieces: &[(Color, PieceKind, Square)]) {
        let hs = self.hidden_size;
        self.piece_count = pieces.len();

        for (side, acc) in self.accumulators.iter_mut().enumerate() {
            let perspective = if side == 0 {
                Color::White
            } else {
                Color::Black
            };
            acc.values[..hs].copy_from_slice(&net.feature_biases[..hs]);

            for &(pc, pk, sq) in pieces {
                let fi = feature_index(perspective, pc, pk, sq);
                let base = fi * hs;
                for j in 0..hs {
                    acc.values[j] += net.feature_weights[base + j];
                }
            }
        }
    }

    /// Incrementally add a feature (piece placed on a square).
    pub fn add_feature(
        &mut self,
        net: &Network,
        piece_color: Color,
        piece_kind: PieceKind,
        sq: Square,
    ) {
        let hs = self.hidden_size;
        for (side, acc) in self.accumulators.iter_mut().enumerate() {
            let perspective = if side == 0 {
                Color::White
            } else {
                Color::Black
            };
            let fi = feature_index(perspective, piece_color, piece_kind, sq);
            let base = fi * hs;
            for j in 0..hs {
                acc.values[j] += net.feature_weights[base + j];
            }
        }
    }

    /// Incrementally remove a feature (piece removed from a square).
    pub fn remove_feature(
        &mut self,
        net: &Network,
        piece_color: Color,
        piece_kind: PieceKind,
        sq: Square,
    ) {
        let hs = self.hidden_size;
        for (side, acc) in self.accumulators.iter_mut().enumerate() {
            let perspective = if side == 0 {
                Color::White
            } else {
                Color::Black
            };
            let fi = feature_index(perspective, piece_color, piece_kind, sq);
            let base = fi * hs;
            for j in 0..hs {
                acc.values[j] -= net.feature_weights[base + j];
            }
        }
    }

    /// Update the accumulators for `m`, which is about to be made on `before`.
    pub fn apply_move(&mut self, net: &Network, before: &Position, m: Move) {
        let (from, to) = (m.from(), m.to());
        let Some(piece) = before.piece_on(from) else {
            return;
        };
        self.remove_feature(net, piece.color, piece.kind, from);

        let captured_at = if piece.kind == PieceKind::Pawn
            && before.piece_on(to).is_none()
            && before.en_passant() == Some(to)
        {
            Square::new(to.file(), from.rank())
        } else {
            to
        };
        if let Some(victim) = before.piece_on(captured_at) {
            self.remove_feature(net, victim.color, victim.kind, captured_at);
            self.piece_count -= 1;
        }

        let arriving = m.promotion().unwrap_or(piece.kind);
        self.add_feature(net, piece.color, arriving, to);

        if piece.kind == PieceKind::King && from.file().abs_diff(to.file()) == 2 {
            let (rook_from, rook_to) = if to.file() > from.file() {
                (Square::new(7, from.rank()), Square::new(5, from.rank()))
            } else {
                (Square::new(0, from.rank()), Square::new(3, from.rank()))
            };
            self.remove_feature(net, piece.color, PieceKind::Rook, rook_from);
            self.add_feature(net, piece.color, PieceKind::Rook, rook_to);
        }
    }

    /// Evaluate the current accumulator state.  Returns centipawns, side-to-move relative.
    pub fn evaluate(&self, net: &Network, side_to_move: Color) -> i32 {
        let hs = self.hidden_size;
        let (us_idx, them_idx) = match side_to_move {
            Color::White => (0usize, 1usize),
            Color::Black => (1usize, 0usize),
        };

        let us = &self.accumulators[us_idx];
        let them = &self.accumulators[them_idx];

        let bucket = net.bucket(self.piece_count);
        let weights = &net.output_weights[bucket * 2 * hs..(bucket + 1) * 2 * hs];
        let (us_weights, them_weights) = weights.split_at(hs);

        // 32-bit is enough: `Network::from_bytes` rejects output weights whose absolute sum
        // times QA^2 could pass `i32::MAX`, so no partial sum can overflow. Keeping the inner
        // loops in i32 lets the compiler vectorise them.
        let sum = layer_sum(net.activation, &us.values[..hs], us_weights)
            + layer_sum(net.activation, &them.values[..hs], them_weights);

        let mut sum = i64::from(sum);
        if net.activation == Activation::SCReLU {
            // QA^2 * QB down to QA * QB.
            sum /= i64::from(QA);
        }
        sum += i64::from(net.output_biases[bucket]);
        let centipawns = sum * SCALE / i64::from(QA * QB);
        centipawns.clamp(-i64::from(MAX_EVAL), i64::from(MAX_EVAL)) as i32
    }
}

/// Sum of one side's activated hidden units times their output weights.
#[inline(always)]
fn layer_sum(activation: Activation, values: &[i16], weights: &[i16]) -> i32 {
    let pairs = values.iter().zip(weights);
    match activation {
        Activation::SCReLU => pairs.map(|(&v, &w)| screlu_term(v, w)).sum(),
        Activation::CReLU => pairs
            .map(|(&v, &w)| i32::from(v.clamp(0, QA as i16)) * i32::from(w))
            .sum(),
    }
}
/// One output-layer term: the clamped activation squared, times the weight.
///
/// `clamped * weight` fits an i16 because the loader limits weights to `MAX_OUTPUT_WEIGHT`
/// (255 * 128 = 32640), and a 16-bit multiply followed by a widening multiply is the shape
/// that compiles to `pmullw` + `pmaddwd` on baseline x86-64 (SSE2 has no 32-bit lane multiply).
#[inline(always)]
fn screlu_term(value: i16, weight: i16) -> i32 {
    let clamped = value.clamp(0, QA as i16);
    i32::from(clamped.wrapping_mul(weight)) * i32::from(clamped)
}

/// Floating-point reference inference for verification.
#[cfg(test)]
pub fn evaluate_float(
    net: &Network,
    pieces: &[(Color, PieceKind, Square)],
    side_to_move: Color,
) -> f64 {
    let hs = net.hidden_size;

    // Dequantise weights
    let mut white_acc = vec![0.0f64; hs];
    let mut black_acc = vec![0.0f64; hs];

    for j in 0..hs {
        white_acc[j] = net.feature_biases[j] as f64 / QA as f64;
        black_acc[j] = net.feature_biases[j] as f64 / QA as f64;
    }

    for &(pc, pk, sq) in pieces {
        let wi = feature_index(Color::White, pc, pk, sq);
        let bi = feature_index(Color::Black, pc, pk, sq);
        for j in 0..hs {
            white_acc[j] += net.feature_weights[wi * hs + j] as f64 / QA as f64;
            black_acc[j] += net.feature_weights[bi * hs + j] as f64 / QA as f64;
        }
    }

    let (us_acc, them_acc) = match side_to_move {
        Color::White => (&white_acc, &black_acc),
        Color::Black => (&black_acc, &white_acc),
    };

    let mut sum = 0.0f64;
    for j in 0..hs {
        let clamped = us_acc[j].clamp(0.0, 1.0);
        sum += clamped * clamped * (net.output_weights[j] as f64 / QB as f64);
    }
    for j in 0..hs {
        let clamped = them_acc[j].clamp(0.0, 1.0);
        sum += clamped * clamped * (net.output_weights[hs + j] as f64 / QB as f64);
    }
    sum += net.output_biases[0] as f64 / (QA * QB) as f64;

    // Convert to centipawns (the float model works in score units, multiply by 400)
    sum * SCALE as f64
}

/// Create a small test network with deterministic weights for unit testing.
#[cfg(test)]
pub fn make_test_network(hidden_size: usize) -> Vec<u8> {
    let mut data = Vec::new();
    data.extend_from_slice(&MAGIC);
    data.extend_from_slice(&FORMAT_VERSION.to_le_bytes());
    data.extend_from_slice(&(INPUT_SIZE as u32).to_le_bytes());
    data.extend_from_slice(&(hidden_size as u32).to_le_bytes());
    data.extend_from_slice(&1u32.to_le_bytes()); // one output bucket
    data.extend_from_slice(&1u32.to_le_bytes()); // SCReLU

    // Feature weights: small deterministic values
    for i in 0..(hidden_size * INPUT_SIZE) {
        let w: i16 = ((i as i32 % 51) - 25) as i16; // range [-25, 25]
        data.extend_from_slice(&w.to_le_bytes());
    }

    // Feature biases: small values
    for i in 0..hidden_size {
        let b: i16 = (i as i16 % 10) - 5;
        data.extend_from_slice(&b.to_le_bytes());
    }

    // Output weights: small deterministic values
    for i in 0..(hidden_size * 2) {
        let w: i16 = ((i as i32 % 21) - 10) as i16;
        data.extend_from_slice(&w.to_le_bytes());
    }

    // Output bias
    let ob: i16 = 100;
    data.extend_from_slice(&ob.to_le_bytes());

    data
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_network_load_roundtrip() {
        let data = make_test_network(32);
        let net = Network::from_bytes(&data).unwrap();
        assert_eq!(net.hidden_size, 32);
        assert_eq!(net.feature_weights.len(), 32 * 768);
        assert_eq!(net.feature_biases.len(), 32);
        assert_eq!(net.output_weights.len(), 64);
    }

    #[test]
    fn test_bad_magic() {
        let mut data = make_test_network(32);
        data[0] = b'X';
        assert!(Network::from_bytes(&data).is_err());
    }

    #[test]
    fn test_feature_index_white_perspective() {
        // White pawn on e2 (square index 12)
        let idx = feature_index(
            Color::White,
            Color::White,
            PieceKind::Pawn,
            Square::new(4, 1),
        );
        assert_eq!(idx, 12); // rel_color=0, piece=Pawn(0), sq=12
    }

    #[test]
    fn test_feature_index_black_perspective_mirrors() {
        // White pawn on e2 from Black's perspective
        let idx = feature_index(
            Color::Black,
            Color::White,
            PieceKind::Pawn,
            Square::new(4, 1),
        );
        // rel_color=1 (enemy from black's view), sq = 12 ^ 56 = 52
        assert_eq!(idx, 6 * 64 + 52);
    }

    #[test]
    fn test_int_vs_float_reference() {
        let data = make_test_network(32);
        let net = Network::from_bytes(&data).unwrap();

        let pieces = vec![
            (Color::White, PieceKind::King, Square::new(4, 0)),
            (Color::Black, PieceKind::King, Square::new(4, 7)),
            (Color::White, PieceKind::Pawn, Square::new(4, 1)),
            (Color::Black, PieceKind::Pawn, Square::new(4, 6)),
            (Color::White, PieceKind::Rook, Square::new(0, 0)),
            (Color::Black, PieceKind::Queen, Square::new(3, 7)),
        ];

        let mut state = NnueState::new(32);
        state.refresh(&net, &pieces);
        let int_score = state.evaluate(&net, Color::White);
        let float_score = evaluate_float(&net, &pieces, Color::White);

        let diff = (int_score as f64 - float_score).abs();
        assert!(
            diff < 10.0,
            "int={int_score}, float={float_score:.2}, diff={diff:.2} exceeds tolerance"
        );
    }

    /// A hand-built network whose every accumulator saturates and whose output weights are at
    /// the extreme of i16, so the unclamped score would be in the millions of centipawns.
    /// 128 hidden units of weight +-128: the largest output layer the loader accepts.
    const EXTREME_HIDDEN: usize = 128;

    fn extreme_network(output_weight: i16, output_bias: i16) -> Network {
        let hidden = EXTREME_HIDDEN;
        let mut data = Vec::new();
        data.extend_from_slice(&MAGIC);
        data.extend_from_slice(&FORMAT_VERSION.to_le_bytes());
        data.extend_from_slice(&(INPUT_SIZE as u32).to_le_bytes());
        data.extend_from_slice(&(hidden as u32).to_le_bytes());
        data.extend_from_slice(&1u32.to_le_bytes()); // one output bucket
        data.extend_from_slice(&1u32.to_le_bytes()); // SCReLU
        for _ in 0..hidden * INPUT_SIZE {
            data.extend_from_slice(&255i16.to_le_bytes());
        }
        for _ in 0..hidden {
            data.extend_from_slice(&0i16.to_le_bytes());
        }
        for _ in 0..hidden * 2 {
            data.extend_from_slice(&output_weight.to_le_bytes());
        }
        data.extend_from_slice(&output_bias.to_le_bytes());
        Network::from_bytes(&data).unwrap()
    }

    #[test]
    fn evaluation_is_clamped_well_below_the_mate_scores() {
        let pieces = [
            (Color::White, PieceKind::King, Square::new(4, 0)),
            (Color::Black, PieceKind::King, Square::new(4, 7)),
        ];
        for (weight, bias, sign) in [(128, i16::MAX, 1), (-128, i16::MIN, -1)] {
            let net = extreme_network(weight, bias);
            let mut state = NnueState::new(EXTREME_HIDDEN);
            state.refresh(&net, &pieces);
            assert_eq!(state.evaluate(&net, Color::White), sign * MAX_EVAL);
        }
    }

    #[test]
    fn output_weights_that_could_overflow_the_inference_sums_are_rejected() {
        let hidden = 4usize;
        let mut data = Vec::new();
        data.extend_from_slice(&MAGIC);
        data.extend_from_slice(&FORMAT_VERSION.to_le_bytes());
        data.extend_from_slice(&(INPUT_SIZE as u32).to_le_bytes());
        data.extend_from_slice(&(hidden as u32).to_le_bytes());
        data.extend_from_slice(&1u32.to_le_bytes()); // one output bucket
        data.extend_from_slice(&1u32.to_le_bytes()); // SCReLU
        data.resize(data.len() + (hidden * INPUT_SIZE + hidden) * 2, 0);
        for _ in 0..hidden * 2 {
            data.extend_from_slice(&200i16.to_le_bytes());
        }
        data.extend_from_slice(&0i16.to_le_bytes());
        let error = Network::from_bytes(&data).err().expect("must be rejected");
        assert!(error.contains("output weights too large"), "{error}");
    }

    #[test]
    fn output_weights_whose_total_could_overflow_the_sums_are_rejected() {
        let hidden = 256usize; // 512 weights of 128 pass the per-weight limit but not the total
        let mut data = Vec::new();
        data.extend_from_slice(&MAGIC);
        data.extend_from_slice(&FORMAT_VERSION.to_le_bytes());
        data.extend_from_slice(&(INPUT_SIZE as u32).to_le_bytes());
        data.extend_from_slice(&(hidden as u32).to_le_bytes());
        data.extend_from_slice(&1u32.to_le_bytes()); // one output bucket
        data.extend_from_slice(&1u32.to_le_bytes()); // SCReLU
        data.resize(data.len() + (hidden * INPUT_SIZE + hidden) * 2, 0);
        for _ in 0..hidden * 2 {
            data.extend_from_slice(&128i16.to_le_bytes());
        }
        data.extend_from_slice(&0i16.to_le_bytes());
        let error = Network::from_bytes(&data).err().expect("must be rejected");
        assert!(error.contains("output weights too large"), "{error}");
    }

    #[test]
    fn test_incremental_matches_refresh() {
        let data = make_test_network(32);
        let net = Network::from_bytes(&data).unwrap();

        let initial_pieces = vec![
            (Color::White, PieceKind::King, Square::new(4, 0)),
            (Color::Black, PieceKind::King, Square::new(4, 7)),
            (Color::White, PieceKind::Pawn, Square::new(4, 1)),
        ];

        // Full refresh
        let mut state_refresh = NnueState::new(32);
        let all_pieces = vec![
            (Color::White, PieceKind::King, Square::new(4, 0)),
            (Color::Black, PieceKind::King, Square::new(4, 7)),
            (Color::White, PieceKind::Pawn, Square::new(4, 3)), // pawn moved to e4
        ];
        state_refresh.refresh(&net, &all_pieces);

        // Incremental: start from initial, remove pawn e2, add pawn e4
        let mut state_inc = NnueState::new(32);
        state_inc.refresh(&net, &initial_pieces);
        state_inc.remove_feature(&net, Color::White, PieceKind::Pawn, Square::new(4, 1));
        state_inc.add_feature(&net, Color::White, PieceKind::Pawn, Square::new(4, 3));

        let score_refresh = state_refresh.evaluate(&net, Color::White);
        let score_inc = state_inc.evaluate(&net, Color::White);

        assert_eq!(
            score_refresh, score_inc,
            "incremental must match full refresh"
        );
    }

    #[test]
    fn apply_move_matches_refresh_over_two_plies() {
        use crate::movegen::legal_moves;
        crate::magic::init();
        let net = Network::from_bytes(&make_test_network(16)).unwrap();
        // Covers castling, en passant, promotion and plain captures.
        let fens = [
            "r3k2r/p1ppqpb1/bn2pnp1/3PN3/1p2P3/2N2Q1p/PPPBBPPP/R3K2R w KQkq - 0 1",
            "rnbqkbnr/ppp1p1pp/8/3pPp2/8/8/PPPP1PPP/RNBQKBNR w KQkq f6 0 3",
            "r3k2r/Pppp1ppp/1b3nbN/nP6/BBP1P3/q4N2/Pp1P2PP/R2Q1RK1 w kq - 0 1",
        ];
        for fen in fens {
            let mut pos: Position = fen.parse().unwrap();
            let mut base = NnueState::new(16);
            base.refresh(&net, &collect_pieces(&pos));
            for &m in legal_moves(&pos).iter() {
                let mut inc = base.clone();
                inc.apply_move(&net, &pos, m);
                let undo = pos.make(m);
                let mut full = NnueState::new(16);
                full.refresh(&net, &collect_pieces(&pos));
                assert_eq!(inc.piece_count, full.piece_count, "{fen} after {m}");
                for side in [Color::White, Color::Black] {
                    assert_eq!(
                        inc.evaluate(&net, side),
                        full.evaluate(&net, side),
                        "{fen} after {m}"
                    );
                }
                pos.unmake(m, undo);
            }
        }
    }
}
