# -*- coding: utf-8 -*-
"""Offline tests for the word dictionary (user.wdic) module and CLI."""
import contextlib
import copy
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from aiv2 import Aiv2Error, cli, dictionary  # noqa: E402


SAMPLE = "#\n名詞-一般;東京;2;トウキョウ;1-4:*\n# note\n"


def run_main(argv):
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = cli.main(argv)
    return rc, json.loads(buf.getvalue())


class DictionaryTests(unittest.TestCase):
    def test_parse_list_preserves_raw_lines(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "user.wdic"
            p.write_text(SAMPLE, encoding="utf-8")
            dic = dictionary.WordDic.load(p)
            self.assertEqual(dic.lines, ["#", "名詞-一般;東京;2;トウキョウ;1-4:*", "# note"])
            entries = dic.entries()
            self.assertEqual(len(entries), 1)
            e = entries[0]
            self.assertEqual((e.pos, e.surface, e.priority, e.reading, e.accent),
                             ("名詞-一般", "東京", 2, "トウキョウ", "1-4:*"))
            self.assertEqual(e.line_no, 2)

    def test_add_save_backup_and_reload(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "user.wdic"
            p.write_text(SAMPLE, encoding="utf-8")
            before = p.read_bytes()
            dic = dictionary.WordDic.load(p)
            e = dictionary.make_entry(pos="名詞-固有名詞-地域-一般", surface="大阪",
                                      priority=1, reading="オオサカ", accent="1-4:*")
            r = dic.add(e)
            self.assertEqual(r["action"], "added")
            backup = dic.save()
            self.assertIsNotNone(backup)
            self.assertEqual(backup.read_bytes(), before)
            text = p.read_text(encoding="utf-8")
            self.assertTrue(text.startswith("#\n"))
            self.assertIn("# note\n", text)
            self.assertIn("名詞-固有名詞-地域-一般;大阪;1;オオサカ;1-4:*", text)
            self.assertEqual(len(dictionary.WordDic.load(p).entries()), 2)

    def test_add_duplicate_and_replace(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "user.wdic"
            p.write_text(SAMPLE, encoding="utf-8")
            dic = dictionary.WordDic.load(p)
            e = dictionary.make_entry(pos="名詞-一般", surface="東京",
                                      priority=1, reading="コッチ", accent="1-3:*")
            with self.assertRaises(Aiv2Error):
                dic.add(e)
            r = dic.add(e, replace=True)
            self.assertEqual(r["action"], "replaced")
            backup = dic.save()
            self.assertIsNotNone(backup)
            full = p.read_text(encoding="utf-8")
            self.assertIn("名詞-一般;東京;1;コッチ;1-3:*", full)
            self.assertNotIn("トウキョウ", full)
            self.assertEqual(len(dictionary.WordDic.load(p).entries()), 1)

    def test_replace_refuses_ambiguous_duplicate_entries(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "user.wdic"
            p.write_text("#\n名詞-一般;東京;2;トウキョウ;1-4:*\n"
                         "名詞-一般;東京;3;コウキョウ;1-4:*\n", encoding="utf-8")
            dic = dictionary.WordDic.load(p)
            entry = dictionary.make_entry(pos="名詞-一般", surface="東京",
                                          priority=1, reading="コッチ", accent="1-3:*")
            with self.assertRaises(Aiv2Error):
                dic.add(entry, replace=True)
            self.assertEqual(len(dic.entries()), 2)
            self.assertEqual(dic.lines[1:], [
                "名詞-一般;東京;2;トウキョウ;1-4:*",
                "名詞-一般;東京;3;コウキョウ;1-4:*",
            ])

    def test_remove_requires_pos_when_ambiguous(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "user.wdic"
            p.write_text("#\n名詞-一般;東京;2;トウキョウ;1-4:*\n"
                         "名詞-固有名詞-地域-一般;東京;1;トウキョウ;1-4:*\n",
                         encoding="utf-8")
            dic = dictionary.WordDic.load(p)
            with self.assertRaises(Aiv2Error):
                dic.remove("東京")
            hits = dic.remove("東京", "名詞-一般")
            self.assertEqual(len(hits), 1)
            dic.save()
            self.assertEqual(len(dictionary.WordDic.load(p).entries()), 1)

    def test_validation_errors(self):
        cases = [
            dict(pos="未知", surface="東京", priority=1, reading="トウキョウ", accent="1-4:*"),
            dict(pos="名詞-一般", surface="東京", priority=1, reading="とうきょう", accent="1-4:*"),
            dict(pos="名詞-一般", surface="東京", priority=0, reading="トウキョウ", accent="1-4:*"),
            dict(pos="名詞-一般", surface="東京", priority=1.9, reading="トウキョウ", accent="1-4:*"),
            dict(pos="名詞-一般", surface="東京", priority="x", reading="トウキョウ", accent="1-4:*"),
            dict(pos="名詞-一般", surface="東;京", priority=1, reading="トウキョウ", accent="1-4:*"),
            dict(pos="名詞-一般", surface="東京", priority=1, reading="トウキョウ", accent="bad"),
        ]
        for kw in cases:
            with self.subTest(kw=kw):
                with self.assertRaises(Aiv2Error):
                    dictionary.make_entry(**kw)
        with self.assertRaises(Aiv2Error):
            dictionary.WordDic(pathlib_placeholder(), ["名詞-一般;x;1;ヨミ;1-2:*"])

    def test_unicode_record_separators_are_rejected(self):
        for ch in ("\v", "\f", "\x1c", "\x1d", "\x1e", "\x85", "\u2028", "\u2029"):
            with self.subTest(ch=repr(ch)):
                with self.assertRaises(Aiv2Error):
                    dictionary.make_entry(pos="名詞-一般", surface="東" + ch + "京",
                                          priority=1, reading="トウキョウ", accent="1-4:*")
                with self.assertRaises(Aiv2Error):
                    dictionary.validate_keyword("東" + ch + "京")

    def test_integer_fields_reject_floats_but_accept_digit_strings(self):
        self.assertEqual(dictionary.validate_priority("2"), 2)
        with self.assertRaises(Aiv2Error):
            dictionary.validate_priority(1.9)
        self.assertEqual(
            dictionary.describe_json_entry("symbol", dictionary.make_symbol_entry("♨", "700"))["msec"],
            700)
        with self.assertRaises(Aiv2Error):
            dictionary.make_symbol_entry("♨", 700.9)

    def test_missing_header_and_bad_line(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "user.wdic"
            p.write_text("名詞-一般;東京;2;トウキョウ;1-4:*\n", encoding="utf-8")
            with self.assertRaises(Aiv2Error):
                dictionary.WordDic.load(p)
            p.write_text("#\n名詞-一般;東京;2\n", encoding="utf-8")
            dic = dictionary.WordDic.load(p)
            with self.assertRaises(Aiv2Error):
                dic.entries()

    def test_new_file_and_crlf_bom(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "new.wdic"
            dic = dictionary.WordDic.load(p, create=True)
            dic.add(dictionary.make_entry(pos="記号-一般", surface="♪", priority=1,
                                          reading="オンプ", accent="1-2:*"))
            self.assertIsNone(dic.save())
            self.assertTrue(p.read_bytes().startswith(b"#"))
            p2 = Path(td) / "crlf.wdic"
            p2.write_bytes("\ufeff#\r\n名詞-一般;東京;2;トウキョウ;1-4:*\r\n".encode("utf-8"))
            dic2 = dictionary.WordDic.load(p2)
            dic2.add(dictionary.make_entry(pos="名詞-一般", surface="大阪", priority=1,
                                           reading="オオサカ", accent="1-4:*"))
            dic2.save()
            raw = p2.read_bytes()
            self.assertTrue(raw.startswith(b"\xef\xbb\xbf"))
            self.assertIn(b"\r\n", raw)
            self.assertEqual(len(dictionary.WordDic.load(p2).entries()), 2)

    def test_default_wdic_path_env_override(self):
        with mock.patch.dict("os.environ", {"AIV2_WDIC_FILE": r"C:\tmp\x.wdic"}):
            self.assertEqual(dictionary.default_wdic_path(), Path(r"C:\tmp\x.wdic"))

    def test_cli_dict_roundtrip(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "user.wdic"
            p.write_text("#\n", encoding="utf-8")
            rc, out = run_main(["dict", "add", "--file", str(p),
                                "--surface", "東京", "--reading", "トウキョウ",
                                "--pos", "名詞-一般", "--priority", "2",
                                "--accent", "1-4:*", "--compact"])
            self.assertEqual(rc, 0, out)
            self.assertEqual(out["action"], "added")
            self.assertTrue(Path(out["backup"]).is_file())
            rc, out = run_main(["dict", "list", "--file", str(p)])
            self.assertEqual(rc, 0)
            self.assertEqual(out["count"], 1)
            self.assertEqual(out["entries"][0]["surface"], "東京")
            rc, out = run_main(["dict", "check", "--file", str(p)])
            self.assertEqual(rc, 0)
            self.assertTrue(out["valid"])
            rc, out = run_main(["dict", "remove", "--file", str(p),
                                "--surface", "東京", "--pos", "名詞-一般"])
            self.assertEqual(rc, 0)
            self.assertEqual(len(out["removed"]), 1)
            self.assertEqual(len(dictionary.WordDic.load(p).entries()), 0)
            rc, out = run_main(["dict", "remove", "--file", str(p), "--surface", "東京"])
            self.assertEqual(rc, 2)
            self.assertEqual(out["error"]["code"], "E_DICT")

    def test_cli_dict_add_missing_file_creates(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "new.wdic"
            rc, out = run_main(["dict", "add", "--file", str(p),
                                "--surface", "東京", "--reading", "トウキョウ",
                                "--pos", "名詞-一般", "--priority", "2",
                                "--accent", "1-4:*"])
            self.assertEqual(rc, 0, out)
            self.assertIsNone(out["backup"])
            self.assertTrue(p.is_file())
            self.assertIn("東京", p.read_text(encoding="utf-8"))

    def test_json_dic_symbol_roundtrip_and_backup(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "user.sdic"
            original = '{"contentType":"ekdic","version":[1,0,0]}\n'
            p.write_text(original, encoding="utf-8")
            dic = dictionary.JsonDic.load(p, "symbol")
            self.assertEqual(dic.entries, [])
            entry = dictionary.make_symbol_entry("♨", 700)
            self.assertEqual(dictionary.validate_json_entry("symbol", entry)["msec"], 700)
            self.assertEqual(dic.add(entry)["action"], "added")
            with self.assertRaises(Aiv2Error):
                dic.add(entry)
            backup = dic.save()
            self.assertEqual(backup.read_text(encoding="utf-8"), original)
            text = p.read_text(encoding="utf-8")
            self.assertIn("\n------\n", text)
            self.assertIn('"keyword":"♨"', text)
            self.assertEqual(dictionary.JsonDic.load(p, "symbol").entries[0]["keyword"], "♨")
            self.assertEqual(dic.remove("♨")[0]["keyword"], "♨")
            self.assertEqual(dic.entries, [])

    def test_json_dic_replace_refuses_ambiguous_duplicate_entries(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "user.sdic"
            first = dictionary.make_symbol_entry("♨", 700)
            second = dictionary.make_symbol_entry("♨", 800)
            p.write_text('{"contentType":"ekdic","version":[1,0,0]}\n------\n'
                         + json.dumps(first, ensure_ascii=False) + "\n------\n"
                         + json.dumps(second, ensure_ascii=False) + "\n", encoding="utf-8")
            dic = dictionary.JsonDic.load(p, "symbol")
            with self.assertRaises(Aiv2Error):
                dic.add(dictionary.make_symbol_entry("♨", 900), replace=True)
            self.assertEqual([dictionary.describe_json_entry("symbol", e)["msec"]
                              for e in dic.entries], [700, 800])

    def test_json_dic_phrase_description_and_validation(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "user.pdic"
            wrapper = {
                "header": {"contentType": "imkana", "version": [2, 0, 0], "encryption": "plain"},
                "body": {"metadata": {"dialect": "unknown"}, "sentences": [{
                    "bos": "S", "eos": "F",
                    "timeline": [{"type": "mora", "mora": "ヨロシ"}, {"type": "pause", "pause": "eos"}],
                    "accents": [], "controls": []}]},
            }
            entry = dictionary.make_phrase_entry("よろしく", wrapper)
            dic = dictionary.JsonDic(p, {"contentType": "ekdic", "version": [1, 0, 0]}, [], "phrase")
            dic.add(entry)
            dic.save()
            loaded = dictionary.JsonDic.load(p, "phrase")
            desc = dictionary.validate_json_entry("phrase", loaded.entries[0])
            self.assertEqual(desc["keyword"], "よろしく")
            self.assertEqual(desc["yomi"], "ヨロシ")
            self.assertEqual(desc["sentences"], 1)
            bad = dict(entry, matchmode="any")
        with self.assertRaises(Aiv2Error):
            dictionary.validate_json_entry("phrase", bad)
        bad = copy.deepcopy(entry)
        del bad["replace"]["imkana"]["header"]
        with self.assertRaises(Aiv2Error):
            dictionary.validate_json_entry("phrase", bad)
        bad = copy.deepcopy(entry)
        bad["replace"]["imkana"]["header"]["contentType"] = "other"
        with self.assertRaises(Aiv2Error):
            dictionary.validate_json_entry("phrase", bad)
        bad = copy.deepcopy(entry)
        bad["replace"]["imkana"]["header"]["encryption"] = "gzip"
        with self.assertRaises(Aiv2Error):
            dictionary.validate_json_entry("phrase", bad)
        bad = copy.deepcopy(entry)
        del bad["replace"]["bound"]
        with self.assertRaises(Aiv2Error):
            dictionary.validate_json_entry("phrase", bad)
        bad = copy.deepcopy(entry)
        bad["replace"]["bound"] = "bad"
        with self.assertRaises(Aiv2Error):
            dictionary.validate_json_entry("phrase", bad)

    def test_json_string_wrapper_and_malformed_entry(self):
        with tempfile.TemporaryDirectory() as td:
            header = '{"contentType":"ekdic","version":[1,0,0]}\n'
            p = Path(td) / "user.pdic"
            wrapper = {
                "header": {"contentType": "imkana", "version": [1, 0, 0], "encryption": "plain"},
                "body": {"metadata": {"dialect": "unknown"}, "sentences": [{
                    "bos": "S", "eos": "F",
                    "timeline": [{"type": "mora", "mora": "ヨロシ"},
                                 {"type": "pause", "pause": "eos"}],
                    "accents": [], "controls": []}]},
            }
            entry = dictionary.make_phrase_entry("よろしく", wrapper)
            entry = copy.deepcopy(entry)
            entry["replace"]["imkana"] = json.dumps(entry["replace"]["imkana"], ensure_ascii=False)
            p.write_text(header + "------\n" + json.dumps(entry, ensure_ascii=False) + "\n",
                         encoding="utf-8")
            with mock.patch.object(cli.engine, "EngineSession",
                                   side_effect=AssertionError("plain wrapper needs no engine")):
                rc, out = run_main(["dict", "list", "--kind", "phrase",
                                    "--file", str(p), "--compact"])
            self.assertEqual(rc, 0, out)
            self.assertEqual(out["entries"][0]["yomi"], "ヨロシ")
            p.write_text(header + '------\n{"keyword":"x","replace":"bad"}\n', encoding="utf-8")
            for command in ("list", "check"):
                rc, out = run_main(["dict", command, "--kind", "phrase",
                                    "--file", str(p), "--compact"])
                self.assertEqual(rc, 2)
                self.assertEqual(out["error"]["code"], "E_DICT")

    def test_json_dic_header_and_bad_json(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "bad.sdic"
            p.write_text('{"contentType":"other"}\n', encoding="utf-8")
            with self.assertRaises(Aiv2Error):
                dictionary.JsonDic.load(p, "symbol")
            p.write_text('{"contentType":"ekdic"}\n------\nnot-json\n', encoding="utf-8")
            with self.assertRaises(Aiv2Error):
                dictionary.JsonDic.load(p, "symbol")
            entry = dictionary.make_symbol_entry("♨", 700)
            p.write_text('{"contentType":"ekdic","version":[1,0,0]}\n'
                         + json.dumps(entry, ensure_ascii=False) + "\n", encoding="utf-8")
            with self.assertRaises(Aiv2Error):
                dictionary.JsonDic.load(p, "symbol")
            p.write_text('{"contentType":"ekdic","version":[1,0,0]}\n------\n'
                         + json.dumps(entry, ensure_ascii=False) + "\n", encoding="utf-8")
            self.assertEqual(len(dictionary.JsonDic.load(p, "symbol").entries), 1)

    def test_cli_dict_symbol_kind_roundtrip(self):
        class FakeSession:
            def __enter__(self):
                return self
            def __exit__(self, *exc):
                return False
            def make_wrapper(self, body, encryption="plain"):
                return {"header": {"contentType": "imkana", "version": [1, 0, 0],
                                   "encryption": "plain"}, "body": body}
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "user.sdic"
            p.write_text('{"contentType":"ekdic","version":[1,0,0]}\n', encoding="utf-8")
            with mock.patch.object(cli.engine, "EngineSession", FakeSession):
                rc, out = run_main(["dict", "add", "--kind", "symbol", "--file", str(p),
                                    "--keyword", "♨", "--ms", "700", "--compact"])
            self.assertEqual(rc, 0, out)
            self.assertEqual(out["kind"], "symbol")
            self.assertEqual(out["entry"]["msec"], 700)
            self.assertTrue(out["engine_load_supported"])
            rc, out = run_main(["dict", "list", "--kind", "symbol", "--file", str(p)])
            self.assertEqual(rc, 0)
            self.assertEqual(out["entries"][0]["keyword"], "♨")
            rc, out = run_main(["dict", "check", "--kind", "symbol", "--file", str(p)])
            self.assertEqual(rc, 0)
            self.assertTrue(out["valid"])
            rc, out = run_main(["dict", "remove", "--kind", "symbol", "--file", str(p),
                                "--keyword", "♨"])
            self.assertEqual(rc, 0)
            self.assertEqual(out["count"], 0)

    def test_cli_dict_remove_does_not_save_when_decrypt_fails(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "user.sdic"
            entry = dictionary.make_symbol_entry("♨", 700)
            p.write_text('{"contentType":"ekdic","version":[1,0,0]}\n------\n'
                         + json.dumps(entry, ensure_ascii=False) + "\n", encoding="utf-8")
            before = p.read_bytes()
            with mock.patch.object(cli, "_json_entries",
                                   side_effect=Aiv2Error("E_ENGINE_AUTH", "offline")):
                rc, out = run_main(["dict", "remove", "--kind", "symbol", "--file", str(p),
                                    "--keyword", "♨", "--compact"])
            self.assertEqual(rc, 2)
            self.assertEqual(out["error"]["code"], "E_ENGINE_AUTH")
            self.assertEqual(p.read_bytes(), before)
            self.assertEqual([x.name for x in Path(td).glob("*.bak-*")], [])


def pathlib_placeholder():
    return Path("user.wdic")


if __name__ == "__main__":
    unittest.main()
