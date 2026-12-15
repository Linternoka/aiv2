# -*- coding: utf-8 -*-
"""Live tests: need the original A.I.VOICE2 Editor running and authenticated.

Set AIV2_E2E=1 to opt in; the default unittest discovery must stay offline.
"""
import json
import os
import copy
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from aiv2 import engine, project  # noqa: E402
from aiv2.engine import EngineSession  # noqa: E402
from aiv2 import audio  # noqa: E402


def minimal_block(speed=0.99):
    return {"tuning": {"slider": {
        "volume": 1.0, "speed": speed, "pitch": 1.0, "emph": 1.0,
        "styles": {"J": {"value": 0.0}, "A": {"value": 0.0},
                   "S": {"value": 0.0}, "C": {"value": 0.0}},
    }}}


@unittest.skipUnless(os.environ.get("AIV2_E2E") == "1",
                     "live Editor test; set AIV2_E2E=1 and keep the Editor running")
class IntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        # The engine library supports one init/terminate cycle per process.
        cls.session = EngineSession().open()

    @classmethod
    def tearDownClass(cls):
        cls.session.close()

    def test_decode_basic_matches_saved_plaintext(self):
        doc = project.load_project(HERE / "fixtures" / "02_base_saved.aieprojx")
        expected = json.loads((HERE / "fixtures" / "decoded_02.json").read_text(encoding="utf-8"))
        self.assertEqual(self.session.decode_imkana(doc["textblocks"][0]["imkana"]), expected)

    def test_plain_and_basic_roundtrip(self):
        expected = json.loads((HERE / "fixtures" / "decoded_02.json").read_text(encoding="utf-8"))
        p = self.session.make_wrapper(expected, "plain")
        self.assertEqual(self.session.decode_imkana(p), expected)
        b = self.session.make_wrapper(expected, "basic")
        self.assertIsInstance(b["body"], str)
        self.assertEqual(self.session.decode_imkana(b), expected)

    def test_compile_text(self):
        w = self.session.compile_text("おはようございます。", "KotonohaAkane_ns_48", rate=1.0,
                                      volume=1.0, pitch=1.0, emphasis=1.0,
                                      styles={"J": 0.0, "A": 0.0, "S": 0.0, "C": 0.0})
        self.assertEqual(w["header"]["encryption"], "plain")
        self.assertIn("sentences", w["body"])
        self.assertTrue(w["body"]["sentences"])

    def _synth_body(self, body):
        return self.session.synthesize_imkana(
            self.session.make_wrapper(body, "plain"), "KotonohaAkane_ns_48",
            volume=1.0, rate=0.99, pitch=1.0, emphasis=1.0,
            styles={"J": 0.0, "A": 0.0, "S": 0.0, "C": 0.0})

    def test_param_edit_actually_changes_rendered_duration(self):
        base_body = json.loads((HERE / "fixtures" / "decoded_02.json").read_text(encoding="utf-8"))
        base_dur = self._synth_body(copy.deepcopy(base_body))["duration"]
        body = copy.deepcopy(base_body)
        block = minimal_block()
        project._op_param(block, body, {"speed": 1.5})
        new_dur = self._synth_body(body)["duration"]
        # Before syncing controls this was identical to base_dur (controls override config).
        self.assertLess(new_dur, base_dur - 0.3)
        self.assertGreater(new_dur, 2.0)

    def test_phrase_param_limited_to_one_accent_phrase(self):
        base_body = json.loads((HERE / "fixtures" / "decoded_02.json").read_text(encoding="utf-8"))
        base_dur = self._synth_body(copy.deepcopy(base_body))["duration"]
        body = copy.deepcopy(base_body)
        project._op_phrase_param(minimal_block(), body, {"sentence": 0, "accent": 1, "speed": 1.4})
        new_dur = self._synth_body(body)["duration"]
        # ~3.334s: faster only for phrase 2 and restored afterwards. Persistent
        # speed would be ~3.03s; untouched is 3.39s.
        self.assertLess(new_dur, base_dur - 0.02)
        self.assertGreater(new_dur, base_dur - 0.15)

    def test_text_and_voice_ops_recompile(self):
        doc = project.load_project(HERE / "fixtures" / "02_base_saved.aieprojx")
        tb0 = doc["textblocks"][0]
        tb0["id"] = "greeting"
        tb0["note"] = "keep-me"
        tb0["tuning"]["slider"]["speed"] = 1.23
        tb0["characterForReconstruction"]["voiceEffects"]["middlePause"] = 999.0
        res = project.apply_ops(doc, self.session, [{"op": "text", "block": 0, "text": "おはようございます。"}])
        self.assertTrue(res["applied"][0]["recompiled"])
        tb = doc["textblocks"][0]
        self.assertEqual(tb["text"], "おはようございます。")
        self.assertEqual(tb["id"], "greeting")
        self.assertEqual(tb["note"], "keep-me")
        self.assertAlmostEqual(tb["tuning"]["slider"]["speed"], 1.23)
        self.assertEqual(tb["characterForReconstruction"]["voiceEffects"]["middlePause"], 999.0)
        body = self.session.decode_imkana(tb["imkana"])
        moras = "".join(x.get("mora", "") for x in body["sentences"][0]["timeline"])
        self.assertTrue(moras.startswith("オハヨー"))
        res2 = project.apply_ops(doc, self.session, [{"op": "voice", "block": 0, "voice": "aoi"}])
        tb2 = doc["textblocks"][0]
        self.assertIn("葵", tb2["character"])
        self.assertEqual(tb2["text"], "おはようございます。")
        self.assertEqual(tb2["id"], "greeting")
        self.assertEqual(tb2["note"], "keep-me")
        self.assertEqual(tb2["characterForReconstruction"]["voice"], "KotonohaAoi_ns_48")
        self.assertAlmostEqual(tb2["tuning"]["slider"]["speed"], 1.0)
        self.assertTrue(res2["applied"][0]["recompiled"])

    def test_export_cli_smoke_wav(self):
        with tempfile.TemporaryDirectory(prefix="aiv2-e2e-export-") as td:
            out = Path(td) / "out"
            r = subprocess.run(
                [sys.executable, "-X", "utf8", "-m", "aiv2", "export",
                 str(HERE / "fixtures" / "02_base_saved.aieprojx"),
                 "--out-dir", str(out), "--layout", "both", "--format", "wav",
                 "--trim-silence", "--gap-ms", "150", "--lead-ms", "20",
                 "--write-text", "--srt", "--compact"],
                cwd=str(HERE.parent), capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            rep = json.loads(r.stdout)
            self.assertTrue(rep["ok"])
            self.assertTrue((out / "block_000.wav").is_file())
            self.assertTrue((out / "merged.wav").is_file())
            self.assertTrue((out / "merged.srt").is_file())
            self.assertEqual(len(rep["timings"]), 1)
            self.assertLess(rep["blocks"][0]["duration_seconds"], rep["blocks"][0]["raw_duration_seconds"])
            self.assertAlmostEqual(rep["timings"][0]["end_seconds"], rep["merged"]["duration_seconds"], places=3)

    @unittest.skipUnless(audio.have_ffmpeg(), "ffmpeg not on PATH")
    def test_export_cli_smoke_mp3(self):
        with tempfile.TemporaryDirectory(prefix="aiv2-e2e-mp3-") as td:
            r = subprocess.run(
                [sys.executable, "-X", "utf8", "-m", "aiv2", "export",
                 str(HERE / "fixtures" / "02_base_saved.aieprojx"),
                 "--out-dir", td, "--layout", "merged", "--format", "mp3", "--compact"],
                cwd=str(HERE.parent), capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            rep = json.loads(r.stdout)
            self.assertTrue(Path(rep["merged"]["path"]).is_file())
            self.assertEqual(rep["files"], [])
            self.assertGreater(rep["merged"]["bytes"], 1000)


if __name__ == "__main__":
    unittest.main()
