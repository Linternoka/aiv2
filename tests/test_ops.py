# -*- coding: utf-8 -*-
"""Offline tests for the verified imkana edit vocabulary.

Run:  python -m unittest discover -s tests -v   (from the aiv2 project root)
"""
import copy
import json
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from aiv2 import Aiv2Error  # noqa: E402
from aiv2 import project  # noqa: E402


def fixture(name: str) -> dict:
    return json.loads((HERE / "fixtures" / name).read_text(encoding="utf-8"))


class OpTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = fixture("decoded_02.json")
        cls.acc = fixture("decoded_03.json")
        cls.any = fixture("decoded_04.json")
        cls.short = fixture("decoded_07.json")
        cls.long = fixture("decoded_08.json")

    def test_schema(self):
        s = self.base["sentences"][0]
        self.assertEqual(len(s["accents"]), 3)
        self.assertEqual(s["accents"][0]["accentUp"], 3)

    def test_accent_changes_only_accent_up(self):
        b = copy.deepcopy(self.base)
        r = project._op_accent(b, {"sentence": 0, "accent": 0, "up": 2})
        self.assertEqual(b, self.acc)
        self.assertEqual(r["accentUp"], [3, 2])

    def test_short_pause_matches_gui_sample(self):
        b = copy.deepcopy(self.base)
        project._op_pause(b, {"sentence": 0, "before_accent": 1, "kind": "short"})
        self.assertEqual(b, self.short)
        tl = b["sentences"][0]["timeline"]
        self.assertEqual(tl[3], {"type": "pause", "pause": "_1"})
        self.assertEqual(b["sentences"][0]["accents"][0]["bound"], "$1")
        self.assertEqual(b["sentences"][0]["accents"][1]["begin"], 4)

    def test_long_pause_matches_gui_sample(self):
        b = copy.deepcopy(self.base)
        project._op_pause(b, {"sentence": 0, "before_accent": 1, "kind": "long"})
        self.assertEqual(b, self.long)

    def test_accent_plus_any_pause_matches_gui_sample(self):
        b = copy.deepcopy(self.base)
        project._op_accent(b, {"sentence": 0, "accent": 0, "up": 2})
        project._op_pause(b, {"sentence": 0, "before_accent": 1, "kind": "any", "ms": 80500})
        self.assertEqual(b, self.any)

    def test_remove_pause_returns_to_base(self):
        b = copy.deepcopy(self.base)
        project._op_pause(b, {"sentence": 0, "before_accent": 1, "kind": "short"})
        project._op_pause(b, {"sentence": 0, "before_accent": 1, "kind": "none"})
        self.assertEqual(b, self.base)

    def test_any_pause_replaced_by_short(self):
        b = copy.deepcopy(self.base)
        project._op_pause(b, {"sentence": 0, "before_accent": 1, "kind": "any", "ms": 500})
        project._op_pause(b, {"sentence": 0, "before_accent": 1, "kind": "short"})
        self.assertEqual(b, self.short)
        # no SILENCE tag left behind at the boundary
        for c in b["sentences"][0]["controls"]:
            self.assertFalse(any("SILENCE" in t for t in c.get("tags", [])))

    def test_invalid_targets(self):
        b = copy.deepcopy(self.base)
        with self.assertRaises(Aiv2Error):
            project._op_pause(b, {"sentence": 0, "before_accent": 0, "kind": "short"})
        with self.assertRaises(Aiv2Error):
            project._op_pause(b, {"sentence": 0, "before_accent": 1, "kind": "any", "ms": 79})
        with self.assertRaises(Aiv2Error):
            project._op_accent(b, {"sentence": 0, "accent": 0, "up": 99})
        with self.assertRaises(Aiv2Error):
            project._op_accent(b, {"sentence": 0, "accent": 99, "up": 1})

    def test_summary_indexes(self):
        summ = project.summarize_body(self.base)
        s = summ["sentences"][0]
        self.assertEqual(s["index"], 0)
        self.assertEqual(s["timeline"][0]["index"], 0)
        self.assertEqual(s["accents"][0]["moraText"], "キョーワ")
        self.assertEqual(s["accents"][1]["index"], 1)


if __name__ == "__main__":
    unittest.main()
