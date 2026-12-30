# -*- coding: utf-8 -*-
"""Offline tests for engine-session lifecycle state."""
import sys
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from aiv2 import Aiv2Error  # noqa: E402
from aiv2.engine import EngineSession  # noqa: E402


class EngineSessionTests(unittest.TestCase):
    def test_close_resets_loaded_voice_language_and_dictionary_state(self):
        calls = []

        class FakeLib:
            def unload_user_worddic(self, *args):
                calls.append("unload_word")

            def unload_user_ekeyword(self, *args):
                calls.append("unload_aux")

            def set_sink(self, *args):
                calls.append("set_sink")

            def talker_delete(self, *args):
                calls.append("talker_delete")

            def terminate(self, *args):
                calls.append("terminate")

        session = EngineSession()
        session.L = FakeLib()
        session._opened = True
        session._talker = object()
        session._loaded_voice = {"akane"}
        session._loaded_lang = {"standard"}
        session._voice = "akane"
        session._lang = "standard"
        session._loaded_aux_dicts = {"phrase": "x.pdic"}
        session.close()

        self.assertIsNone(session._talker)
        self.assertIsNone(session._voice)
        self.assertIsNone(session._lang)
        self.assertEqual(session._loaded_voice, set())
        self.assertEqual(session._loaded_lang, set())
        self.assertEqual(session._loaded_aux_dicts, {})
        self.assertIn("talker_delete", calls)
        self.assertIn("terminate", calls)

    def test_open_failure_terminates_initialized_library(self):
        calls = []

        class FakeLib:
            def cfg_init(self, cfg):
                calls.append("cfg_init")
                return 0

            def lib_init(self, cfg):
                calls.append("lib_init")
                return 0

            def terminate(self, cfg):
                calls.append("terminate")
                return 0

        session = EngineSession()
        with mock.patch("aiv2.engine._lib", return_value=FakeLib()), \
                mock.patch("aiv2.engine._find_editor_pid",
                           side_effect=Aiv2Error("E_EDITOR_NOT_RUNNING", "offline")):
            with self.assertRaises(Aiv2Error):
                session.open()
        self.assertEqual(calls, ["cfg_init", "lib_init", "terminate"])
        self.assertFalse(session._opened)
        self.assertIsNone(session.editor_pid)


if __name__ == "__main__":
    unittest.main()
