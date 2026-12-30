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

    def test_kansai_compile_and_synth(self):
        w = self.session.compile_text("おはようございます。", "KotonohaAkane_ns_48",
                                      language="kansai", volume=1.0, rate=1.0, pitch=1.0,
                                      emphasis=1.0, styles={"J": 0.0, "A": 0.0,
                                                            "S": 0.0, "C": 0.0})
        self.assertIn("sentences", w["body"])
        r = self.session.synthesize_imkana(w, "KotonohaAkane_ns_48", language="kansai",
                                           volume=1.0, rate=1.0, pitch=1.0, emphasis=1.0,
                                           styles={"J": 0.0, "A": 0.0, "S": 0.0, "C": 0.0})
        self.assertGreater(r["duration"], 0.5)

    def test_ending_and_edge_pause_ops_are_synthesizable(self):
        base_body = json.loads((HERE / "fixtures" / "decoded_02.json").read_text(encoding="utf-8"))
        base_dur = self._synth_body(copy.deepcopy(base_body))["duration"]
        body = copy.deepcopy(base_body)
        project._op_ending(body, {"sentence": 0, "type": "question"})
        self.assertGreater(self._synth_body(body)["duration"], 0.5)
        body = copy.deepcopy(base_body)
        project._op_pause(body, {"sentence": 0, "at": "start", "kind": "any", "ms": 500})
        self.assertGreater(self._synth_body(body)["duration"], base_dur + 0.35)
        body = copy.deepcopy(base_body)
        project._op_pause(body, {"sentence": 0, "at": "end", "kind": "any", "ms": 500})
        self.assertGreater(self._synth_body(body)["duration"], base_dur + 0.35)

    def test_mora_and_accent_split_merge_ops_are_synthesizable(self):
        base_body = json.loads((HERE / "fixtures" / "decoded_02.json").read_text(encoding="utf-8"))
        for op, args in (("mora", {"sentence": 0, "index": 0, "mora": "ギョ"}),
                         ("accent_split", {"sentence": 0, "accent": 0, "at": 2}),
                         ("accent_merge", {"sentence": 0, "accent": 1})):
            body = copy.deepcopy(base_body)
            getattr(project, "_op_" + op)(body, args)
            self.assertGreater(self._synth_body(body)["duration"], 0.5)
        body = copy.deepcopy(base_body)
        body["sentences"][0]["accents"][0]["accentDown"] = 3
        project._op_accent_split(body, {"sentence": 0, "accent": 0, "at": 2})
        self.assertEqual(body["sentences"][0]["accents"][0]["accentDown"], 2)
        self.assertGreater(self._synth_body(body)["duration"], 0.5)

    def test_block_split_and_merge_roundtrip_render(self):
        with tempfile.TemporaryDirectory(prefix="aiv2-e2e-blocks-") as td:
            base = Path(td) / "base.aieprojx"
            split = Path(td) / "split.aieprojx"
            merged = Path(td) / "merged.aieprojx"
            r = subprocess.run(
                [sys.executable, "-X", "utf8", "-m", "aiv2", "new",
                 "--text", "こんにちは。さようなら。", "--voice", "akane",
                 "--encoding", "basic", "--out", str(base), "--compact"],
                cwd=str(HERE.parent), capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            r = subprocess.run(
                [sys.executable, "-X", "utf8", "-m", "aiv2", "edit", str(base),
                 "--out", str(split), "--ops", json.dumps([{"op": "block_split", "block": 0}]),
                 "--compact"],
                cwd=str(HERE.parent), capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            doc = project.load_project(split)
            self.assertEqual([b["text"] for b in doc["textblocks"]],
                             ["こんにちは。", "さようなら。"])
            for block in doc["textblocks"]:
                wrapper = project.project_imkana_wrapper(block)
                self.assertEqual(wrapper["header"]["encryption"], "basic")
            out = Path(td) / "wav"
            r = subprocess.run(
                [sys.executable, "-X", "utf8", "-m", "aiv2", "render", str(split),
                 "--out-dir", str(out), "--compact"],
                cwd=str(HERE.parent), capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertTrue((out / "block_000.wav").is_file())
            self.assertTrue((out / "block_001.wav").is_file())
            r = subprocess.run(
                [sys.executable, "-X", "utf8", "-m", "aiv2", "edit", str(split),
                 "--out", str(merged), "--ops", json.dumps([{"op": "block_merge", "block": 0}]),
                 "--compact"],
                cwd=str(HERE.parent), capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            doc2 = project.load_project(merged)
            self.assertEqual(len(doc2["textblocks"]), 1)
            self.assertEqual(doc2["textblocks"][0]["text"], "こんにちは。さようなら。")
            self.assertEqual(
                project.project_imkana_wrapper(doc2["textblocks"][0])["header"]["encryption"], "basic")
            out2 = Path(td) / "wav_merged"
            r = subprocess.run(
                [sys.executable, "-X", "utf8", "-m", "aiv2", "render", str(merged),
                 "--out-dir", str(out2), "--compact"],
                cwd=str(HERE.parent), capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertTrue((out2 / "block_000.wav").is_file())

    def test_block_split_merge_with_explicit_encoding(self):
        chars = project.load_characters()
        ch = project.resolve_voice("akane", chars)
        base = project.build_block(
            self.session, text="こんにちは。さようなら。", character=ch, encoding="plain")
        doc = project.make_project([base])
        project.apply_ops(doc, self.session, [{"op": "block_split", "block": 0}],
                          encoding="basic")
        self.assertEqual(len(doc["textblocks"]), 2)
        for block in doc["textblocks"]:
            wrapper = project.project_imkana_wrapper(block)
            self.assertEqual(wrapper["header"]["encryption"], "basic")
            body = self.session.decode_imkana(wrapper)
            self.assertEqual(len(body["sentences"]), 1)
            params = project.slider_params(block, ch)
            result = self.session.synthesize_imkana(
                self.session.make_wrapper(body, "plain"), ch["voice"],
                language=project.block_language(block, body), volume=params["volume"],
                rate=params["rate"], pitch=params["pitch"], emphasis=params["emphasis"],
                styles=params["styles"])
            self.assertGreater(result["duration"], 0.5)
        project.apply_ops(doc, self.session, [{"op": "block_merge", "block": 0}],
                          encoding="plain")
        self.assertEqual(len(doc["textblocks"]), 1)
        wrapper = project.project_imkana_wrapper(doc["textblocks"][0])
        self.assertEqual(wrapper["header"]["encryption"], "plain")
        body = self.session.decode_imkana(wrapper)
        self.assertEqual(len(body["sentences"]), 2)
        self.assertGreater(self._synth_body(body)["duration"], 1.0)

    def test_block_split_aligns_newline_and_halfwidth_period(self):
        chars = project.load_characters()
        ch = project.resolve_voice("akane", chars)
        cases = [
            ("こんにちは\nさようなら", ["こんにちは\n", "さようなら"]),
            ("こんにちは｡さようなら。", ["こんにちは｡", "さようなら。"]),
        ]
        for text, parts in cases:
            with self.subTest(text=text):
                base = project.build_block(
                    self.session, text=text, character=ch, encoding="plain")
                doc = project.make_project([base])
                project.apply_ops(doc, self.session, [{"op": "block_split", "block": 0}])
                self.assertEqual([b["text"] for b in doc["textblocks"]], parts)
                project.apply_ops(doc, self.session, [{"op": "block_merge", "block": 0}])
                self.assertEqual(doc["textblocks"][0]["text"], text)
                body = self.session.decode_imkana(
                    project.project_imkana_wrapper(doc["textblocks"][0]))
                self.assertEqual(len(body["sentences"]), 2)
                self.assertGreater(self._synth_body(body)["duration"], 0.5)

    def test_batch_cli_smoke_with_staged_outputs(self):
        with tempfile.TemporaryDirectory(prefix="aiv2-e2e-batch-") as td:
            outdir = Path(td) / "out"
            manifest = Path(td) / "manifest.json"
            manifest.write_text(json.dumps({
                "out_dir": str(outdir),
                "blocks": [{"id": "hello", "text": "こんにちは。", "voice": "akane"}],
            }, ensure_ascii=False), encoding="utf-8")
            r = subprocess.run(
                [sys.executable, "-X", "utf8", "-m", "aiv2", "batch", str(manifest),
                 "--no-dict", "--compact"],
                cwd=str(HERE.parent), capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            out = json.loads(r.stdout)
            self.assertTrue(out["ok"])
            self.assertTrue((outdir / "project.aieprojx").is_file())
            self.assertTrue((outdir / "000_hello.wav").is_file())
            self.assertEqual({p.name for p in outdir.iterdir()},
                             {"project.aieprojx", "000_hello.wav"})

    def test_devoice_values_reach_the_engine(self):
        import hashlib
        base_body = json.loads((HERE / "fixtures" / "decoded_02.json").read_text(encoding="utf-8"))
        base = self._synth_body(copy.deepcopy(base_body))
        voiced_body = copy.deepcopy(base_body)
        project._op_mora(voiced_body, {"sentence": 0, "index": 7, "devoice": "voiced"})
        unvoiced_body = copy.deepcopy(base_body)
        project._op_mora(unvoiced_body, {"sentence": 0, "index": 7, "devoice": "unvoiced"})
        voiced = self._synth_body(voiced_body)
        unvoiced = self._synth_body(unvoiced_body)
        self.assertEqual(hashlib.sha256(voiced["pcm"]).hexdigest(),
                         hashlib.sha256(base["pcm"]).hexdigest())
        self.assertNotEqual(hashlib.sha256(unvoiced["pcm"]).hexdigest(),
                            hashlib.sha256(base["pcm"]).hexdigest())

    def test_accent_down_and_bound_ops_are_synthesizable(self):
        import hashlib
        base_body = json.loads((HERE / "fixtures" / "decoded_02.json").read_text(encoding="utf-8"))
        base = self._synth_body(copy.deepcopy(base_body))
        body = copy.deepcopy(base_body)
        project._op_accent_down(body, {"sentence": 0, "accent": 2, "down": 0})
        changed = self._synth_body(body)
        self.assertGreater(changed["duration"], 0.5)
        self.assertNotEqual(hashlib.sha256(changed["pcm"]).hexdigest(),
                            hashlib.sha256(base["pcm"]).hexdigest())
        for value in ("/1", "$1", "$2"):
            body = copy.deepcopy(base_body)
            project._op_bound(body, {"sentence": 0, "accent": 0, "value": value})
            self.assertGreater(self._synth_body(body)["duration"], 0.5)

    def test_word_dict_changes_compiled_reading(self):
        with tempfile.TemporaryDirectory(prefix="aiv2-e2e-dict-") as td:
            wdic = Path(td) / "user.wdic"
            wdic.write_text("#\n名詞-一般;東京;2;コッチ;1-3:*\n", encoding="utf-8")
            proj = Path(td) / "dict.aieprojx"
            r = subprocess.run(
                [sys.executable, "-X", "utf8", "-m", "aiv2", "new", "--text", "東京",
                 "--voice", "akane", "--language", "standard", "--dict", str(wdic),
                 "--encoding", "plain", "--out", str(proj), "--compact"],
                cwd=str(HERE.parent), capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            doc = project.load_project(proj)
            wrapper = project.project_imkana_wrapper(doc["textblocks"][0])
            moras = "".join(it.get("mora", "")
                            for sent in wrapper["body"]["sentences"]
                            for it in sent.get("timeline", [])
                            if it.get("type") == "mora")
            self.assertIn("コッチ", moras)

    def test_word_dict_default_env_is_auto_loaded(self):
        with tempfile.TemporaryDirectory(prefix="aiv2-e2e-dict-env-") as td:
            wdic = Path(td) / "auto.wdic"
            wdic.write_text("#\n名詞-一般;東京;2;コッチ;1-3:*\n", encoding="utf-8")
            proj = Path(td) / "auto.aieprojx"
            env = dict(os.environ)
            env["AIV2_WDIC_FILE"] = str(wdic)
            r = subprocess.run(
                [sys.executable, "-X", "utf8", "-m", "aiv2", "new", "--text", "東京",
                 "--voice", "akane", "--encoding", "plain", "--out", str(proj), "--compact"],
                cwd=str(HERE.parent), capture_output=True, text=True, encoding="utf-8", env=env)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            doc = project.load_project(proj)
            wrapper = project.project_imkana_wrapper(doc["textblocks"][0])
            moras = "".join(it.get("mora", "")
                            for sent in wrapper["body"]["sentences"]
                            for it in sent.get("timeline", [])
                            if it.get("type") == "mora")
            self.assertIn("コッチ", moras)

    def test_symbol_dict_auto_loaded_and_adds_pause(self):
        with tempfile.TemporaryDirectory(prefix="aiv2-e2e-sdic-") as td:
            sdic = Path(td) / "auto.sdic"
            r = subprocess.run(
                [sys.executable, "-X", "utf8", "-m", "aiv2", "dict", "add",
                 "--kind", "symbol", "--file", str(sdic), "--keyword", "#",
                 "--ms", "700", "--compact"],
                cwd=str(HERE.parent), capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            raw = json.loads(sdic.read_text(encoding="utf-8").splitlines()[2])
            self.assertEqual(raw["replace"]["imkana"]["header"]["encryption"], "basic")
            proj = Path(td) / "auto.aieprojx"
            env = dict(os.environ)
            env["AIV2_SDIC_FILE"] = str(sdic)
            r = subprocess.run(
                [sys.executable, "-X", "utf8", "-m", "aiv2", "new",
                 "--text", "あ#い。", "--voice", "akane", "--encoding", "plain",
                 "--out", str(proj), "--compact"],
                cwd=str(HERE.parent), capture_output=True, text=True, encoding="utf-8", env=env)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            doc = project.load_project(proj)
            wrapper = project.project_imkana_wrapper(doc["textblocks"][0])
            tags = [tag for sent in wrapper["body"]["sentences"]
                    for control in sent.get("controls", [])
                    for tag in control.get("tags", [])]
            self.assertTrue(any("SILENCE msec=700" in tag for tag in tags), tags)

    def test_phrase_dict_auto_loaded_and_replaces_reading(self):
        with tempfile.TemporaryDirectory(prefix="aiv2-e2e-pdic-") as td:
            pdic = Path(td) / "auto.pdic"
            r = subprocess.run(
                [sys.executable, "-X", "utf8", "-m", "aiv2", "dict", "add",
                 "--kind", "phrase", "--file", str(pdic), "--keyword", "東京",
                 "--replace-text", "大阪", "--voice", "akane", "--compact"],
                cwd=str(HERE.parent), capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            proj = Path(td) / "auto.aieprojx"
            env = dict(os.environ)
            env["AIV2_PDIC_FILE"] = str(pdic)
            r = subprocess.run(
                [sys.executable, "-X", "utf8", "-m", "aiv2", "new",
                 "--text", "東京、行きます。", "--voice", "akane", "--encoding", "plain",
                 "--out", str(proj), "--compact"],
                cwd=str(HERE.parent), capture_output=True, text=True, encoding="utf-8", env=env)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            doc = project.load_project(proj)
            wrapper = project.project_imkana_wrapper(doc["textblocks"][0])
            moras = "".join(it.get("mora", "")
                            for sent in wrapper["body"]["sentences"]
                            for it in sent.get("timeline", [])
                            if it.get("type") == "mora")
            self.assertIn("オーサカ", moras)
            self.assertNotIn("トーキョー", moras)

    def test_export_sentence_srt(self):
        with tempfile.TemporaryDirectory(prefix="aiv2-e2e-srt-") as td:
            proj = Path(td) / "two.aieprojx"
            r = subprocess.run(
                [sys.executable, "-X", "utf8", "-m", "aiv2", "new",
                 "--text", "こんにちは。さようなら。", "--voice", "akane",
                 "--no-dict", "--out", str(proj), "--compact"],
                cwd=str(HERE.parent), capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            out = Path(td) / "out"
            r = subprocess.run(
                [sys.executable, "-X", "utf8", "-m", "aiv2", "export", str(proj),
                 "--out-dir", str(out), "--layout", "merged", "--format", "wav",
                 "--srt", "--srt-level", "sentence", "--compact"],
                cwd=str(HERE.parent), capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            rep = json.loads(r.stdout)
            self.assertEqual(len(rep["sentence_timings"]), 2)
            self.assertEqual([t["text"] for t in rep["sentence_timings"]],
                             ["こんにちは。", "さようなら。"])
            srt = (out / "merged.srt").read_text(encoding="utf-8")
            self.assertIn("こんにちは。", srt)
            self.assertIn("さようなら。", srt)
            self.assertAlmostEqual(rep["sentence_timings"][-1]["end_seconds"],
                                   rep["merged"]["duration_seconds"], places=2)

    def test_export_sentence_srt_with_trim_and_lead(self):
        with tempfile.TemporaryDirectory(prefix="aiv2-e2e-srt-trim-") as td:
            proj = Path(td) / "two.aieprojx"
            r = subprocess.run(
                [sys.executable, "-X", "utf8", "-m", "aiv2", "new",
                 "--text", "こんにちは。さようなら。", "--voice", "akane",
                 "--no-dict", "--out", str(proj), "--compact"],
                cwd=str(HERE.parent), capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            out = Path(td) / "out"
            r = subprocess.run(
                [sys.executable, "-X", "utf8", "-m", "aiv2", "export", str(proj),
                 "--out-dir", str(out), "--layout", "merged", "--format", "wav",
                 "--srt", "--srt-level", "sentence", "--trim-silence",
                 "--lead-ms", "20", "--compact"],
                cwd=str(HERE.parent), capture_output=True, text=True, encoding="utf-8")
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            rep = json.loads(r.stdout)
            times = rep["sentence_timings"]
            self.assertEqual(len(times), 2)
            self.assertGreaterEqual(times[0]["start_seconds"], 0.01)
            self.assertGreaterEqual(times[0]["end_seconds"], times[0]["start_seconds"])
            self.assertGreaterEqual(times[1]["start_seconds"], times[0]["end_seconds"])
            self.assertLessEqual(times[-1]["end_seconds"], rep["merged"]["duration_seconds"] + 0.001)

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
