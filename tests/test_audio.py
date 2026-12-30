# -*- coding: utf-8 -*-
"""Offline tests for PCM helpers used by export (no Editor, no ffmpeg)."""
import array
import sys
import tempfile
import unittest
import wave
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from aiv2 import Aiv2Error, audio  # noqa: E402


def pcm(values):
    a = array.array("h", values)
    return a.tobytes()


def samples(data):
    a = array.array("h")
    a.frombytes(data)
    return list(a)


class AudioTests(unittest.TestCase):
    def test_silence_pcm_length(self):
        self.assertEqual(len(audio.silence_pcm(10, 48000)), 960)
        self.assertEqual(set(audio.silence_pcm(10, 48000)), {0})

    def test_trim_silence_keeps_edges_and_fades(self):
        sr = 1000
        x = [0] * 100 + [1000] * 200 + [0] * 100
        y = audio.trim_silence(pcm(x), sr, threshold=400, head_ms=0, tail_ms=0, fade_ms=0)
        self.assertEqual(samples(y), [1000] * 200)
        y = audio.trim_silence(pcm(x), sr, threshold=400, head_ms=10, tail_ms=10, fade_ms=5)
        self.assertEqual(len(samples(y)), 220)
        ys = samples(y)
        self.assertEqual(ys[0], 0)      # fade starts at zero
        self.assertEqual(ys[-1], 0)     # and ends at zero
        self.assertIn(1000, ys)

    def test_trim_silence_silent_block_raises(self):
        with self.assertRaises(ValueError):
            audio.trim_silence(b"\x00\x00" * 100, 48000, threshold=400)

    def test_trim_silence_info_reports_kept_range(self):
        sr = 1000
        x = [0] * 100 + [1000] * 200 + [0] * 100
        y, start, end = audio.trim_silence_info(pcm(x), sr, threshold=400,
                                                 head_ms=0, tail_ms=0, fade_ms=0)
        self.assertEqual((start, end), (100, 300))
        self.assertEqual(samples(y), [1000] * 200)

    def test_apply_gain_and_clipping_count(self):
        y, clipped = audio.apply_gain(pcm([100, -100, 0]), 6.0206)
        self.assertEqual(clipped, 0)
        self.assertEqual(samples(y)[0], 200)
        y, clipped = audio.apply_gain(pcm([-30000, 30000]), 6.0)
        self.assertEqual(clipped, 2)
        self.assertEqual(samples(y), [-32768, 32767])

    def test_concat_with_gap(self):
        merged = audio.concat_pcm([pcm([1, 2]), pcm([3])], gap_ms=1, sample_rate=1000)
        self.assertEqual(samples(merged), [1, 2, 0, 3])

    def test_write_wav_roundtrip(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "a.wav"
            audio.write_wav(p, pcm([1, -2, 3]), 48000)
            with wave.open(str(p), "rb") as w:
                self.assertEqual(w.getnframes(), 3)
                self.assertEqual(w.getframerate(), 48000)
                self.assertEqual(w.getnchannels(), 1)
                self.assertEqual(w.getsampwidth(), 2)

    def test_invalid_pcm_rates_and_output_parent_are_structured_errors(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "bad.wav"
            with self.assertRaises(Aiv2Error):
                audio.apply_gain(b"\x01\x02\x03", 0.0)
            with self.assertRaises(Aiv2Error):
                audio.write_wav(p, b"\x01\x02\x03", 48000)
            self.assertFalse(p.exists())
            for rate in (0, -1):
                with self.assertRaises(Aiv2Error):
                    audio.pcm_seconds(b"\x00\x00", rate)
                with self.assertRaises(Aiv2Error):
                    audio.write_wav(p, b"\x00\x00", rate)
            not_dir = Path(td) / "not-a-dir"
            not_dir.write_text("x", encoding="utf-8")
            with self.assertRaises(Aiv2Error) as cm:
                audio.encode_to(not_dir / "a.wav", b"\x00\x00", 48000, "wav")
            self.assertEqual(cm.exception.code, "E_OUTPUT")


if __name__ == "__main__":
    unittest.main()
