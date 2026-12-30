# -*- coding: utf-8 -*-
r"""A.I.VOICE2 engine access (ctypes).

The A.I.VOICE2 Editor 2.15.1 / aitalk_engine.dll interface used here was
established by black-box and static analysis of the installed program. The
engine must be authenticated by the running original Editor: we only read the
license strings it keeps in memory, never write or print them.
"""
from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import hashlib
import json
import os
import shutil
import struct
import subprocess
import tempfile
from pathlib import Path

from . import Aiv2Error

EDITOR_ROOT = Path(os.environ.get("AIV2_EDITOR_ROOT", r"C:\Program Files\AI\AIVoice2\AIVoice2Editor"))
DLL_PATH = EDITOR_ROOT / "Lib" / "AITalk" / "aitalk_engine.dll"
LIC_PATH = EDITOR_ROOT / "Lib" / "AITalk" / "aitalk.lic"
LANG_DIR = EDITOR_ROOT / "Lang"
VOICE_DIR = EDITOR_ROOT / "Voice"
EXE_PATH = EDITOR_ROOT / "aivoice.exe"

# Hash of the engine DLL that was verified (2.14.1 and 2.15.1; identical file).
SUPPORTED_ENGINE_SHA256 = "711aa449c58754bd89402093e077695e8e6175159623c8cf063b979aa3515c17"

_k32 = ctypes.WinDLL("kernel32", use_last_error=True)
_psapi = ctypes.WinDLL("psapi", use_last_error=True)
_k32.OpenProcess.restype = wt.HANDLE
_k32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
_k32.ReadProcessMemory.argtypes = [wt.HANDLE, wt.LPCVOID, wt.LPVOID, ctypes.c_size_t,
                                   ctypes.POINTER(ctypes.c_size_t)]
_k32.CloseHandle.argtypes = [wt.HANDLE]


def engine_sha256() -> str:
    try:
        return hashlib.sha256(DLL_PATH.read_bytes()).hexdigest()
    except OSError as exc:
        raise Aiv2Error("E_ENGINE", f"cannot read {DLL_PATH}: {exc}") from exc


def _find_editor_pid() -> int:
    try:
        out = subprocess.check_output(
            ["tasklist", "/FI", "IMAGENAME eq aivoice.exe", "/FO", "CSV", "/NH"],
            text=True, errors="replace",
        )
    except OSError as exc:
        raise Aiv2Error("E_EDITOR_NOT_RUNNING", f"tasklist failed: {exc}") from exc
    for line in out.splitlines():
        if "aivoice.exe" in line.lower():
            try:
                return int(line.split(",")[1].strip('"'))
            except (IndexError, ValueError):
                continue
    raise Aiv2Error(
        "E_EDITOR_NOT_RUNNING",
        "A.I.VOICE2 Editor (aivoice.exe) is not running or is not logged in. "
        "Open the original Editor normally and wait until it is authenticated.",
    )


def _read_license_strings(pid: int) -> tuple[bytes, bytes]:
    """Read (but never expose) the two license strings held by the Editor."""
    h = _k32.OpenProcess(0x0400 | 0x0010, False, pid)
    if not h:
        raise Aiv2Error("E_EDITOR_ACCESS", "cannot open the running aivoice.exe process memory")
    try:
        size = 2048
        hm = (ctypes.c_void_p * size)()
        needed = wt.DWORD(0)
        if not _psapi.EnumProcessModules(h, hm, ctypes.sizeof(hm), ctypes.byref(needed)):
            raise Aiv2Error("E_EDITOR_ACCESS", "EnumProcessModules failed")
        base = None
        buf = ctypes.create_unicode_buffer(520)
        count = min(size, needed.value // ctypes.sizeof(ctypes.c_void_p))
        for i in range(count):
            _psapi.GetModuleFileNameExW(h, ctypes.c_void_p(hm[i]), buf, 520)
            if buf.value.lower().endswith("aitalk_engine.dll"):
                base = hm[i]
                break
        if not base:
            raise Aiv2Error("E_EDITOR_ACCESS", "aitalk_engine.dll is not loaded in the Editor")
        got = ctypes.c_size_t(0)

        def rd(addr: int, n: int) -> bytes:
            b = ctypes.create_string_buffer(n)
            if not _k32.ReadProcessMemory(h, ctypes.c_void_p(addr), b, n, ctypes.byref(got)):
                raise Aiv2Error("E_EDITOR_ACCESS", "ReadProcessMemory failed")
            return b.raw[:got.value]

        flags = rd(base + 0x3A62DC, 2)
        if len(flags) < 2 or flags[1] != 1:
            raise Aiv2Error("E_EDITOR_NOT_AUTHENTICATED",
                            "the Editor has not completed license authentication yet")
        p = struct.unpack("<Q", rd(base + 0x3A62D0, 8))[0]
        st = rd(p, 0xC0)

        def getstr(off: int) -> bytes:
            b = st[off:off + 0x20]
            ptr = struct.unpack_from("<Q", b, 0)[0]
            sz = struct.unpack_from("<Q", b, 0x10)[0]
            cap = struct.unpack_from("<Q", b, 0x18)[0]
            if sz > 512:
                raise Aiv2Error("E_EDITOR_ACCESS", "unexpected license string size")
            if cap < 16:               # MSVC std::string SSO
                return b[:sz]
            return rd(ptr, sz)

        return getstr(0), getstr(0x20)
    finally:
        _k32.CloseHandle(h)


class _Lib:
    """ctypes bindings to the engine exports used by this package."""

    def __init__(self) -> None:
        if not DLL_PATH.exists():
            raise Aiv2Error("E_ENGINE", f"engine DLL not found: {DLL_PATH}")
        os.add_dll_directory(str(EDITOR_ROOT))
        os.add_dll_directory(str(DLL_PATH.parent))
        os.environ["PATH"] = f"{EDITOR_ROOT};{DLL_PATH.parent};" + os.environ.get("PATH", "")
        self.handle = ctypes.WinDLL(str(DLL_PATH), use_last_error=True)
        self._bind()

    def _fn(self, name, argtypes, restype):
        f = getattr(self.handle, name)
        f.argtypes = argtypes
        f.restype = restype
        return f

    def _bind(self) -> None:
        P = ctypes.c_void_p
        I = ctypes.c_int
        D = ctypes.c_double
        C = ctypes.c_char_p

        self.cfg_init = self._fn("ai_ttsLibraryConfigInitialize", [P], I)
        self.lib_init = self._fn("ai_ttsLibraryInitialize", [P], I)
        self.auth = self._fn("ai_ttsLibraryAuthenticate", [C, C, C], I)
        self.terminate = self._fn("ai_ttsLibraryTerminate", [P], I)

        self.size_dec = self._fn("ai_anti_analyze_basic_sizeOfDecodeBuff", [I], I)
        self.decode = self._fn("ai_anti_analyze_basic_decode", [P, I, P, ctypes.POINTER(I)], I)
        self.size_enc = self._fn("ai_anti_analyze_basic_sizeOfEncodeBuff", [I], I)
        self.encode = self._fn("ai_anti_analyze_basic_encode", [P, I, P, ctypes.POINTER(I)], I)

        self.talker_new = self._fn("ai_Talker_new", [], P)
        self.talker_delete = self._fn("ai_Talker_delete", [P], None)
        self.load_lang = self._fn("ai_Talker_loadLangDic", [P, C, C, I], I)
        self.load_dic = self._fn("ai_Talker_loadDic", [P, C, C, I, C], I)
        self.sel_lang = self._fn("ai_Talker_selectLangDic", [P, C], I)
        self.sel_voice = self._fn("ai_Talker_selectVoiceDic", [P, C], I)
        self.get_voice_fs = self._fn("ai_Talker_getVoiceFsByKey", [P, C], I)

        self.cfg_new = self._fn("ai_TalkerConfig_new", [], P)
        self.cfg_delete = self._fn("ai_TalkerConfig_delete", [P], None)
        self.set_defcfg = self._fn("ai_Talker_setDefaultConfig", [P, P], I)
        self.set_encmode = self._fn("ai_TalkerConfig_setEncryptionMode", [P, I], I)
        for suffix in ("Volume", "Rate", "Pitch", "Emph"):
            setattr(self, "set_" + suffix.lower(),
                    self._fn("ai_TalkerConfig_set" + suffix, [P, D], I))
        self.set_style = self._fn("ai_TalkerConfig_setStyleColor", [P, C], I)

        self.imkana_new = self._fn("ai_TtsImKana_new", [], P)
        self.imkana_new_json = self._fn("ai_TtsImKana_newFromJson", [C], P)
        self.imkana_delete = self._fn("ai_TtsImKana_delete", [P], None)
        self.imkana_get_json = self._fn("ai_TtsImKana_getJson", [P], C)
        self.imkana_error = self._fn("ai_TtsImKana_errorReason", [P], I)
        self.compile = self._fn("ai_Talker_compileToImkana", [P, P, C, I], I)
        self.talk_by_imkana = self._fn("ai_Talker_talkByImKana", [P, P], I)
        self.set_sink = self._fn("ai_Talker_setSink", [P, P], I)
        self.sink_new = self._fn("ai_TtsCallbackSink_new", [P, P], P)
        self.sink_delete = self._fn("ai_TtsCallbackSink_delete", [P], None)
        self.worddic_to_bin = self._fn("ai_UserWordDicParser_toBinDic", [C, C], I)
        self.load_user_worddic = self._fn("ai_Talker_loadUserWordDic", [P, C, C, I], I)
        self.unload_user_worddic = self._fn("ai_Talker_unloadUserWordDic", [P, C], I)
        self.load_user_ekeyword = self._fn("ai_Talker_loadUserEKeywordRepDicFromText", [P, C, C], I)
        self.unload_user_ekeyword = self._fn("ai_Talker_unloadUserEKeywordRepDic", [P, C], I)


_LIB: _Lib | None = None


def _lib() -> _Lib:
    global _LIB
    if _LIB is None:
        _LIB = _Lib()
    return _LIB


# The callback contract was recovered by the community bridge (engine 2.14.1).
class _Event(ctypes.Structure):
    _fields_ = [("kind", ctypes.c_int), ("pad", ctypes.c_int), ("payload", ctypes.c_void_p)]


class _Buffers(ctypes.Structure):
    _fields_ = [("pcm", ctypes.c_void_p), ("bytes", ctypes.c_uint64),
                ("markers", ctypes.c_void_p), ("markerCount", ctypes.c_uint64)]


_CB_TYPE = ctypes.CFUNCTYPE(ctypes.c_int, ctypes.c_void_p, ctypes.POINTER(_Event))


class EngineSession:
    """Initialized/authenticated engine session for one process."""

    def __init__(self) -> None:
        self.L: _Lib | None = None
        self._cfg = (ctypes.c_uint64 * 4)()
        self._opened = False
        self.editor_pid: int | None = None
        self._talker = None
        self._loaded_voice: set[str] = set()
        self._loaded_lang: set[str] = set()
        self._voice = None
        self._lang = None
        self._word_dict_path: Path | None = None
        self._word_dict_tmp: Path | None = None
        self._word_dict_key = "aiv2user"
        self._loaded_word_dict: tuple[str, str | None, str | None] | None = None
        self._phrase_dict_path: Path | None = None
        self._symbol_dict_path: Path | None = None
        self._loaded_aux_dicts: dict[str, str] = {}
        self._aux_dict_keys = {"phrase": "aiv2pdic", "symbol": "aiv2sdic"}

    def open(self) -> "EngineSession":
        if self._opened:
            return self
        L = _lib()
        self.L = L
        initialized = False
        try:
            r = L.cfg_init(ctypes.byref(self._cfg))
            if r != 0:
                raise Aiv2Error("E_ENGINE", f"ai_ttsLibraryConfigInitialize failed: {r}")
            r = L.lib_init(ctypes.byref(self._cfg))
            if r not in (0, -5):
                raise Aiv2Error("E_ENGINE", f"ai_ttsLibraryInitialize failed: {r}")
            initialized = r == 0
            pid = _find_editor_pid()
            self.editor_pid = pid
            s1, s2 = _read_license_strings(pid)
            rc = L.auth(str(LIC_PATH).encode("utf-8"), s2, s1)
            if rc != 0:
                rc = L.auth(str(LIC_PATH).encode("utf-8"), s1, s2)
            if rc != 0:
                raise Aiv2Error("E_ENGINE_AUTH", f"ai_ttsLibraryAuthenticate failed: {rc}")
            flag = ctypes.c_uint8.from_address(L.handle._handle + 0x3A62DD).value
            if flag != 1:
                raise Aiv2Error("E_ENGINE_AUTH", "engine authentication flag is not set")
            self._opened = True
            return self
        except BaseException:
            if initialized:
                try:
                    L.terminate(ctypes.byref(self._cfg))
                except Exception:
                    pass
            self.editor_pid = None
            raise

    def close(self) -> None:
        if self._talker is not None and self.L is not None:
            if self._loaded_word_dict is not None:
                try:
                    self.L.unload_user_worddic(self._talker, self._word_dict_key.encode("utf-8"))
                except Exception:
                    pass
                self._loaded_word_dict = None
            for key in list(self._loaded_aux_dicts):
                try:
                    self.L.unload_user_ekeyword(self._talker, key.encode("utf-8"))
                except Exception:
                    pass
            self._loaded_aux_dicts.clear()
            try:
                self.L.set_sink(self._talker, None)
            except Exception:
                pass
            try:
                self.L.talker_delete(self._talker)
            except Exception:
                pass
            self._talker = None
        # A later open() creates a fresh talker and must load languages and
        # voices into it again, even when the same session object is reused.
        self._loaded_voice.clear()
        self._loaded_lang.clear()
        self._voice = None
        self._lang = None
        if self._word_dict_tmp is not None:
            shutil.rmtree(self._word_dict_tmp, ignore_errors=True)
            self._word_dict_tmp = None
        if self._opened and self.L is not None:
            try:
                self.L.terminate(ctypes.byref(self._cfg))
            except Exception:
                pass
            self._opened = False

    def __enter__(self) -> "EngineSession":
        return self.open()

    def __exit__(self, *exc) -> None:
        self.close()

    # --- imkana basic/plain codec --------------------------------------------------

    @staticmethod
    def _parse_wrapper(wrapper):
        if isinstance(wrapper, str):
            try:
                wrapper = json.loads(wrapper)
            except json.JSONDecodeError as exc:
                raise Aiv2Error("E_IMKANA", f"imkana is not JSON: {exc}") from exc
        if not isinstance(wrapper, dict):
            raise Aiv2Error("E_IMKANA", "imkana wrapper is not an object")
        h = wrapper.get("header")
        if not isinstance(h, dict) or h.get("contentType") != "imkana":
            raise Aiv2Error("E_IMKANA", "imkana header.contentType is not 'imkana'")
        return wrapper

    def decode_imkana(self, wrapper) -> dict:
        """Return the plain body object of an imkana wrapper (basic or plain)."""
        wrapper = self._parse_wrapper(wrapper)
        enc = wrapper["header"].get("encryption")
        body = wrapper.get("body")
        if enc == "plain":
            if not isinstance(body, dict):
                raise Aiv2Error("E_IMKANA", "plain imkana body must be a JSON object")
            return body
        if enc != "basic":
            raise Aiv2Error("E_IMKANA", f"unsupported imkana encryption: {enc!r}")
        if not isinstance(body, str):
            raise Aiv2Error("E_IMKANA", "basic imkana body must be a base64 string")
        L = self.L if self._opened else None
        if L is None:
            self.open()
            L = self.L
        b64 = body.encode("ascii")
        need = L.size_dec(len(b64))
        if need <= 0:
            raise Aiv2Error("E_IMKANA_DECODE", f"sizeOfDecodeBuff failed: {need}")
        out = ctypes.create_string_buffer(need + 64)
        olen = ctypes.c_int(-1)
        rc = L.decode(ctypes.c_char_p(b64), len(b64), out, ctypes.byref(olen))
        if rc != 0 or olen.value < 0:
            raise Aiv2Error("E_IMKANA_DECODE", f"anti_analyze decode failed: rc={rc}")
        try:
            return json.loads(out.raw[:olen.value].decode("utf-8"))
        except Exception as exc:
            raise Aiv2Error("E_IMKANA_DECODE", f"decoded body is not UTF-8 JSON: {exc}") from exc

    def make_wrapper(self, body: dict, encryption: str = "plain", header: dict | None = None) -> dict:
        """Wrap a plain body. encryption 'basic' returns a base64 body string."""
        if header is None:
            header = {"contentType": "imkana", "version": [1, 0, 0], "encryption": encryption}
        else:
            header = dict(header)
            header["contentType"] = "imkana"
            header["encryption"] = encryption
        if encryption == "plain":
            return {"header": header, "body": body}
        if encryption != "basic":
            raise Aiv2Error("E_IMKANA", f"unsupported encryption {encryption!r}")
        L = self.L if self._opened else None
        if L is None:
            self.open()
            L = self.L
        plain = json.dumps(body, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        need = L.size_enc(len(plain))
        if need <= 0:
            raise Aiv2Error("E_IMKANA_ENCODE", f"sizeOfEncodeBuff failed: {need}")
        out = ctypes.create_string_buffer(need + 64)
        olen = ctypes.c_int(-1)
        rc = L.encode(ctypes.c_char_p(plain), len(plain), out, ctypes.byref(olen))
        if rc != 0 or olen.value < 0:
            raise Aiv2Error("E_IMKANA_ENCODE", f"anti_analyze encode failed: rc={rc}")
        return {"header": header, "body": out.raw[:olen.value].decode("ascii")}

    def set_word_dict(self, path) -> None:
        """Register a word dictionary (wdic text) to load before compiling."""
        p = Path(path).resolve() if path else None
        if p is not None and not p.is_file():
            raise Aiv2Error("E_DICT", f"word dictionary not found: {p}")
        if p != self._word_dict_path:
            if self._loaded_word_dict is not None and self._talker is not None and self.L is not None:
                try:
                    self.L.unload_user_worddic(self._talker, self._word_dict_key.encode("utf-8"))
                except Exception:
                    pass
                self._loaded_word_dict = None
            self._word_dict_path = p

    def _ensure_word_dict(self) -> None:
        """Convert the registered wdic to a binary package and load it."""
        if self._word_dict_path is None or self._talker is None or self.L is None:
            return
        want = (str(self._word_dict_path), self._voice, self._lang)
        if self._loaded_word_dict == want:
            return
        L = self.L
        if self._loaded_word_dict is not None:
            try:
                L.unload_user_worddic(self._talker, self._word_dict_key.encode("utf-8"))
            except Exception:
                pass
            self._loaded_word_dict = None
        if self._word_dict_tmp is None:
            self._word_dict_tmp = Path(tempfile.mkdtemp(prefix="aiv2-wdic-"))
        try:
            src = self._word_dict_tmp / "src.wdic"
            shutil.copyfile(self._word_dict_path, src)
            bin_dir = self._word_dict_tmp / "uwdic"
            shutil.rmtree(bin_dir, ignore_errors=True)
            bin_dir.mkdir(parents=True, exist_ok=True)
            src_b, bin_b = str(src).encode("utf-8"), str(bin_dir).encode("utf-8")
            # toBinDic(binDir, txtPath): the output directory comes FIRST.
            rc = L.worddic_to_bin(bin_b, src_b)
            if rc != 0 or not any(bin_dir.iterdir()):
                raise Aiv2Error("E_DICT", f"word dictionary conversion failed: rc={rc}")
            rc = L.load_user_worddic(self._talker, self._word_dict_key.encode("utf-8"), bin_b, 0)
            if rc != 0:
                raise Aiv2Error("E_DICT", f"ai_Talker_loadUserWordDic failed: {rc}")
            self._loaded_word_dict = want
        except Aiv2Error:
            raise
        except OSError as exc:
            raise Aiv2Error("E_DICT", f"word dictionary setup failed: {exc}") from exc

    def set_phrase_dict(self, path) -> None:
        """Register an Editor user phrase dictionary (.pdic)."""
        self._set_aux_dict("phrase", path)

    def set_symbol_dict(self, path) -> None:
        """Register an Editor symbol-pause dictionary (.sdic)."""
        self._set_aux_dict("symbol", path)

    def _set_aux_dict(self, kind: str, path) -> None:
        p = Path(path).resolve() if path else None
        if p is not None and not p.is_file():
            raise Aiv2Error("E_DICT", f"{kind} dictionary not found: {p}")
        attr = f"_{kind}_dict_path"
        setattr(self, attr, p)

    def _ensure_aux_dicts(self) -> None:
        """Load registered pdic/sdic text dictionaries into the current talker."""
        if self._talker is None or self.L is None:
            return
        L = self.L
        for kind in ("phrase", "symbol"):
            path = getattr(self, f"_{kind}_dict_path")
            key = self._aux_dict_keys[kind].encode("utf-8")
            want = str(path) if path is not None else None
            if self._loaded_aux_dicts.get(kind) == want:
                continue
            if kind in self._loaded_aux_dicts:
                try:
                    L.unload_user_ekeyword(self._talker, key)
                except Exception:
                    pass
                self._loaded_aux_dicts.pop(kind, None)
            if path is None:
                continue
            # The Editor passes the file path to this "FromText" entry point;
            # the engine reads and converts the ekdic file itself.
            rc = L.load_user_ekeyword(self._talker, key, str(path).encode("utf-8"))
            if rc != 0:
                raise Aiv2Error("E_DICT", f"ai_Talker_loadUserEKeywordRepDicFromText failed for {kind}: {rc}")
            self._loaded_aux_dicts[kind] = want

    # --- Talker / text analysis / synthesis ---------------------------------------

    def _ensure_talker(self, voice_key: str, language: str = "standard"):
        if self.L is None:
            self.open()
        L = self.L
        assert L is not None
        if self._talker is None:
            self._talker = L.talker_new()
            if not self._talker:
                raise Aiv2Error("E_TALKER", "ai_Talker_new returned NULL")
        lang_path = LANG_DIR / language / f"{language}.aildic"
        if language not in self._loaded_lang:
            if not lang_path.is_file():
                raise Aiv2Error("E_LANG_DICT", f"language dictionary not found: {lang_path}")
            rc = L.load_lang(self._talker, language.encode("utf-8"), str(lang_path).encode("utf-8"), 1)
            if rc != 0:
                raise Aiv2Error("E_LANG_DICT", f"ai_Talker_loadLangDic failed: {rc}")
            self._loaded_lang.add(language)
        if voice_key not in self._loaded_voice:
            vdir = VOICE_DIR / voice_key
            vdic = vdir / f"{voice_key}.aivdic"
            vlic = vdir / "voice.lic"
            if not vdic.is_file() or not vlic.is_file():
                raise Aiv2Error("E_VOICE", f"voice not installed: {voice_key}")
            rc = L.load_dic(self._talker, voice_key.encode(), str(vdic).encode("utf-8"), 1,
                            str(vlic).encode("utf-8"))
            if rc != 0:
                raise Aiv2Error("E_VOICE", f"ai_Talker_loadDic failed for {voice_key}: {rc}")
            self._loaded_voice.add(voice_key)
        if self._lang != language:
            rc = L.sel_lang(self._talker, language.encode("utf-8"))
            if rc != 0:
                raise Aiv2Error("E_LANG_DICT", f"ai_Talker_selectLangDic failed: {rc}")
            self._lang = language
        if self._voice != voice_key:
            rc = L.sel_voice(self._talker, voice_key.encode("utf-8"))
            if rc != 0:
                raise Aiv2Error("E_VOICE", f"ai_Talker_selectVoiceDic failed: {rc}")
            self._voice = voice_key
        self._ensure_word_dict()
        self._ensure_aux_dicts()
        return self._talker

    def _apply_config(self, voice_key: str, language: str, *, rate=1.0, pitch=1.0,
                      volume=1.0, emphasis=1.0, styles: dict | None = None,
                      encryption: int = 0) -> None:
        """Create a fresh TalkerConfig, apply values, and install it."""
        L = self.L
        assert L is not None and self._talker is not None
        cfg = L.cfg_new()
        if not cfg:
            raise Aiv2Error("E_CONFIG", "ai_TalkerConfig_new returned NULL")
        try:
            for name, value in (("volume", volume), ("rate", rate), ("pitch", pitch),
                                ("emphasis", emphasis)):
                if not isinstance(value, (int, float)) or not (-1000 < value < 1000):
                    raise Aiv2Error("E_PARAM", f"invalid {name}: {value!r}")
            for setter, value in ((L.set_volume, volume), (L.set_rate, rate),
                                  (L.set_pitch, pitch), (L.set_emph, emphasis)):
                rc = setter(cfg, float(value))
                if rc != 0:
                    raise Aiv2Error("E_PARAM", f"engine rejected parameter: {rc}")
            if styles:
                text = ",".join(f"{k}:{float(v)}" for k, v in styles.items()) + ","
                rc = L.set_style(cfg, text.encode("utf-8"))
                if rc != 0:
                    raise Aiv2Error("E_PARAM", f"engine rejected styles: {rc}")
            rc = L.set_encmode(cfg, encryption)
            if rc != 0:
                raise Aiv2Error("E_ENGINE", f"setEncryptionMode failed: {rc}")
            rc = L.set_defcfg(self._talker, cfg)
            if rc != 0:
                raise Aiv2Error("E_ENGINE", f"ai_Talker_setDefaultConfig failed: {rc}")
        finally:
            L.cfg_delete(cfg)

    def compile_text(self, text: str, voice_key: str, language: str = "standard",
                     *, volume=1.0, rate=1.0, pitch=1.0, emphasis=1.0,
                     styles: dict | None = None) -> dict:
        """Text + voice -> imkana wrapper (plain body object)."""
        if not isinstance(text, str) or not text.strip():
            raise Aiv2Error("E_TEXT", "text must be a non-empty string")
        talker = self._ensure_talker(voice_key, language)
        self._apply_config(voice_key, language, rate=rate, pitch=pitch, volume=volume,
                           emphasis=emphasis, styles=styles, encryption=0)
        L = self.L
        im = L.imkana_new()
        if not im:
            raise Aiv2Error("E_COMPILE", "ai_TtsImKana_new returned NULL")
        try:
            rc = L.compile(talker, im, text.encode("utf-8"), 0)
            if rc != 0:
                err = L.imkana_error(im)
                raise Aiv2Error("E_COMPILE", f"ai_Talker_compileToImkana failed: rc={rc}, errorReason={err}")
            raw = L.imkana_get_json(im)
            if not raw:
                raise Aiv2Error("E_COMPILE", "ai_TtsImKana_getJson returned NULL")
            return json.loads(raw.decode("utf-8"))
        finally:
            L.imkana_delete(im)

    def synthesize_imkana(self, wrapper, voice_key: str, language: str = "standard",
                          *, volume=1.0, rate=1.0, pitch=1.0, emphasis=1.0,
                          styles: dict | None = None) -> dict:
        """Synthesize an imkana wrapper via talkByImKana. Returns {pcm, sample_rate, ...}."""
        if isinstance(wrapper, str):
            w = json.loads(wrapper)
        else:
            w = wrapper
        self._ensure_talker(voice_key, language)
        self._apply_config(voice_key, language, rate=rate, pitch=pitch, volume=volume,
                           emphasis=emphasis, styles=styles, encryption=0)
        L = self.L
        wjson = json.dumps(w, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        im = L.imkana_new_json(wjson)
        if not im:
            raise Aiv2Error("E_SYNTH", "ai_TtsImKana_newFromJson returned NULL")
        try:
            err = L.imkana_error(im)
            if err != 0:
                raise Aiv2Error("E_SYNTH", f"imkana JSON rejected: errorReason={err}")
            pcm = (ctypes.c_ubyte * 262144)()
            markers = (ctypes.c_ubyte * (80 * 1024))()
            captured = bytearray()
            counts = {"req": 0, "done": 0}

            def _cb(_user, evp):
                ev = evp.contents
                if ev.kind == 3:
                    b = ctypes.cast(ev.payload, ctypes.POINTER(_Buffers)).contents
                    b.pcm = ctypes.addressof(pcm)
                    b.bytes = len(pcm)
                    b.markers = ctypes.addressof(markers)
                    b.markerCount = 1024
                    counts["req"] += 1
                elif ev.kind == 4:
                    b = ctypes.cast(ev.payload, ctypes.POINTER(_Buffers)).contents
                    if b.bytes > len(pcm):
                        return 2
                    captured.extend(ctypes.string_at(b.pcm, b.bytes))
                    counts["done"] += 1
                return 0

            cb = _CB_TYPE(_cb)
            sink = L.sink_new(ctypes.cast(cb, ctypes.c_void_p), None)
            if not sink:
                raise Aiv2Error("E_SYNTH", "ai_TtsCallbackSink_new returned NULL")
            try:
                rc = L.set_sink(self._talker, sink)
                if rc != 0:
                    raise Aiv2Error("E_SYNTH", f"ai_Talker_setSink failed: {rc}")
                rc = L.talk_by_imkana(self._talker, im)
                if rc != 0:
                    raise Aiv2Error("E_SYNTH", f"ai_Talker_talkByImKana failed: {rc}")
            finally:
                try:
                    L.set_sink(self._talker, None)
                finally:
                    L.sink_delete(sink)
            if not captured:
                raise Aiv2Error("E_SYNTH", "synthesis produced no PCM")
            rate_hz = L.get_voice_fs(self._talker, voice_key.encode("utf-8"))
            if rate_hz <= 0:
                rate_hz = 48000
            return {"pcm": bytes(captured), "sample_rate": int(rate_hz),
                    "channels": 1, "sample_width": 2,
                    "duration": len(captured) / (rate_hz * 2.0),
                    "bytes": len(captured), "buffer_requests": counts["req"],
                    "buffer_dones": counts["done"]}
        finally:
            L.imkana_delete(im)
