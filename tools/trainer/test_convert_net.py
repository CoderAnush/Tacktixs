"""Tests for convert_net.py. Run:  python test_convert_net.py"""
from __future__ import annotations

import struct
import unittest

import convert_net as net

HIDDEN = 8


def checkpoint(hidden: int = HIDDEN, pad: bool = True, buckets: int = 1) -> bytes:
    n = net.payload_bytes(hidden, buckets) // 2
    data = b"".join(struct.pack("<h", (i * 7) % 200 - 100) for i in range(n))
    if pad:
        data += bytes(-len(data) % net.ALIGNMENT)
    return data


class ConvertTests(unittest.TestCase):
    def test_output_is_a_header_followed_by_the_weights_without_padding(self) -> None:
        source = checkpoint()
        out = net.convert(source, HIDDEN)
        self.assertEqual(out[:4], b"TACK")
        self.assertEqual(struct.unpack("<5I", out[4:24]), (3, 768, HIDDEN, 1, 1))
        self.assertEqual(len(out), 24 + net.payload_bytes(HIDDEN))
        self.assertEqual(out[24:], source[: net.payload_bytes(HIDDEN)])

    def test_output_buckets_and_the_activation_go_into_the_header(self) -> None:
        source = checkpoint(buckets=8)
        out = net.convert(source, HIDDEN, buckets=8, activation=0)
        self.assertEqual(struct.unpack("<5I", out[4:24]), (3, 768, HIDDEN, 8, 0))
        # 768*h + h + 8 * (2h) + 8 values
        self.assertEqual(len(out), 24 + 2 * (768 * HIDDEN + HIDDEN + 16 * HIDDEN + 8))
        self.assertEqual(out[24:], source[: net.payload_bytes(HIDDEN, 8)])

    def test_a_checkpoint_with_the_wrong_bucket_count_is_rejected(self) -> None:
        with self.assertRaises(ValueError):
            net.convert(checkpoint(buckets=8), HIDDEN, buckets=1)

    def test_an_unpadded_file_that_is_already_aligned_is_accepted(self) -> None:
        # hidden 64: the weight payload is a multiple of 64 bytes only when no padding is needed
        hidden = 64
        self.assertEqual(net.payload_bytes(hidden) % net.ALIGNMENT, 2)  # one i16 bias spills over
        self.assertEqual(len(net.convert(checkpoint(hidden), hidden)), 24 + net.payload_bytes(hidden))

    def test_a_file_that_is_too_short_is_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "too short"):
            net.convert(checkpoint()[:-70], HIDDEN)

    def test_the_wrong_hidden_size_is_rejected_instead_of_silently_truncating(self) -> None:
        with self.assertRaisesRegex(ValueError, "not hidden size"):
            net.convert(checkpoint(16), HIDDEN)

    def test_bullets_own_padding_text_is_accepted(self) -> None:
        source = checkpoint(pad=False)
        extra = -len(source) % net.ALIGNMENT
        padded = source + (b"bullet" * 11)[:extra]
        self.assertGreater(extra, 0)
        self.assertEqual(net.convert(padded, HIDDEN)[24:], source)

    def test_other_bytes_after_the_weights_are_rejected(self) -> None:
        source = bytearray(checkpoint())
        source[-1] = 1
        with self.assertRaisesRegex(ValueError, "not padding"):
            net.convert(bytes(source), HIDDEN)


if __name__ == "__main__":
    unittest.main()
