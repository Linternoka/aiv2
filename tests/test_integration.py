# -*- coding: utf-8 -*-
"""Live tests: need the original A.I.VOICE2 Editor running and authenticated.

Set AIV2_E2E=1 to opt in; the default unittest discovery must stay offline.
"""
import json
import os
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from aiv2 import engine, project  # noqa: E402
from aiv2.engine import EngineSession  # noqa: E402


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


if __name__ == "__main__":
    unittest.main()
