# -*- coding: utf-8 -*-
"""Offline tests for the verified imkana edit vocabulary.

Run:  python -m unittest discover -s tests -v   (from the aiv2 project root)
"""
import copy
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from aiv2 import Aiv2Error  # noqa: E402
from aiv2 import project  # noqa: E402


def fixture(name: str) -> dict:
    return json.loads((HERE / "fixtures" / name).read_text(encoding="utf-8"))


def minimal_block(speed=0.99):
    return {"tuning": {"slider": {
        "volume": 1.0, "speed": speed, "pitch": 1.0, "emph": 1.0,
        "styles": {"J": {"name": "喜び", "value": 0.0},
                   "A": {"name": "怒り", "value": 0.0},
                   "S": {"name": "悲しみ", "value": 0.0},
                   "C": {"name": "蕾", "value": 0.0}},
    }}}


def control_at(body, position, sentence=0):
    for c in body["sentences"][sentence].get("controls", []):
        if c["position"] == position:
            return c
    return None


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

    def test_accent_up_syncs_down_for_unaccented_and_rejects_bad_down(self):
        b = copy.deepcopy(self.base)
        r = project._op_accent(b, {"sentence": 0, "accent": 2, "up": 0})
        self.assertEqual(b["sentences"][0]["accents"][2]["accentDown"], 0)
        self.assertEqual(r["accentDown"], [2, 0])
        with self.assertRaises(Aiv2Error):
            project._op_accent(b, {"sentence": 0, "accent": 0, "up": 4})
        b = copy.deepcopy(self.base)
        project._op_accent_down(b, {"sentence": 0, "accent": 2, "down": 2})
        with self.assertRaises(Aiv2Error):
            project._op_accent(b, {"sentence": 0, "accent": 2, "up": 3})

    def test_accent_down_changes_only_down(self):
        b = copy.deepcopy(self.base)
        r = project._op_accent_down(b, {"sentence": 0, "accent": 2, "down": 3})
        self.assertEqual(b["sentences"][0]["accents"][2]["accentDown"], 3)
        self.assertEqual(b["sentences"][0]["accents"][2]["accentUp"], 1)
        self.assertEqual(r["accentDown"], [2, 3])
        r = project._op_accent_down(b, {"sentence": 0, "accent": 0, "accentDown": 0})
        self.assertEqual(r["accentDown"], [0, 0])

    def test_accent_down_invalid(self):
        b = copy.deepcopy(self.base)
        for args in ({"sentence": 0, "accent": 0},                 # missing down
                     {"sentence": 0, "accent": 0, "down": 2},     # below accentUp
                     {"sentence": 0, "accent": 1, "down": 1},     # up=0 needs down=0
                     {"sentence": 0, "accent": 2, "down": 9},     # beyond mora count
                     {"sentence": 0, "accent": 2, "down": -1},
                     {"sentence": 0, "accent": 9, "down": 0}):
            with self.subTest(args=args):
                with self.assertRaises(Aiv2Error):
                    project._op_accent_down(b, args)

    def test_bound_changes_raw_marker_only(self):
        b = copy.deepcopy(self.base)
        before = copy.deepcopy(b)
        r = project._op_bound(b, {"sentence": 0, "accent": 0, "value": "$1"})
        self.assertEqual(r["bound"], ["|0", "$1"])
        self.assertTrue(r["raw_only"])
        self.assertEqual(b["sentences"][0]["accents"][0]["bound"], "$1")
        self.assertEqual(b["sentences"][0]["timeline"], before["sentences"][0]["timeline"])
        self.assertEqual(b["sentences"][0]["controls"], before["sentences"][0]["controls"])
        r = project._op_bound(b, {"sentence": 0, "accent": 0, "bound": "/1"})
        self.assertEqual(r["bound"], ["$1", "/1"])
        for bad in ("", "$", "1", "bad", "$3", "/9", "|10", None):
            with self.subTest(bad=bad):
                with self.assertRaises(Aiv2Error):
                    project._op_bound(b, {"sentence": 0, "accent": 0, "value": bad})
        with self.assertRaises(Aiv2Error):
            project._op_bound(b, {"sentence": 0, "accent": 0})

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

    def test_pause_none_removes_bare_silence_tag(self):
        b = copy.deepcopy(self.base)
        b["sentences"][0].setdefault("controls", []).append(
            {"position": 0, "tags": ["SILENCE msec=700"]})
        project._op_pause(b, {"sentence": 0, "at": "start", "kind": "none"})
        self.assertFalse(any("SILENCE" in t for c in b["sentences"][0]["controls"]
                             for t in c.get("tags", [])))

    def test_null_controls_and_tags_are_normalized(self):
        b = copy.deepcopy(self.base)
        b["sentences"][0]["controls"] = None
        project._op_pause(b, {"sentence": 0, "before_accent": 1, "kind": "short"})
        self.assertIsInstance(b["sentences"][0]["controls"], list)
        b["sentences"][0]["controls"] = None
        project._op_pause(b, {"sentence": 0, "at": "start", "kind": "any", "ms": 300})
        self.assertTrue(any("SILENCE" in t for c in b["sentences"][0]["controls"]
                            for t in c.get("tags", [])))
        b = copy.deepcopy(self.base)
        b["sentences"][0]["controls"] = [{"position": 3, "tags": None}]
        project._op_phrase_param(minimal_block(), b, {"sentence": 0, "accent": 1, "speed": 1.2})
        self.assertIsInstance(b["sentences"][0]["controls"][0]["tags"], list)
        self.assertIn("(RATE absspeed=1.2)", control_at(b, 3)["tags"])

    def test_invalid_targets(self):
        b = copy.deepcopy(self.base)
        with self.assertRaises(Aiv2Error):
            project._op_pause(b, {"sentence": 0, "before_accent": 0, "kind": "short"})
        with self.assertRaises(Aiv2Error):
            project._op_pause(b, {"sentence": 0, "before_accent": 1, "kind": "any", "ms": 79})
        with self.assertRaises(Aiv2Error):
            project._op_pause(b, {"sentence": 0, "before_accent": 1, "kind": "any", "ms": 500.5})
        with self.assertRaises(Aiv2Error):
            project._op_pause(b, {"sentence": 0, "at": "start", "kind": "any", "ms": 500.5})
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

    def test_param_syncs_editor_start_controls(self):
        # Editor-saved bodies carry RATE/VOLUME/... tags at position 0 that
        # override TalkerConfig. Changing only tuning.slider used to leave the
        # rendered audio unchanged; the tag must move with the slider.
        block = minimal_block()
        body = copy.deepcopy(self.base)
        r = project._op_param(block, body, {"speed": 1.5, "pitch": 1.05})
        self.assertTrue(r["synced_controls"])
        tags = control_at(body, 0)["tags"]
        self.assertIn("(RATE absspeed=1.5)", tags)
        self.assertIn("(PITCH abslevel=1.05)", tags)
        self.assertIn("(VOLUME abslevel=1.0)", tags)      # untouched
        self.assertEqual(block["tuning"]["slider"]["speed"], 1.5)

    def test_param_does_not_add_controls_to_compiled_body(self):
        block = minimal_block(speed=1.0)
        body = copy.deepcopy(self.base)
        body["sentences"][0]["controls"] = []
        r = project._op_param(block, body, {"speed": 1.2})
        self.assertFalse(r["synced_controls"])
        self.assertEqual(body["sentences"][0]["controls"], [])

    def test_phrase_param_scopes_speed_to_one_accent_phrase(self):
        block = minimal_block()
        body = copy.deepcopy(self.base)
        r = project._op_phrase_param(block, body, {"sentence": 0, "accent": 1, "speed": 1.4})
        self.assertEqual(r["position"], 3)
        self.assertEqual(control_at(body, 3)["tags"], ["(RATE absspeed=1.4)"])
        self.assertEqual(control_at(body, 5)["tags"], ["(RATE absspeed=0.99)"])
        self.assertEqual(control_at(body, 0)["tags"][1], "(RATE absspeed=0.99)")

    def test_phrase_param_keeps_silence_tag(self):
        block = minimal_block()
        body = copy.deepcopy(self.any)     # controls at pos 3 already hold SILENCE
        project._op_phrase_param(block, body, {"sentence": 0, "accent": 1, "speed": 1.2})
        tags = control_at(body, 3)["tags"]
        self.assertIn("(SILENCE msec=80500)", tags)
        self.assertIn("(RATE absspeed=1.2)", tags)

    def test_phrase_param_styles_merge_and_restore(self):
        block = minimal_block()
        body = copy.deepcopy(self.base)
        project._op_phrase_param(block, body, {"sentence": 0, "accent": 1, "styles": {"J": 0.3}})
        self.assertIn('(STYLE color="J:0.30,A:0.00,S:0.00,C:0.00")', control_at(body, 3)["tags"])
        self.assertIn('(STYLE color="J:0.00,A:0.00,S:0.00,C:0.00")', control_at(body, 5)["tags"])

    def test_phrase_param_restores_at_next_sentence(self):
        block = minimal_block()
        s1 = copy.deepcopy(self.base["sentences"][0])
        s2 = copy.deepcopy(self.base["sentences"][0])
        s2["controls"] = []               # like editor-saved multi-sentence bodies
        body = {"sentences": [s1, s2]}
        r = project._op_phrase_param(block, body, {"sentence": 0, "accent": 2, "speed": 1.3})
        self.assertEqual(r["position"], 5)
        restore = [x for x in r["restored_at"] if x["sentence"] == 1]
        self.assertEqual(restore, [{"sentence": 1, "position": 0, "tag": "(RATE absspeed=0.99)"}])
        self.assertEqual(control_at(body, 0, 1)["tags"], ["(RATE absspeed=0.99)"])

    def test_phrase_param_keeps_explicit_control_in_intermediate_sentence(self):
        block = minimal_block()
        s0 = copy.deepcopy(self.base["sentences"][0])
        s1 = copy.deepcopy(self.base["sentences"][0])
        s1["accents"] = []
        s1["timeline"] = [{"type": "pause", "pause": "eos"}]
        s1["controls"] = [{"position": 0, "tags": ["(RATE absspeed=1.8)"]}]
        s2 = copy.deepcopy(self.base["sentences"][0])
        s2["controls"] = []
        body = {"sentences": [s0, s1, s2]}
        r = project._op_phrase_param(block, body, {"sentence": 0, "accent": 2, "speed": 1.3})
        self.assertEqual(r["restored_at"], [])
        self.assertEqual(s1["controls"], [{"position": 0, "tags": ["(RATE absspeed=1.8)"]}])
        self.assertFalse(any("RATE" in t for c in s2["controls"] for t in c.get("tags", [])))

    def test_sequential_phrase_params_restore_correctly(self):
        block = minimal_block()
        body = copy.deepcopy(self.base)
        project._op_phrase_param(block, body, {"sentence": 0, "accent": 0, "speed": 1.3})
        project._op_phrase_param(block, body, {"sentence": 0, "accent": 1, "speed": 1.2})
        self.assertIn("(RATE absspeed=1.3)", control_at(body, 0)["tags"])
        self.assertIn("(RATE absspeed=1.2)", control_at(body, 3)["tags"])
        # After phrase 1, restore the value phrase 1 actually had (0.99), not 1.3.
        self.assertIn("(RATE absspeed=0.99)", control_at(body, 5)["tags"])

    def test_phrase_param_invalid(self):
        block = minimal_block()
        body = copy.deepcopy(self.base)
        with self.assertRaises(Aiv2Error):
            project._op_phrase_param(block, body, {"sentence": 0, "accent": 9, "speed": 1.2})
        with self.assertRaises(Aiv2Error):
            project._op_phrase_param(block, body, {"sentence": 0, "accent": 1})
        with self.assertRaises(Aiv2Error):
            project._op_phrase_param(block, body, {"sentence": 0, "accent": 1, "styles": {}})
        with self.assertRaises(Aiv2Error):
            project._op_phrase_param(block, body, {"sentence": 0, "accent": 1, "speed": "fast"})
        with self.assertRaises(Aiv2Error):
            project._op_phrase_param(block, body, {"sentence": 0, "accent": 1, "styles": {"Z": 0.5}})
        with self.assertRaises(Aiv2Error):
            project._op_phrase_param(block, body, {"sentence": 0, "accent": 1, "styles": {"J": 1.5}})

    def test_phrase_param_requires_explicit_accent(self):
        with self.assertRaises(Aiv2Error):
            project._op_phrase_param(minimal_block(), copy.deepcopy(self.base),
                                     {"sentence": 0, "speed": 1.2})

    def test_phrase_param_empty_styles_ignored_with_other_params(self):
        body = copy.deepcopy(self.base)
        r = project._op_phrase_param(minimal_block(), body,
                                     {"sentence": 0, "accent": 1, "speed": 1.4, "styles": {}})
        self.assertNotIn("styles", r["changed"])
        self.assertEqual(control_at(body, 3)["tags"], ["(RATE absspeed=1.4)"])

    def test_param_after_phrase_rebases_restore_tags(self):
        # High-severity audit regression: changing the block baseline after a
        # phrase override must move restore tags to the new baseline, not leave
        # them at the old value.
        block = minimal_block()
        body = copy.deepcopy(self.base)
        project._op_phrase_param(block, body, {"sentence": 0, "accent": 1, "speed": 1.4})
        r = project._op_param(block, body, {"speed": 1.5})
        self.assertTrue(r["synced_controls"])
        self.assertIn("(RATE absspeed=1.5)", control_at(body, 0)["tags"])
        self.assertIn("(RATE absspeed=1.4)", control_at(body, 3)["tags"])
        self.assertIn("(RATE absspeed=1.5)", control_at(body, 5)["tags"])

    def test_param_after_phrase_keeps_accent0_override(self):
        block = minimal_block()
        body = copy.deepcopy(self.base)
        body["sentences"][0]["controls"] = []
        project._op_phrase_param(block, body, {"sentence": 0, "accent": 0, "speed": 1.3})
        project._op_param(block, body, {"speed": 1.5})
        self.assertIn("(RATE absspeed=1.3)", control_at(body, 0)["tags"])
        self.assertIn("(RATE absspeed=1.5)", control_at(body, 3)["tags"])
        # the restore at pos 3 persists; no redundant tag at pos 5
        self.assertIsNone(control_at(body, 5))

    def test_param_after_phrase_rebases_styles_per_component(self):
        block = minimal_block()
        body = copy.deepcopy(self.base)
        project._op_phrase_param(block, body, {"sentence": 0, "accent": 1, "styles": {"J": 0.3}})
        project._op_param(block, body, {"styles": {"J": 0.5}})
        pos0 = " ".join(control_at(body, 0)["tags"])
        pos3 = " ".join(control_at(body, 3)["tags"])
        pos5 = " ".join(control_at(body, 5)["tags"])
        self.assertIn("J:0.50", pos0)
        self.assertIn("J:0.30", pos3)      # local override preserved
        self.assertIn("A:0.00", pos3)      # untouched component still complete
        self.assertIn("J:0.50", pos5)

    def test_phrase_param_uses_character_defaults_when_slider_lacks_keys(self):
        character = {"defaults": {"volume": 1.0, "speed": 0.99, "pitch": 1.0, "emph": 1.0,
                                  "styles": {"J": 0.0, "A": 0.0, "S": 0.0, "C": 0.0}}}
        block = {"tuning": {"slider": {"volume": 1.0, "pitch": 1.0, "emph": 1.0}}}
        body = copy.deepcopy(self.base)
        body["sentences"][0]["controls"] = []
        project._op_phrase_param(block, body, {"sentence": 0, "accent": 1, "speed": 1.4}, character)
        self.assertIn("(RATE absspeed=1.4)", control_at(body, 3)["tags"])
        self.assertIn("(RATE absspeed=0.99)", control_at(body, 5)["tags"])
        # styles missing from slider: the STYLE tag must still carry all J/A/S/C
        project._op_phrase_param(block, body, {"sentence": 0, "accent": 1, "styles": {"J": 0.3}}, character)
        pos3 = " ".join(control_at(body, 3)["tags"])
        pos5 = " ".join(control_at(body, 5)["tags"])
        for sid in "JASC":
            self.assertIn(f"{sid}:", pos3)
            self.assertIn(f"{sid}:", pos5)
        self.assertIn("J:0.30", pos3)
        self.assertIn("J:0.00", pos5)

    def test_phrase_param_restores_complete_style_from_incomplete_tag(self):
        block = minimal_block()
        body = copy.deepcopy(self.base)
        tags = control_at(body, 0)["tags"]
        for i, tag in enumerate(tags):
            if "(STYLE" in tag:
                tags[i] = '(STYLE color="J:0.30")'      # legacy incomplete tag
        project._op_phrase_param(block, body, {"sentence": 0, "accent": 1, "styles": {"A": 0.4}})
        pos5 = " ".join(control_at(body, 5)["tags"])
        for sid in "JASC":
            self.assertIn(f"{sid}:", pos5)
        self.assertIn("J:0.30", pos5)
        self.assertIn("A:0.00", pos5)

    def test_param_accepts_bare_float_style_entry(self):
        block = minimal_block()
        block["tuning"]["slider"]["styles"]["J"] = 0.4
        body = copy.deepcopy(self.base)
        r = project._op_param(block, body, {"styles": {"J": 0.5}})
        self.assertEqual(r["changed"]["styles"]["J"], [0.4, 0.5])
        self.assertEqual(block["tuning"]["slider"]["styles"]["J"]["value"], 0.5)

    def test_replace_block_content_does_not_keep_stale_cfr(self):
        old = {"characterForReconstruction": {"voice": "Aoi_48", "voiceEffects": {"x": 1}},
               "text": "x"}
        built = {"character": "茜", "text": "x",
                 "characterForReconstruction": {"voice": "Akane_48", "voiceEffects": {"x": 2}}}
        project._replace_block_content(old, built, keep_text_meta=True)
        self.assertEqual(old["characterForReconstruction"]["voice"], "Akane_48")

    def test_param_rejects_bad_types_and_styles(self):
        for bad in ({"speed": "fast"}, {"speed": None}, {"speed": True},
                    {"speed": 1e6}, {"styles": {"Z": 0.5}}, {"styles": {"J": 1.5}},
                    {"styles": {}}):
            with self.subTest(bad=bad):
                with self.assertRaises(Aiv2Error):
                    project._op_param(minimal_block(), copy.deepcopy(self.base), bad)

    def test_resolved_params_rejects_bool_and_non_numeric(self):
        ch = {"name": "dummy", "voice": "dummy", "alias": "dummy",
              "defaults": {"volume": 1.0, "speed": 1.0, "pitch": 1.0,
                           "emph": 1.0, "styles": {"J": 0.0}}}
        for kw in ({"speed": "fast"}, {"volume": []}, {"speed": True},
                   {"styles": {"J": True}}, {"styles": {"J": []}}):
            with self.subTest(kw=kw):
                with self.assertRaises(Aiv2Error) as cm:
                    project._resolved_params(ch, **kw)
                self.assertEqual(cm.exception.code, "E_PARAM")
        self.assertEqual(project._resolved_params(ch, speed="1.2")["speed"], 1.2)

    def test_apply_ops_is_transactional_on_failure(self):
        class FakeSession:
            def decode_imkana(self, wrapper):
                return copy.deepcopy(wrapper["body"])

            def make_wrapper(self, body, encryption, header=None):
                return {"header": {"contentType": "imkana", "version": [1, 0, 0],
                                   "encryption": encryption},
                        "body": copy.deepcopy(body)}

        wrapper = {"header": {"contentType": "imkana", "version": [1, 0, 0], "encryption": "plain"},
                   "body": copy.deepcopy(self.base)}
        block = minimal_block()
        block.update({"engine": "AITalk", "character": "dummy", "text": "x",
                      "imkana": json.dumps(wrapper), "characterForReconstruction": {}})
        doc = {"version": "3.1", "textblocks": [block]}
        snapshot = copy.deepcopy(doc)
        with self.assertRaises(Aiv2Error):
            project.apply_ops(doc, FakeSession(), [
                {"op": "accent", "block": 0, "sentence": 0, "accent": 0, "up": 2},
                {"op": "accent", "block": 0, "sentence": 0, "accent": 99, "up": 1},
            ])
        self.assertEqual(doc, snapshot)


class _FakeSession:
    def decode_imkana(self, wrapper):
        return copy.deepcopy(wrapper["body"])

    def make_wrapper(self, body, encryption, header=None):
        h = dict(header or {"contentType": "imkana", "version": [1, 0, 0]})
        h["encryption"] = encryption
        return {"header": h, "body": copy.deepcopy(body)}


class NewOpTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.base = fixture("decoded_02.json")
        cls.short = fixture("decoded_07.json")

    def _doc(self, texts):
        blocks = []
        for text in texts:
            wrapper = {"header": {"contentType": "imkana", "version": [1, 0, 0],
                                  "encryption": "plain"},
                       "body": copy.deepcopy(self.base)}
            blocks.append({"engine": "AITalk", "character": "dummy", "text": text,
                           "imkana": json.dumps(wrapper), "tuning": {},
                           "characterForReconstruction": {"voice": "dummy"}})
        return {"version": "3.1", "textblocks": blocks}

    def test_ending_maps_codes_and_summary(self):
        body = copy.deepcopy(self.base)
        r = project._op_ending(body, {"sentence": 0, "type": "question"})
        self.assertEqual(body["sentences"][0]["eos"], "R")
        self.assertEqual(r["eos"], ["H", "R"])
        self.assertEqual(r["ending"], "question")
        project._op_ending(body, {"sentence": 0, "type": "assertion"})
        self.assertEqual(body["sentences"][0]["eos"], "A")
        summ = project.summarize_body(body)["sentences"][0]
        self.assertEqual(summ["ending"], "assertion")
        with self.assertRaises(Aiv2Error):
            project._op_ending(body, {"sentence": 0, "type": "shout"})

    def test_edge_pause_roundtrip(self):
        body = copy.deepcopy(self.base)
        r = project._op_pause(body, {"sentence": 0, "at": "start", "kind": "any", "ms": 500})
        self.assertEqual(r["position"], 0)
        self.assertIn("(SILENCE msec=500)", control_at(body, 0)["tags"])
        # existing tags at position 0 stay
        self.assertIn("(VOLUME abslevel=1.0)", control_at(body, 0)["tags"])
        r = project._op_pause(body, {"sentence": 0, "at": "end", "kind": "any", "ms": 700})
        self.assertEqual(r["position"], len(body["sentences"][0]["timeline"]) - 2)
        summ = project.summarize_body(body)["sentences"][0]
        self.assertEqual(summ["start_pause_ms"], 500)
        self.assertEqual(summ["end_pause_ms"], 700)
        project._op_pause(body, {"sentence": 0, "at": "start", "kind": "none"})
        self.assertNotIn("(SILENCE msec=500)", control_at(body, 0)["tags"])
        self.assertEqual(project.summarize_body(body)["sentences"][0]["start_pause_ms"], None)
        with self.assertRaises(Aiv2Error):
            project._op_pause(body, {"sentence": 0, "at": "start", "kind": "short"})
        with self.assertRaises(Aiv2Error):
            project._op_pause(body, {"sentence": 0, "at": "end", "kind": "any", "ms": 79})
        with self.assertRaises(Aiv2Error):
            project._op_pause(body, {"sentence": 0, "at": "start", "before_accent": 1,
                                     "kind": "any", "ms": 500})

    def test_mora_edit_and_validation(self):
        body = copy.deepcopy(self.base)
        r = project._op_mora(body, {"sentence": 0, "index": 0,
                                    "mora": "ギョ", "devoice": "voiced"})
        item = body["sentences"][0]["timeline"][0]
        self.assertEqual(item["mora"], "ギョ")
        self.assertEqual(item["devoice"], "V")
        self.assertEqual(r["changed"]["mora"], ["キョ", "ギョ"])
        self.assertEqual(r["changed"]["devoice"], ["auto", "V"])
        project._op_mora(body, {"sentence": 0, "index": 0, "devoice": "unvoiced"})
        self.assertEqual(item["devoice"], "D")
        with self.assertRaises(Aiv2Error):
            project._op_mora(body, {"sentence": 0, "index": 0, "mora": "abc"})
        with self.assertRaises(Aiv2Error):
            project._op_mora(body, {"sentence": 0, "index": 0, "devoice": "none"})
        with self.assertRaises(Aiv2Error):
            project._op_mora(body, {"sentence": 0, "index": 11, "mora": "ワ"})
        with self.assertRaises(Aiv2Error):
            project._op_mora(body, {"sentence": 0, "index": 0})

    def test_accent_split_moves_bound_and_clamps_up(self):
        body = copy.deepcopy(self.base)
        r = project._op_accent_split(body, {"sentence": 0, "accent": 0, "at": 2})
        accs = body["sentences"][0]["accents"]
        self.assertEqual(len(accs), 4)
        self.assertEqual(accs[0], {"begin": 0, "accentUp": 2, "accentDown": 0, "bound": "|0"})
        self.assertEqual(accs[1], {"begin": 2, "accentUp": 0, "accentDown": 0, "bound": "|0"})
        self.assertEqual(accs[2]["begin"], 3)
        self.assertTrue(r["clamped_up"])
        # a trailing pause moves to the new second half
        body = copy.deepcopy(self.short)
        project._op_accent_split(body, {"sentence": 0, "accent": 0, "at": 2})
        accs = body["sentences"][0]["accents"]
        self.assertEqual(accs[0]["bound"], "|0")
        self.assertEqual(accs[1]["bound"], "$1")
        self.assertEqual(accs[1]["begin"], 2)
        with self.assertRaises(Aiv2Error):
            project._op_accent_split(copy.deepcopy(self.base),
                                     {"sentence": 0, "accent": 0, "at": 0})
        with self.assertRaises(Aiv2Error):
            project._op_accent_split(copy.deepcopy(self.base),
                                     {"sentence": 0, "accent": 0, "at": 3})

    def test_accent_split_clamps_down_to_first_part(self):
        body = copy.deepcopy(self.base)
        body["sentences"][0]["accents"][0]["accentDown"] = 3
        r = project._op_accent_split(body, {"sentence": 0, "accent": 0, "at": 2})
        acc = body["sentences"][0]["accents"][0]
        self.assertEqual(acc["accentUp"], 2)
        self.assertEqual(acc["accentDown"], 2)
        self.assertEqual(r["accentDown"], [3, 2])
        self.assertTrue(r["clamped_down"])

    def test_accent_merge_and_refuse_pause(self):
        body = copy.deepcopy(self.base)
        r = project._op_accent_merge(body, {"sentence": 0, "accent": 1})
        accs = body["sentences"][0]["accents"]
        self.assertEqual(len(accs), 2)
        self.assertEqual(accs[1]["begin"], 3)
        self.assertEqual(accs[1]["bound"], "|0")
        self.assertEqual(r["bound"], "|0")
        with self.assertRaises(Aiv2Error):
            project._op_accent_merge(copy.deepcopy(self.short),
                                     {"sentence": 0, "accent": 0})
        with self.assertRaises(Aiv2Error):
            project._op_accent_merge(copy.deepcopy(self.base),
                                     {"sentence": 0, "accent": 2})

    def test_block_structural_ops(self):
        doc = self._doc(["a", "b", "c"])
        res = project.apply_ops(doc, _FakeSession(), [
            {"op": "block_duplicate", "block": 0, "at": 1},
            {"op": "block_remove", "block": 3},
            {"op": "block_move", "block": 0, "to": 2},
        ])
        self.assertEqual([b["text"] for b in doc["textblocks"]], ["a", "b", "a"])
        self.assertEqual(len(res["applied"]), 3)
        self.assertEqual(res["touched_blocks"], [0])
        with self.assertRaises(Aiv2Error):
            project.apply_ops(self._doc(["only"]), _FakeSession(),
                              [{"op": "block_remove", "block": 0}])
        with self.assertRaises(Aiv2Error):
            project.apply_ops(self._doc(["a"]), _FakeSession(),
                              [{"op": "block_move", "block": 0, "to": 1}])

    def test_block_add_uses_engine_and_language(self):
        doc = self._doc(["a"])
        fake_ch = {"name": "dummy", "voice": "dummy", "alias": "dummy",
                   "defaults": {"volume": 1.0, "speed": 1.0, "pitch": 1.0,
                                "emph": 1.0, "styles": {}}}
        built = {"engine": "AITalk", "character": "dummy", "text": "追加",
                 "language": "kansai",
                 "imkana": json.dumps({"header": {"contentType": "imkana",
                                                  "version": [1, 0, 0],
                                                  "encryption": "plain"},
                                       "body": {"sentences": []}}),
                 "tuning": {}, "characterForReconstruction": {}}
        with mock.patch.object(project, "load_characters", return_value=[fake_ch]), \
                mock.patch.object(project, "build_block", return_value=built) as mb:
            res = project.apply_ops(doc, _FakeSession(), [
                {"op": "block_add", "text": "追加", "voice": "dummy",
                 "language": "kansai", "at": 0, "speed": 1.1},
            ])
        self.assertEqual([b["text"] for b in doc["textblocks"]], ["追加", "a"])
        self.assertEqual(doc["textblocks"][0]["language"], "kansai")
        self.assertEqual(res["touched_blocks"], [0])
        self.assertEqual(mb.call_args.kwargs["language"], "kansai")
        self.assertEqual(mb.call_args.kwargs["speed"], 1.1)
        with self.assertRaises(Aiv2Error):
            project.apply_ops(doc, _FakeSession(),
                              [{"op": "block_add", "text": "x", "voice": "dummy",
                                "language": "english"}])

    def test_block_add_into_empty_project_is_saved(self):
        doc = {"version": "3.1", "textblocks": []}
        fake_ch = {"name": "dummy", "voice": "dummy", "alias": "dummy",
                   "defaults": {"volume": 1.0, "speed": 1.0, "pitch": 1.0,
                                "emph": 1.0, "styles": {}}}
        built = {"engine": "AITalk", "character": "dummy", "text": "追加",
                 "imkana": json.dumps({"header": {"contentType": "imkana",
                                                  "version": [1, 0, 0],
                                                  "encryption": "plain"},
                                       "body": {"sentences": []}}),
                 "tuning": {}, "characterForReconstruction": {}}
        with mock.patch.object(project, "load_characters", return_value=[fake_ch]), \
                mock.patch.object(project, "build_block", return_value=built):
            res = project.apply_ops(doc, _FakeSession(), [
                {"op": "block_add", "text": "追加", "voice": "dummy"},
            ])
        self.assertEqual(len(doc["textblocks"]), 1)
        self.assertEqual(doc["textblocks"][0]["text"], "追加")
        self.assertEqual(res["touched_blocks"], [0])

    def _multi_sentence_doc(self):
        sent = copy.deepcopy(self.base["sentences"][0])
        body = {"metadata": {"dialect": "unknown"},
                "sentences": [copy.deepcopy(sent), copy.deepcopy(sent)]}
        wrapper = {"header": {"contentType": "imkana", "version": [1, 0, 0],
                              "encryption": "plain"}, "body": body}
        tuning = minimal_block()["tuning"]
        tuning["diffDetail"] = {"sentenceList": [{"n": 1}, {"n": 2}]}
        block = {"engine": "AITalk", "character": "dummy",
                 "language": "standard", "text": "きょうはいい。きょうはいい。",
                 "imkana": json.dumps(wrapper, ensure_ascii=False),
                 "tuning": tuning,
                 "characterForReconstruction": {"voice": "dummy"}}
        return {"version": "3.1", "textblocks": [block]}

    def test_block_split_preserves_sentences_tuning_and_language(self):
        doc = self._multi_sentence_doc()
        res = project.apply_ops(doc, _FakeSession(), [{"op": "block_split", "block": 0}])
        self.assertEqual(len(doc["textblocks"]), 2)
        self.assertEqual([b["text"] for b in doc["textblocks"]],
                         ["きょうはいい。", "きょうはいい。"])
        self.assertEqual(res["touched_blocks"], [0, 1])
        for i, block in enumerate(doc["textblocks"]):
            self.assertEqual(block["language"], "standard")
            wrapper = project.project_imkana_wrapper(block)
            self.assertEqual(len(wrapper["body"]["sentences"]), 1)
            self.assertEqual(wrapper["body"]["sentences"][0]["accents"],
                             self.base["sentences"][0]["accents"])
            self.assertEqual(block["tuning"]["diffDetail"]["sentenceList"],
                             [{"n": i + 1}])
            self.assertEqual(block["tuning"]["slider"],
                             self._multi_sentence_doc()["textblocks"][0]["tuning"]["slider"])

    def test_block_merge_roundtrip_and_reject_mismatch(self):
        doc = self._multi_sentence_doc()
        project.apply_ops(doc, _FakeSession(), [{"op": "block_split", "block": 0}])
        res = project.apply_ops(doc, _FakeSession(), [{"op": "block_merge", "block": 0}])
        self.assertEqual(len(doc["textblocks"]), 1)
        block = doc["textblocks"][0]
        self.assertEqual(block["text"], "きょうはいい。きょうはいい。")
        self.assertEqual(len(project.project_imkana_wrapper(block)["body"]["sentences"]), 2)
        self.assertEqual(block["tuning"]["diffDetail"]["sentenceList"],
                         [{"n": 1}, {"n": 2}])
        self.assertEqual(res["applied"][0]["type"], "block_merge")
        bad = copy.deepcopy(doc)
        bad["textblocks"][0]["tuning"]["slider"]["speed"] = 1.2
        project.apply_ops(bad, _FakeSession(), [{"op": "block_split", "block": 0}])
        bad["textblocks"][1]["tuning"]["slider"]["speed"] = 1.1
        with self.assertRaises(Aiv2Error):
            project.apply_ops(bad, _FakeSession(), [{"op": "block_merge", "block": 0}])
        bad = self._multi_sentence_doc()
        bad["textblocks"][0]["text"] = "きょうはいい"
        with self.assertRaises(Aiv2Error):
            project.apply_ops(bad, _FakeSession(), [{"op": "block_split", "block": 0}])

    def test_block_merge_rejects_reassigned_closing_quote(self):
        doc = self._multi_sentence_doc()
        project.apply_ops(doc, _FakeSession(), [{"op": "block_split", "block": 0}])
        doc["textblocks"][0]["text"] = "こんにちは。"
        doc["textblocks"][1]["text"] = "」と言った。"
        with self.assertRaises(Aiv2Error):
            project.apply_ops(doc, _FakeSession(), [{"op": "block_merge", "block": 0}])

    def test_block_merge_requires_equal_unknown_fields(self):
        doc = self._multi_sentence_doc()
        project.apply_ops(doc, _FakeSession(), [{"op": "block_split", "block": 0}])
        doc["textblocks"][1]["note"] = "right only"
        with self.assertRaises(Aiv2Error):
            project.apply_ops(doc, _FakeSession(), [{"op": "block_merge", "block": 0}])
        doc["textblocks"][0]["note"] = "same"
        doc["textblocks"][1]["note"] = "same"
        project.apply_ops(doc, _FakeSession(), [{"op": "block_merge", "block": 0}])
        self.assertEqual(doc["textblocks"][0]["note"], "same")

    def test_block_split_merge_and_duplicate_respect_encoding(self):
        doc = self._multi_sentence_doc()
        project.apply_ops(doc, _FakeSession(), [{"op": "block_split", "block": 0}],
                          encoding="basic")
        for block in doc["textblocks"]:
            self.assertEqual(project.project_imkana_wrapper(block)["header"]["encryption"], "basic")
        project.apply_ops(doc, _FakeSession(), [{"op": "block_merge", "block": 0}],
                          encoding="plain")
        wrapper = project.project_imkana_wrapper(doc["textblocks"][0])
        self.assertEqual(wrapper["header"]["encryption"], "plain")
        self.assertEqual(len(wrapper["body"]["sentences"]), 2)
        doc = self._multi_sentence_doc()
        project.apply_ops(doc, _FakeSession(), [{"op": "block_duplicate", "block": 0}],
                          encoding="basic")
        self.assertEqual(
            project.project_imkana_wrapper(doc["textblocks"][0])["header"]["encryption"], "plain")
        self.assertEqual(
            project.project_imkana_wrapper(doc["textblocks"][1])["header"]["encryption"], "basic")

    def test_block_split_merge_tolerates_empty_detail_containers(self):
        for detail in ({}, {"sentenceList": []}):
            with self.subTest(detail=detail):
                doc = self._multi_sentence_doc()
                doc["textblocks"][0]["tuning"]["diffDetail"] = copy.deepcopy(detail)
                project.apply_ops(doc, _FakeSession(), [{"op": "block_split", "block": 0}])
                self.assertEqual(len(doc["textblocks"]), 2)
                project.apply_ops(doc, _FakeSession(), [{"op": "block_merge", "block": 0}])
                self.assertEqual(len(doc["textblocks"]), 1)
                self.assertEqual(doc["textblocks"][0]["tuning"]["diffDetail"], detail)

    def test_block_split_merge_keeps_newline_boundary(self):
        doc = self._multi_sentence_doc()
        doc["textblocks"][0]["text"] = "こんにちは\nさようなら"
        project.apply_ops(doc, _FakeSession(), [{"op": "block_split", "block": 0}])
        self.assertEqual([b["text"] for b in doc["textblocks"]],
                         ["こんにちは\n", "さようなら"])
        project.apply_ops(doc, _FakeSession(), [{"op": "block_merge", "block": 0}])
        self.assertEqual(doc["textblocks"][0]["text"], "こんにちは\nさようなら")

    def test_mixed_edit_and_block_remove_flushes_correct_block(self):
        doc = self._doc(["a", "b"])
        res = project.apply_ops(doc, _FakeSession(), [
            {"op": "ending", "block": 0, "sentence": 0, "type": "question"},
            {"op": "block_remove", "block": 0},
            {"op": "ending", "block": 0, "sentence": 0, "type": "assertion"},
        ])
        self.assertEqual([b["text"] for b in doc["textblocks"]], ["b"])
        body = json.loads(doc["textblocks"][0]["imkana"])["body"]
        self.assertEqual(body["sentences"][0]["eos"], "A")
        self.assertEqual(res["touched_blocks"], [0])


if __name__ == "__main__":
    unittest.main()
