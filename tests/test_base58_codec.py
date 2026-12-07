"""Focused tests for Base58 Encode / Decode (``base58-codec``).

The sweep proves the tool *runs*. These cases pin what makes it correct, and
each one is a way Base58 is commonly got wrong:

* **leading zero bytes survive.** The obvious implementation — bytes to one
  integer, print its digits — loses them, because ``b"\\x00\\x00hello"`` and
  ``b"hello"`` are the same number. Base58 keeps them as leading ``1``s, so a
  key or a hash round-trips instead of coming back two bytes short;
* **the output is standard Base58**, not merely self-consistent: the documented
  Bitcoin vectors encode to the documented strings, which a round-trip alone
  would never catch;
* **the look-alike characters are refused by name.** ``0``, ``O``, ``I`` and
  ``l`` are the four Base58 leaves out precisely because they are confused with
  ``o``, ``0``, ``1`` and ``1``; decoding one must say which character and
  where, never silently skip it;
* **the alphabet must match, and cannot be guessed.** Bitcoin and Flickr share
  all 58 characters and only move their values, so the same string is valid in
  both and decodes to different bytes — the tool says so rather than pretending
  to detect it;
* **whitespace is dropped, nothing else is** — a wrapped Base58 string is fine,
  a stray character is an error;
* **the size guard fires** before a 32 KiB paste turns into a two-second
  conversion, and it names the tool to use instead.
"""

from __future__ import annotations

import random
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from core import registry  # noqa: E402
from core.runner import execute  # noqa: E402
from core.tool import ToolError  # noqa: E402
from tools.encoding import _B58_ALPHABETS, _B58_LIMIT, _b58_decode, _b58_encode  # noqa: E402

BITCOIN = _B58_ALPHABETS["Bitcoin"]
FLICKR = _B58_ALPHABETS["Flickr"]


def run(text: str, action: str = "Encode", alphabet: str = "Bitcoin", save: str = ""):
    """Returns (ok, console text, error) for one tool run."""
    tool = registry.get("base58-codec")
    result = execute(tool, {"text": text, "action": action,
                            "alphabet": alphabet, "output": save})
    return result.ok, result.text, result.error


class StandardVectors(unittest.TestCase):
    """Pins that this is Base58, not merely an invertible encoding of it."""

    def test_the_documented_bitcoin_vectors(self):
        # The vectors published with the Bitcoin alphabet.
        self.assertEqual(_b58_encode(b"Hello World!"), "2NEpo7TZRRrLZSi2U")
        self.assertEqual(_b58_encode(b"hello world"), "StV1DL6CwTryKyV")

    def test_a_single_zero_byte_is_a_single_one(self):
        self.assertEqual(_b58_encode(b"\x00"), "1")
        self.assertEqual(_b58_encode(b"\x00\x00\x00\x01"), "1112")

    def test_empty_is_empty(self):
        self.assertEqual(_b58_encode(b""), "")
        self.assertEqual(_b58_decode(""), b"")


class LeadingZeros(unittest.TestCase):
    """The bug the obvious implementation has."""

    def test_zero_bytes_are_not_lost(self):
        self.assertEqual(_b58_encode(b"\x00\x00hello"),
                         "11" + _b58_encode(b"hello"))

    def test_the_naive_answer_would_be_identical(self):
        # int.from_bytes() throws the zeros away, so a naive encoder returns the
        # same string for both and the round-trip comes back two bytes short.
        self.assertNotEqual(_b58_encode(b"\x00\x00hello"), _b58_encode(b"hello"))
        self.assertEqual(int.from_bytes(b"\x00\x00hello", "big"),
                         int.from_bytes(b"hello", "big"))

    def test_round_trip_keeps_every_zero(self):
        for raw in (b"\x00", b"\x00\x00", b"\x00\x00\x00\x00\x01",
                    bytes(32), b"\x00" * 20 + b"tail"):
            self.assertEqual(_b58_decode(_b58_encode(raw)), raw, raw)

    def test_a_key_of_all_zeros_is_all_ones(self):
        self.assertEqual(_b58_encode(bytes(32)), "1" * 32)
        self.assertEqual(_b58_decode("1" * 32), bytes(32))


class RoundTrip(unittest.TestCase):
    def test_random_payloads_survive_both_alphabets(self):
        rng = random.Random(20261207)
        for length in (1, 2, 7, 20, 32, 33, 64):
            raw = bytes(rng.randrange(256) for _ in range(length))
            for alphabet in (BITCOIN, FLICKR):
                self.assertEqual(_b58_decode(_b58_encode(raw, alphabet), alphabet), raw)

    def test_leading_zeros_in_a_random_payload_survive(self):
        rng = random.Random(7)
        raw = b"\x00\x00" + bytes(rng.randrange(256) for _ in range(30))
        self.assertEqual(_b58_decode(_b58_encode(raw)), raw)


class Refusals(unittest.TestCase):
    def test_the_look_alike_characters_are_named(self):
        for char in "0OIl":
            with self.assertRaises(ToolError) as caught:
                _b58_decode("2NEpo7TZ" + char + "RrLZSi2U")
            message = str(caught.exception)
            self.assertIn(f"'{char}' at position 9", message)
            self.assertIn("0, O, I and l", message)

    def test_a_stray_character_is_refused_not_skipped(self):
        # The failure mode to avoid: silently dropping it and decoding the rest.
        with self.assertRaises(ToolError):
            _b58_decode("2NEpo7TZ+RRrLZSi2U")

    def test_whitespace_is_dropped(self):
        ok, text, error = run("2NEpo7TZRRrLZSi2U", action="Decode")
        self.assertTrue(ok, error)
        self.assertIn("Hello World!", text)
        ok, wrapped, error = run("2NEpo7TZ\n  RRrLZSi2U", action="Decode")
        self.assertTrue(ok, error)
        self.assertEqual(wrapped, text)

    def test_empty_input_is_refused(self):
        ok, _, error = run("   ", action="Encode")
        self.assertFalse(ok)
        self.assertIn("Type something first", error)


class Alphabets(unittest.TestCase):
    def test_the_two_alphabets_differ_in_case_not_in_characters(self):
        self.assertEqual(len(BITCOIN), 58)
        self.assertEqual(len(set(BITCOIN)), 58)
        self.assertEqual(sorted(BITCOIN), sorted(FLICKR))
        self.assertNotEqual(BITCOIN, FLICKR)

    def test_the_same_bytes_encode_differently(self):
        self.assertNotEqual(_b58_encode(b"Hello World!", BITCOIN),
                            _b58_encode(b"Hello World!", FLICKR))

    def test_a_wrong_alphabet_cannot_be_detected_so_it_is_documented(self):
        # Both alphabets accept this string and return different bytes. The tool
        # must not claim to notice; it says which alphabet to pick instead.
        text = _b58_encode(b"Hello World!", BITCOIN)
        self.assertEqual(_b58_decode(text, BITCOIN), b"Hello World!")
        self.assertNotEqual(_b58_decode(text, FLICKR), b"Hello World!")
        self.assertIn("cannot be detected",
                      registry.get("base58-codec").field_map()["alphabet"].help)

    def test_the_tool_honours_the_choice(self):
        ok, bitcoin_text, error = run("Hello World!", alphabet="Bitcoin")
        self.assertTrue(ok, error)
        ok, flickr_text, error = run("Hello World!", alphabet="Flickr")
        self.assertTrue(ok, error)
        self.assertNotEqual(bitcoin_text, flickr_text)
        self.assertEqual(_b58_decode(bitcoin_text, BITCOIN), b"Hello World!")
        self.assertEqual(_b58_decode(flickr_text, FLICKR), b"Hello World!")


class ThroughTheTool(unittest.TestCase):
    def test_encode_then_decode_in_the_tool(self):
        ok, encoded, error = run("Hello World!")
        self.assertTrue(ok, error)
        self.assertEqual(encoded, "2NEpo7TZRRrLZSi2U")
        ok, decoded, error = run(encoded, action="Decode")
        self.assertTrue(ok, error)
        self.assertIn("Hello World!", decoded)

    def test_text_is_encoded_as_written(self):
        # base64-encode keeps the text as written, and so does this: a trailing
        # space is part of what the person typed, not padding to be tidied away.
        ok, plain, error = run("a")
        self.assertTrue(ok, error)
        ok, spaced, error = run("a ")
        self.assertTrue(ok, error)
        self.assertNotEqual(plain, spaced)

    def test_a_binary_result_is_a_hex_preview_not_a_traceback(self):
        ok, text, error = run(_b58_encode(b"\xff\xfe\x00\x01"), action="Decode")
        self.assertTrue(ok, error)
        self.assertIn("ff fe 00 01", text)
        self.assertIn("binary", text)

    def test_the_save_writes_the_result(self):
        with tempfile.TemporaryDirectory() as folder:
            target = Path(folder) / "out.txt"
            ok, _, error = run("Hello World!", save=str(target))
            self.assertTrue(ok, error)
            self.assertEqual(target.read_text(encoding="utf-8").strip(),
                             "2NEpo7TZRRrLZSi2U")

    def test_the_size_guard_fires_and_names_base64(self):
        ok, _, error = run("x" * (_B58_LIMIT + 1))
        self.assertFalse(ok)
        self.assertIn("use Base64", error)
        self.assertIn("32.00 KB", error)

    def test_a_payload_at_the_limit_still_encodes(self):
        ok, _, error = run("x" * _B58_LIMIT)
        self.assertTrue(ok, error)


if __name__ == "__main__":
    unittest.main(verbosity=2)
