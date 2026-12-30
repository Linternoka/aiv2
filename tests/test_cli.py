# -*- coding: utf-8 -*-
"""Offline CLI-contract tests (argument errors, path preflight, audio validation)."""
import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from aiv2 import Aiv2Error, audio, cli, project  # noqa: E402


def run_main(argv):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = cli.main(argv)
    return rc, json.loads(buf.getvalue())


class CliContractTests(unittest.TestCase):
    def test_argparse_error_is_json_exit_2(self):
        rc, out = run_main(["export", "x.aieprojx", "--out-dir", "x", "--format", "aiff"])
        self.assertEqual(rc, 2)
        self.assertFalse(out["ok"])
        self.assertEqual(out["error"]["code"], "E_ARG")

    def test_argparse_error_compact(self):
        rc, out = run_main(["export", "x.aieprojx", "--out-dir", "x", "--channels", "3", "--compact"])
        self.assertEqual(rc, 2)
        self.assertEqual(out["error"]["code"], "E_ARG")

    def test_extreme_gain_rejected_before_engine(self):
        rc, out = run_main(["export", "x.aieprojx", "--out-dir", "x", "--gain-db", "7000"])
        self.assertEqual(rc, 2)
        self.assertEqual(out["error"]["code"], "E_ARG")

    def test_empty_report_rejected(self):
        rc, out = run_main(["export", "x.aieprojx", "--out-dir", "x", "--report", ""])
        self.assertEqual(rc, 2)
        self.assertEqual(out["error"]["code"], "E_ARG")

    def test_windows_trailing_dot_or_space_rejected(self):
        for p in ("out/block_000.wav.", "out/block_000.wav ", "out /block_000.wav"):
            with self.subTest(p=p):
                with self.assertRaises(Aiv2Error) as cm:
                    cli._check_windows_path_components(Path(p), "output")
                self.assertEqual(cm.exception.code, "E_ARG")
        cli._check_windows_path_components(Path("out/block_000.wav"), "output")

    def test_srt_cue_text_drops_blank_lines(self):
        self.assertEqual(cli._srt_cue_text("一行目\r\n\r\n二行目\n"), "一行目\n二行目")
        self.assertEqual(cli._srt_cue_text("  "), " ")

    def test_bitrate_zero_and_negative_rejected(self):
        for bad in ("0k", "000M"):
            with self.assertRaises(Aiv2Error):
                audio.validate_bitrate(bad)
        self.assertEqual(audio.validate_bitrate("192K"), "192k")

    def test_apply_gain_rejects_overflow(self):
        with self.assertRaises(Aiv2Error) as cm:
            audio.apply_gain(b"\x01\x00", 7000.0)
        self.assertEqual(cm.exception.code, "E_ARG")

    def _fake_chars(self, td):
        p = Path(td) / "chars.json"
        p.write_text(json.dumps({"characters": [
            {"name": "dummy", "voice": "dummy", "engine": "AITalk", "tuning": {}}
        ]}), encoding="utf-8")
        return p

    def test_trailing_dot_report_is_rejected_before_engine(self):
        with tempfile.TemporaryDirectory() as td:
            old = project.CHARACTERS_FILE
            project.CHARACTERS_FILE = self._fake_chars(td)
            try:
                outdir = Path(td) / "out"
                outdir.mkdir()
                rc, out = run_main([
                    "export", str(HERE / "fixtures" / "02_base_saved.aieprojx"),
                    "--out-dir", str(outdir), "--layout", "files",
                    "--report", str(outdir / "block_000.wav."), "--compact"])
                self.assertEqual(rc, 2)
                self.assertEqual(out["error"]["code"], "E_ARG")
                self.assertFalse((outdir / "block_000.wav").exists())
            finally:
                project.CHARACTERS_FILE = old

    def test_directory_target_rejected_before_engine_even_with_force(self):
        with tempfile.TemporaryDirectory() as td:
            old = project.CHARACTERS_FILE
            project.CHARACTERS_FILE = self._fake_chars(td)
            try:
                outdir = Path(td) / "out"
                (outdir / "block_000.wav").mkdir(parents=True)
                rc, out = run_main([
                    "export", str(HERE / "fixtures" / "02_base_saved.aieprojx"),
                    "--out-dir", str(outdir), "--force", "--compact"])
                self.assertEqual(rc, 2)
                self.assertEqual(out["error"]["code"], "E_OUTPUT")
                self.assertTrue((outdir / "block_000.wav").is_dir())
            finally:
                project.CHARACTERS_FILE = old

    def test_outdir_file_rejected_before_engine(self):
        with tempfile.TemporaryDirectory() as td:
            old = project.CHARACTERS_FILE
            project.CHARACTERS_FILE = self._fake_chars(td)
            try:
                p = Path(td) / "not-a-dir"
                p.write_text("x", encoding="utf-8")
                rc, out = run_main([
                    "export", str(HERE / "fixtures" / "02_base_saved.aieprojx"),
                    "--out-dir", str(p), "--compact"])
                self.assertEqual(rc, 2)
                self.assertEqual(out["error"]["code"], "E_OUTPUT")
            finally:
                project.CHARACTERS_FILE = old

    def test_blocks_can_be_repeated_in_order(self):
        ns = cli.build_parser().parse_args(
            ["export", "p.aieprojx", "--out-dir", "out", "--blocks", "2", "--blocks", "0"])
        self.assertEqual(ns.blocks, ["2", "0"])

    def test_sentence_srt_requires_srt(self):
        rc, out = run_main(["export", "p.aieprojx", "--out-dir", "out",
                            "--srt-level", "sentence", "--compact"])
        self.assertEqual(rc, 2)
        self.assertEqual(out["error"]["code"], "E_ARG")

    def test_language_and_dict_argument_validation(self):
        rc, out = run_main(["new", "--voice", "x", "--out", "x", "--language", "english"])
        self.assertEqual(rc, 2)
        self.assertEqual(out["error"]["code"], "E_ARG")
        rc, out = run_main(["new", "--voice", "x", "--out", "x",
                            "--dict", "a.wdic", "--no-dict"])
        self.assertEqual(rc, 2)
        self.assertEqual(out["error"]["code"], "E_ARG")
        ns = cli.build_parser().parse_args(
            ["new", "--voice", "x", "--out", "x", "--language", "kansai", "--dict", "a.wdic"])
        self.assertEqual(ns.language, "kansai")
        self.assertEqual(ns.dict, "a.wdic")
        self.assertFalse(ns.no_dict)

    def test_split_text_sentences(self):
        self.assertEqual(
            cli._split_text_sentences("こんにちは。さようなら。"),
            ["こんにちは。", "さようなら。"])
        self.assertEqual(
            cli._split_text_sentences("『すごい！2026』では、すごいです。"),
            ["『すごい！", "2026』では、すごいです。"])
        self.assertEqual(
            cli._split_text_sentences("「本当？」次の文。"),
            ["「本当？」", "次の文。"])
        self.assertEqual(
            cli._split_text_sentences("なまむぎ、なまごめ、なまたまご……"),
            ["なまむぎ、なまごめ、なまたまご……"])
        self.assertEqual(cli._split_text_sentences("  "), [])


if __name__ == "__main__":
    unittest.main()
