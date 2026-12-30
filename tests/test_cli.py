# -*- coding: utf-8 -*-
"""Offline CLI-contract tests (argument errors, path preflight, audio validation)."""
import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from aiv2 import Aiv2Error, audio, cli, project  # noqa: E402


def run_main(argv):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = cli.main(argv)
    return rc, json.loads(buf.getvalue())


FAKE_CHARACTER = {
    "name": "dummy", "voice": "dummy", "alias": "dummy",
    "defaults": {"volume": 1.0, "speed": 1.0, "pitch": 1.0, "emph": 1.0, "styles": {}},
}


def fake_batch_block(session, *, text, character, **kwargs):
    wrapper = {"header": {"contentType": "imkana", "version": [1, 0, 0],
                          "encryption": "plain"}, "body": {"sentences": []}}
    return {"engine": "AITalk", "character": character["name"], "text": text,
            "imkana": json.dumps(wrapper),
            "tuning": {"slider": {"volume": 1.0, "speed": 1.0, "pitch": 1.0, "emph": 1.0,
                                  "styles": {}}},
            "characterForReconstruction": {}}


class FakeBatchSession:
    def __init__(self, fail_on=None):
        self.calls = 0
        self.fail_on = fail_on

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def set_word_dict(self, *args):
        pass

    def set_phrase_dict(self, *args):
        pass

    def set_symbol_dict(self, *args):
        pass

    def make_wrapper(self, body, encryption="plain", header=None):
        return {"header": {"contentType": "imkana", "version": [1, 0, 0],
                           "encryption": "plain"}, "body": body}

    def decode_imkana(self, wrapper):
        return wrapper["body"]

    def synthesize_imkana(self, *args, **kwargs):
        self.calls += 1
        if self.calls == self.fail_on:
            raise Aiv2Error("E_SYNTH", "fake synthesis failure")
        pcm = b"\x00\x00" * 48
        return {"pcm": pcm, "sample_rate": 48000, "duration": len(pcm) / 2 / 48000,
                "bytes": len(pcm)}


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
        for p in ("out/CON.wav", "out/aux.txt", "out/COM1.log"):
            with self.subTest(p=p):
                with self.assertRaises(Aiv2Error) as cm:
                    cli._check_windows_path_components(Path(p), "output")
                self.assertEqual(cm.exception.code, "E_ARG")
        cli._check_windows_path_components(Path("out/block_000.wav"), "output")
        cli._check_windows_path_components(Path("out/console.wav"), "output")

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
            project.split_text_sentences("こんにちは。さようなら。"),
            ["こんにちは。", "さようなら。"])
        self.assertEqual(
            project.split_text_sentences("『すごい！2026』では、すごいです。"),
            ["『すごい！", "2026』では、すごいです。"])
        self.assertEqual(
            project.split_text_sentences("「本当？」次の文。"),
            ["「本当？」", "次の文。"])
        self.assertEqual(
            project.split_text_sentences("なまむぎ、なまごめ、なまたまご……"),
            ["なまむぎ、なまごめ、なまたまご……"])
        self.assertEqual(
            project.split_text_sentences("こんにちは\nさようなら"),
            ["こんにちは", "さようなら"])
        self.assertEqual(
            project.split_text_sentences("こんにちは\r\nさようなら。"),
            ["こんにちは", "さようなら。"])
        self.assertEqual(
            project.split_text_sentences("こんにちは｡さようなら。"),
            ["こんにちは｡", "さようなら。"])
        self.assertEqual(
            project.split_text_sentences("こんにちは\u2028さようなら"),
            ["こんにちは\u2028さようなら"])
        self.assertEqual(project.split_text_sentences("  "), [])

    def test_file_read_errors_use_e_arg(self):
        with tempfile.TemporaryDirectory() as td:
            missing = Path(td) / "missing.json"
            rc, out = run_main([
                "new", "--text-file", str(missing), "--voice", "dummy",
                "--out", str(Path(td) / "x.aieprojx"), "--compact"])
            self.assertEqual(rc, 2)
            self.assertEqual(out["error"]["code"], "E_ARG")
            rc, out = run_main([
                "edit", str(HERE / "fixtures" / "02_base_saved.aieprojx"),
                "--out", str(Path(td) / "y.aieprojx"),
                "--ops-file", str(missing), "--compact"])
            self.assertEqual(rc, 2)
            self.assertEqual(out["error"]["code"], "E_ARG")
            rc, out = run_main(["batch", str(missing), "--compact"])
            self.assertEqual(rc, 2)
            self.assertEqual(out["error"]["code"], "E_ARG")
            bad = Path(td) / "bad.json"
            bad.write_text("{oops", encoding="utf-8")
            rc, out = run_main(["batch", str(bad), "--compact"])
            self.assertEqual(rc, 2)
            self.assertEqual(out["error"]["code"], "E_ARG")
            non_utf8 = Path(td) / "non-utf8.json"
            non_utf8.write_bytes(b"\xff\xfe\x00")
            rc, out = run_main(["batch", str(non_utf8), "--compact"])
            self.assertEqual(rc, 2)
            self.assertEqual(out["error"]["code"], "E_ARG")

    def test_batch_and_render_reject_file_outdir(self):
        with tempfile.TemporaryDirectory() as td:
            not_dir = Path(td) / "out"
            not_dir.write_text("x", encoding="utf-8")
            manifest = Path(td) / "manifest.json"
            manifest.write_text(json.dumps({
                "out_dir": str(not_dir),
                "blocks": [{"id": "a", "text": "あ", "voice": "dummy"}],
            }), encoding="utf-8")
            rc, out = run_main(["batch", str(manifest), "--compact"])
            self.assertEqual(rc, 2)
            self.assertEqual(out["error"]["code"], "E_OUTPUT")
            old = project.CHARACTERS_FILE
            project.CHARACTERS_FILE = self._fake_chars(td)
            try:
                rc, out = run_main([
                    "render", str(HERE / "fixtures" / "02_base_saved.aieprojx"),
                    "--out-dir", str(not_dir), "--compact"])
            finally:
                project.CHARACTERS_FILE = old
            self.assertEqual(rc, 2)
            self.assertEqual(out["error"]["code"], "E_OUTPUT")

    def test_batch_rejects_colliding_outputs_and_manifest_overwrite(self):
        with tempfile.TemporaryDirectory() as td:
            outdir = Path(td) / "out"
            manifest = Path(td) / "manifest.json"
            manifest.write_text(json.dumps({
                "out_dir": str(outdir),
                "project": str(outdir / "000_intro.wav"),
                "render": True,
                "blocks": [{"id": "intro", "text": "あ", "voice": "dummy"}],
            }), encoding="utf-8")
            rc, out = run_main(["batch", str(manifest), "--compact"])
            self.assertEqual(rc, 2)
            self.assertEqual(out["error"]["code"], "E_ARG")
            payload = {
                "project": str(manifest),
                "render": False,
                "blocks": [{"id": "intro", "text": "あ", "voice": "dummy"}],
            }
            manifest.write_text(json.dumps(payload), encoding="utf-8")
            rc, out = run_main(["batch", str(manifest), "--compact"])
            self.assertEqual(rc, 2)
            self.assertEqual(out["error"]["code"], "E_ARG")
            self.assertEqual(json.loads(manifest.read_text(encoding="utf-8")), payload)

    def test_export_rejects_case_insensitive_path_collision(self):
        with tempfile.TemporaryDirectory() as td:
            old = project.CHARACTERS_FILE
            project.CHARACTERS_FILE = self._fake_chars(td)
            try:
                outdir = Path(td) / "out"
                rc, out = run_main([
                    "export", str(HERE / "fixtures" / "02_base_saved.aieprojx"),
                    "--out-dir", str(outdir), "--layout", "both",
                    "--merged-name", "BLOCK_000", "--compact"])
            finally:
                project.CHARACTERS_FILE = old
            self.assertEqual(rc, 2)
            self.assertEqual(out["error"]["code"], "E_ARG")
            self.assertFalse(outdir.exists())

    def test_ops_stdin_is_read_as_utf8(self):
        class FakeStdin:
            def __init__(self, data):
                self.buffer = io.BytesIO(data)

            def read(self):
                raise AssertionError("must read the byte buffer, not the locale stream")

        payload = [{"op": "text", "text": "おはよう"}]
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        with mock.patch.object(sys, "stdin", FakeStdin(raw)):
            self.assertEqual(cli._read_json_arg("-", None, "--ops"), payload)
        with mock.patch.object(sys, "stdin", FakeStdin(b"\xff")):
            with self.assertRaises(Aiv2Error) as cm:
                cli._read_json_arg("-", None, "--ops")
        self.assertEqual(cm.exception.code, "E_ARG")

    def test_batch_rejects_bad_field_types(self):
        with tempfile.TemporaryDirectory() as td:
            cases = [
                {"out_dir": 123, "blocks": [{"text": "あ", "voice": "dummy"}]},
                {"out_dir": str(Path(td) / "out"), "project": 123,
                 "blocks": [{"text": "あ", "voice": "dummy"}]},
                {"out_dir": str(Path(td) / "out"), "render": "false",
                 "blocks": [{"text": "あ", "voice": "dummy"}]},
            ]
            for i, payload in enumerate(cases):
                p = Path(td) / f"bad-{i}.json"
                p.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
                rc, out = run_main(["batch", str(p), "--compact"])
                self.assertEqual(rc, 2, out)
                self.assertEqual(out["error"]["code"], "E_ARG")
                self.assertFalse((Path(td) / "out").exists())

    def test_batch_stages_outputs_until_all_succeed(self):
        with tempfile.TemporaryDirectory() as td:
            outdir = Path(td) / "out"
            manifest = Path(td) / "manifest.json"
            manifest.write_text(json.dumps({
                "out_dir": str(outdir),
                "blocks": [{"id": "a", "text": "あ", "voice": "dummy"},
                           {"id": "b", "text": "い", "voice": "dummy"}],
            }), encoding="utf-8")
            fake = FakeBatchSession()
            with mock.patch.object(cli.engine, "EngineSession", return_value=fake), \
                    mock.patch.object(project, "load_characters", return_value=[FAKE_CHARACTER]), \
                    mock.patch.object(project, "build_block", side_effect=fake_batch_block):
                rc, out = run_main(["batch", str(manifest), "--no-dict", "--compact"])
            self.assertEqual(rc, 0, out)
            self.assertTrue(out["rendered"])
            names = {p.name for p in outdir.iterdir()}
            self.assertEqual(names, {"000_a.wav", "001_b.wav", "project.aieprojx"})

    def test_batch_failure_preserves_existing_outputs_and_removes_stage(self):
        with tempfile.TemporaryDirectory() as td:
            outdir = Path(td) / "out"
            outdir.mkdir()
            existing = outdir / "000_a.wav"
            existing.write_bytes(b"KEEP")
            manifest = Path(td) / "manifest.json"
            manifest.write_text(json.dumps({
                "out_dir": str(outdir),
                "blocks": [{"id": "a", "text": "あ", "voice": "dummy"},
                           {"id": "b", "text": "い", "voice": "dummy"}],
            }), encoding="utf-8")
            fake = FakeBatchSession(fail_on=2)
            with mock.patch.object(cli.engine, "EngineSession", return_value=fake), \
                    mock.patch.object(project, "load_characters", return_value=[FAKE_CHARACTER]), \
                    mock.patch.object(project, "build_block", side_effect=fake_batch_block):
                rc, out = run_main(["batch", str(manifest), "--no-dict", "--force", "--compact"])
            self.assertEqual(rc, 2)
            self.assertEqual(out["error"]["code"], "E_SYNTH")
            self.assertEqual([p.name for p in outdir.iterdir()], ["000_a.wav"])
            self.assertEqual(existing.read_bytes(), b"KEEP")

    def test_inputs_are_never_overwritten_by_outputs(self):
        fixture = HERE / "fixtures" / "02_base_saved.aieprojx"
        with tempfile.TemporaryDirectory() as td:
            source = Path(td) / "source.aieprojx"
            source.write_bytes(fixture.read_bytes())
            before = source.read_bytes()
            old = project.CHARACTERS_FILE
            project.CHARACTERS_FILE = self._fake_chars(td)
            try:
                rc, out = run_main([
                    "export", str(source), "--out-dir", str(Path(td) / "out"),
                    "--report", str(source), "--force", "--compact"])
                self.assertEqual(rc, 2)
                self.assertEqual(out["error"]["code"], "E_ARG")
                self.assertEqual(source.read_bytes(), before)
                self.assertFalse((Path(td) / "out").exists())

                render_dir = Path(td) / "render"
                render_dir.mkdir()
                render_source = render_dir / "block_000.wav"
                render_source.write_bytes(fixture.read_bytes())
                rc, out = run_main([
                    "render", str(render_source), "--out-dir", str(render_dir),
                    "--force", "--compact"])
                self.assertEqual(rc, 2)
                self.assertEqual(out["error"]["code"], "E_ARG")
                self.assertEqual(render_source.read_bytes(), before)

                text_file = Path(td) / "prompt.txt"
                text_file.write_text("こんにちは。", encoding="utf-8")
                rc, out = run_main([
                    "new", "--text-file", str(text_file), "--voice", "dummy",
                    "--out", str(text_file), "--force", "--compact"])
                self.assertEqual(rc, 2)
                self.assertEqual(out["error"]["code"], "E_ARG")
                self.assertEqual(text_file.read_text(encoding="utf-8"), "こんにちは。")
            finally:
                project.CHARACTERS_FILE = old
            ops_file = Path(td) / "ops.json"
            ops_file.write_text('[{"op":"accent","sentence":0,"accent":0,"up":2}]',
                                encoding="utf-8")
            ops_before = ops_file.read_bytes()
            rc, out = run_main([
                "edit", str(HERE / "fixtures" / "02_base_saved.aieprojx"),
                "--out", str(ops_file), "--ops-file", str(ops_file),
                "--force", "--compact"])
            self.assertEqual(rc, 2)
            self.assertEqual(out["error"]["code"], "E_ARG")
            self.assertEqual(ops_file.read_bytes(), ops_before)
            batch_dir = Path(td) / "batch"
            batch_dir.mkdir()
            manifest = batch_dir / "000_intro.wav"
            payload = {"out_dir": str(batch_dir), "render": True,
                       "blocks": [{"id": "intro", "text": "あ", "voice": "dummy"}]}
            manifest.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
            before_manifest = manifest.read_bytes()
            rc, out = run_main(["batch", str(manifest), "--force", "--compact"])
            self.assertEqual(rc, 2)
            self.assertEqual(out["error"]["code"], "E_ARG")
            self.assertEqual(manifest.read_bytes(), before_manifest)

    def test_load_characters_errors_are_structured(self):
        old = project.CHARACTERS_FILE
        with tempfile.TemporaryDirectory() as td:
            contents = [
                "{bad", "[]", '{"characters":"x"}', '{"characters":[1]}',
                '{"characters":[{"name":"x","voice":"v","tuning":{"speed":"bad"}}]}',
            ]
            try:
                for i, content in enumerate(contents):
                    p = Path(td) / f"chars-{i}.json"
                    p.write_text(content, encoding="utf-8")
                    project.CHARACTERS_FILE = p
                    rc, out = run_main(["voices", "--compact"])
                    self.assertEqual(rc, 2, out)
                    self.assertEqual(out["error"]["code"], "E_CHARACTERS")
            finally:
                project.CHARACTERS_FILE = old

    def test_render_rejects_duplicate_blocks_before_output(self):
        old = project.CHARACTERS_FILE
        with tempfile.TemporaryDirectory() as td:
            project.CHARACTERS_FILE = self._fake_chars(td)
            try:
                outdir = Path(td) / "out"
                rc, out = run_main([
                    "render", str(HERE / "fixtures" / "02_base_saved.aieprojx"),
                    "--out-dir", str(outdir), "--blocks", "0,0", "--compact"])
            finally:
                project.CHARACTERS_FILE = old
            self.assertEqual(rc, 2)
            self.assertEqual(out["error"]["code"], "E_ARG")
            self.assertFalse(outdir.exists())


if __name__ == "__main__":
    unittest.main()
