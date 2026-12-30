"""Wrap a bullet `quantised.bin` in the Tacktixs network header.

bullet saves the weights in the order the trainer declares them (l0w, l0b, l1w, l1b), padded
to a multiple of 64 bytes (with the text "bullet" repeated). The engine (`crates/engine/src/nnue.rs`)
wants the same bytes behind a 24-byte header, with no padding:

    "TACK", format version (3), input size (768), hidden size, output buckets, activation
        -- activation is 0 for CReLU, 1 for SCReLU; all little-endian u32 values
    feature weights   768 * hidden        i16, feature-major (hidden values per input)
    feature biases    hidden              i16
    output weights    buckets * 2 * hidden  i16, bucket-major, side to move first
    output biases     buckets             i16

Usage
-----
    python convert_net.py <quantised.bin> <out.nnue> [--hidden 256] [--buckets 1] [--activation screlu]

Prints the size and SHA-256 of the written file.
"""
from __future__ import annotations

import argparse
import hashlib
import struct
import sys
from pathlib import Path

MAGIC = b"TACK"
FORMAT_VERSION = 3
ACTIVATIONS = {"crelu": 0, "screlu": 1}
INPUT_SIZE = 768
ALIGNMENT = 64
# bullet pads with the text "bullet" repeated; other tools pad with zeros.
PADDING_TEXT = b"bullet"


def payload_bytes(hidden: int, buckets: int = 1) -> int:
    values = INPUT_SIZE * hidden + hidden + 2 * hidden * buckets + buckets
    return values * 2


def is_padding(extra: bytes) -> bool:
    """True for no padding at all, zero padding, or bullet's repeated-text padding."""
    repeated = (PADDING_TEXT * (len(extra) // len(PADDING_TEXT) + 1))[: len(extra)]
    return not any(extra) or extra == repeated


def convert(quantised: bytes, hidden: int, buckets: int = 1, activation: int = 1) -> bytes:
    """The engine file for a bullet checkpoint, or ValueError if it does not fit the layout."""
    need = payload_bytes(hidden, buckets)
    if len(quantised) < need:
        raise ValueError(f"{len(quantised)} bytes is too short for hidden size {hidden} ({need} needed)")
    extra = len(quantised) - need
    if extra >= ALIGNMENT or (len(quantised) % ALIGNMENT) != 0:
        raise ValueError(
            f"{len(quantised)} bytes is not hidden size {hidden}: expected {need} bytes of weights "
            f"plus under {ALIGNMENT} bytes of padding to a multiple of {ALIGNMENT}"
        )
    if not is_padding(quantised[need:]):
        raise ValueError("the bytes after the weights are not padding (zeros or repeated 'bullet')")
    header = MAGIC + struct.pack("<5I", FORMAT_VERSION, INPUT_SIZE, hidden, buckets, activation)
    return header + quantised[:need]


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("quantised", type=Path)
    ap.add_argument("out", type=Path)
    ap.add_argument("--hidden", type=int, default=256)
    ap.add_argument("--buckets", type=int, default=1, help="output buckets")
    ap.add_argument("--activation", choices=ACTIVATIONS, default="screlu")
    args = ap.parse_args()
    try:
        data = convert(args.quantised.read_bytes(), args.hidden, args.buckets,
                       ACTIVATIONS[args.activation])
    except ValueError as error:
        sys.exit(f"error: {error}")
    args.out.write_bytes(data)
    print(f"{args.out}  {len(data)} bytes  sha256 {hashlib.sha256(data).hexdigest()}")


if __name__ == "__main__":
    main()
