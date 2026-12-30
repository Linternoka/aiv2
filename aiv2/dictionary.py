# -*- coding: utf-8 -*-
"""User word dictionary (user.wdic) parsing and editing.

The format is the AITalk word dictionary text format used by the Editor:

    # header
    <品詞>;<見出し>;<優先度>;<読み方>;<アクセント指定>

The file is UTF-8; the first line starts with '#'.  This module never touches
the file unless the caller explicitly saves changes, and saving creates a
backup next to the original first.
"""
from __future__ import annotations

import copy
import datetime as _dt
import json
import os
import re
import shutil
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import unquote, urlparse

from . import Aiv2Error

POS_TAGS = (
    "名詞-一般",
    "名詞-固有名詞-人名-一般",
    "名詞-固有名詞-人名-姓",
    "名詞-固有名詞-人名-名",
    "名詞-固有名詞-地域-一般",
    "名詞-固有名詞-一般",
    "名詞-サ変接続",
    "名詞-形容動詞語幹",
    "記号-一般",
)
ACCENT_RE = re.compile(r"^\d+-\d+(?:,\d+-\d+)*:\*$")
READING_RE = re.compile(r"^[\u30a0-\u30ff]+$")
SILENCE_RE = re.compile(r"^\(?SILENCE msec=(\d+)\)?$")
MAX_FIELD_CHARS = 30
_RECORD_BREAKS = frozenset("\r\n\t\v\f\x1c\x1d\x1e\x85\u2028\u2029")

FALLBACK_WDIC = (Path.home() / "Documents" / "AI" / "A.I.VOICE Editor" / "2.0"
                 / "UserDic" / "WordDictionaries" / "user.wdic")
FALLBACK_PDIC = (Path.home() / "Documents" / "AI" / "A.I.VOICE Editor" / "2.0"
                 / "UserDic" / "PhraseDictionaries" / "user.pdic")
FALLBACK_SDIC = (Path.home() / "Documents" / "AI" / "A.I.VOICE Editor" / "2.0"
                 / "UserDic" / "SymbolDictionaries" / "user.sdic")


def _split_record_lines(text: str) -> list[str]:
    """Split only on real newlines; keep other Unicode separators in fields."""
    lines = text.replace("\r\n", "\n").replace("\r", "\n").split("\n")
    if lines and lines[-1] == "":
        lines.pop()
    return lines


def _backup_path_for(path: Path) -> Path:
    stamp = _dt.datetime.now().strftime("%Y%m%d-%H%M%S")
    base = path.with_name(f"{path.name}.bak-{stamp}")
    candidate = base
    n = 1
    while candidate.exists():
        candidate = base.with_name(f"{base.name}-{n}")
        n += 1
    return candidate


def _write_with_backup(path: Path, text: str, *, encoding: str, backup: bool,
                       what: str) -> Path | None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise Aiv2Error("E_OUTPUT", f"cannot create directory for {path}: {exc}") from exc
    backup_path = None
    if backup and path.exists():
        backup_path = _backup_path_for(path)
        try:
            shutil.copyfile(path, backup_path)
        except OSError as exc:
            raise Aiv2Error("E_OUTPUT", f"cannot back up {path}: {exc}") from exc
    tmp = path.with_name(path.name + ".tmp-aiv2")
    try:
        tmp.write_text(text, encoding=encoding, newline="")
        os.replace(tmp, path)
    except OSError as exc:
        raise Aiv2Error("E_OUTPUT", f"cannot write {what} {path}: {exc}") from exc
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass
    return backup_path


def _configured_dic_path(kind: str) -> Path | None:
    """Read one dictionary path from the Editor settings, if configured."""
    local = os.environ.get("LOCALAPPDATA")
    if local:
        settings = Path(local) / "AI" / "A.I.VOICE Editor" / "2.0" / "app_settings.json"
        try:
            doc = json.loads(settings.read_text(encoding="utf-8-sig"))
            raw = ((doc.get("userdic") or {}).get(kind) or {}).get("path")
            if isinstance(raw, str) and raw.strip():
                parsed = urlparse(raw)
                if parsed.scheme == "file":
                    path = unquote(parsed.path)
                    if path.startswith("/") and len(path) > 2 and path[2] == ":":
                        path = path[1:]
                    return Path(path)
                return Path(raw)
        except (OSError, ValueError, AttributeError):
            pass
    return None


def default_wdic_path() -> Path:
    """Resolve the Editor's configured word dictionary, with safe fallbacks."""
    env = os.environ.get("AIV2_WDIC_FILE")
    if env:
        return Path(env)
    configured = _configured_dic_path("word")
    if configured is not None:
        return configured
    return FALLBACK_WDIC


def default_dic_path(kind: str = "word") -> Path:
    """Resolve the Editor's configured dictionary for word/phrase/symbol."""
    if kind == "word":
        return default_wdic_path()
    if kind not in ("phrase", "symbol"):
        raise Aiv2Error("E_DICT", f"unknown dictionary kind {kind!r}")
    env_name = "AIV2_PDIC_FILE" if kind == "phrase" else "AIV2_SDIC_FILE"
    env = os.environ.get(env_name)
    if env:
        return Path(env)
    configured = _configured_dic_path(kind)
    if configured is not None:
        return configured
    return FALLBACK_PDIC if kind == "phrase" else FALLBACK_SDIC


@dataclass
class WordEntry:
    pos: str
    surface: str
    priority: int
    reading: str
    accent: str
    line_no: int = -1

    def to_line(self) -> str:
        return f"{self.pos};{self.surface};{self.priority};{self.reading};{self.accent}"


def validate_pos(pos) -> str:
    if not isinstance(pos, str) or pos not in POS_TAGS:
        raise Aiv2Error("E_DICT", f"unknown part of speech {pos!r}; known: {', '.join(POS_TAGS)}")
    return pos


def validate_surface(surface) -> str:
    if not isinstance(surface, str) or not surface.strip():
        raise Aiv2Error("E_DICT", "surface must be a non-empty string")
    if any(ch in surface for ch in _RECORD_BREAKS | {";"}):
        raise Aiv2Error("E_DICT", "surface must not contain ';', tabs or line breaks")
    if len(surface) > MAX_FIELD_CHARS:
        raise Aiv2Error("E_DICT", f"surface is too long (max {MAX_FIELD_CHARS} characters)")
    return surface


def validate_reading(reading) -> str:
    if not isinstance(reading, str) or not READING_RE.match(reading):
        raise Aiv2Error("E_DICT", "reading must be full-width katakana")
    if len(reading) > MAX_FIELD_CHARS:
        raise Aiv2Error("E_DICT", f"reading is too long (max {MAX_FIELD_CHARS} characters)")
    return reading


def _dict_integer(value, name: str) -> int:
    if isinstance(value, bool):
        raise Aiv2Error("E_DICT", f"{name} must be an integer")
    if isinstance(value, int):
        return value
    if isinstance(value, str) and re.fullmatch(r"[+-]?\d+", value.strip()):
        return int(value.strip())
    raise Aiv2Error("E_DICT", f"{name} must be an integer")


def validate_priority(priority) -> int:
    value = _dict_integer(priority, "priority")
    if value < 1:
        raise Aiv2Error("E_DICT", "priority must be >= 1 (lower means higher priority)")
    return value


def validate_accent(accent) -> str:
    if not isinstance(accent, str) or not ACCENT_RE.match(accent):
        raise Aiv2Error("E_DICT", "accent must look like '1-5:*' or '1-3,2-4:*'")
    return accent


def make_entry(*, pos, surface, priority, reading, accent, line_no: int = -1) -> WordEntry:
    return WordEntry(validate_pos(pos), validate_surface(surface), validate_priority(priority),
                     validate_reading(reading), validate_accent(accent), line_no)


class WordDic:
    """In-memory view of one word dictionary file; edits are saved explicitly."""

    def __init__(self, path: Path, lines: list[str], newline: str = "\n",
                 bom: bool = False, exists: bool = False):
        self.path = Path(path)
        self.lines = list(lines)
        self.newline = newline
        self.bom = bom
        self.exists = exists
        if self.lines and not self.lines[0].startswith("#"):
            raise Aiv2Error("E_DICT", "word dictionary must start with a '#' header line")

    @classmethod
    def load(cls, path: str | Path, *, create: bool = False) -> "WordDic":
        p = Path(path)
        try:
            raw = p.read_bytes()
        except FileNotFoundError:
            if create:
                return cls(p, ["#"], "\n", False, False)
            raise Aiv2Error("E_DICT", f"word dictionary not found: {p}") from None
        except OSError as exc:
            raise Aiv2Error("E_DICT", f"cannot read word dictionary {p}: {exc}") from exc
        bom = raw.startswith(b"\xef\xbb\xbf")
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise Aiv2Error("E_DICT", f"word dictionary is not UTF-8: {p}: {exc}") from exc
        if not text.strip():
            raise Aiv2Error("E_DICT", f"word dictionary is empty: {p}")
        newline = "\r\n" if "\r\n" in text else "\n"
        lines = _split_record_lines(text)
        if not lines or not lines[0].startswith("#"):
            raise Aiv2Error("E_DICT", "word dictionary must start with a '#' header line")
        return cls(p, lines, newline, bom, True)

    def entries(self) -> list[WordEntry]:
        out = []
        for i, line in enumerate(self.lines, start=1):
            if not line.strip() or line.startswith("#"):
                continue
            parts = line.split(";")
            if len(parts) != 5:
                raise Aiv2Error("E_DICT", f"line {i}: expected 5 ';'-separated fields")
            pos, surface, priority, reading, accent = parts
            out.append(make_entry(pos=pos, surface=surface, priority=priority,
                                  reading=reading, accent=accent, line_no=i))
        return out

    def find(self, surface: str, pos: str | None = None) -> list[WordEntry]:
        hits = []
        for e in self.entries():
            if e.surface == surface and (pos is None or e.pos == pos):
                hits.append(e)
        return hits

    def add(self, entry: WordEntry, *, replace: bool = False) -> dict:
        entry = make_entry(pos=entry.pos, surface=entry.surface, priority=entry.priority,
                           reading=entry.reading, accent=entry.accent)
        existing = self.find(entry.surface, entry.pos)
        if existing:
            if len(existing) > 1:
                raise Aiv2Error(
                    "E_DICT",
                    f"multiple entries for {entry.surface!r} ({entry.pos}); edit the file directly")
            if not replace:
                raise Aiv2Error("E_DICT",
                                f"entry already exists: {entry.surface} ({entry.pos}); use --replace")
            first = existing[0]
            self.lines[first.line_no - 1] = entry.to_line()
            return {"action": "replaced", "line": first.line_no, "entry": entry}
        self.lines.append(entry.to_line())
        return {"action": "added", "line": len(self.lines), "entry": entry}

    def remove(self, surface: str, pos: str | None = None) -> list[WordEntry]:
        hits = self.find(surface, pos)
        if not hits:
            raise Aiv2Error("E_DICT", f"entry not found: {surface}" + (f" ({pos})" if pos else ""))
        if pos is None and len(hits) > 1:
            raise Aiv2Error("E_DICT",
                            f"multiple entries for {surface!r}; specify --pos")
        for e in sorted(hits, key=lambda x: x.line_no, reverse=True):
            del self.lines[e.line_no - 1]
        return hits

    def render(self) -> str:
        return self.newline.join(self.lines) + self.newline

    def save(self, *, backup: bool = True) -> Path | None:
        text = self.render()
        encoding = "utf-8-sig" if self.bom else "utf-8"
        backup_path = _write_with_backup(
            self.path, text, encoding=encoding, backup=backup, what="word dictionary")
        self.exists = True
        return backup_path


# ---------------------------------------------------------------------------
# Phrase (.pdic) and symbol-pause (.sdic) dictionaries
# ---------------------------------------------------------------------------

EKDIK_HEADER = {"contentType": "ekdic", "version": [1, 0, 0],
                "metadata": {"aieditor": {"compatibility": 2}}}


def validate_keyword(keyword, *, symbol: bool = False) -> str:
    if not isinstance(keyword, str) or not keyword.strip():
        raise Aiv2Error("E_DICT", "keyword must be a non-empty string")
    if any(ch in keyword for ch in _RECORD_BREAKS):
        raise Aiv2Error("E_DICT", "keyword must not contain tabs or line breaks")
    if keyword != keyword.strip() or (symbol and any(ch.isspace() for ch in keyword)):
        raise Aiv2Error("E_DICT", "keyword must not have surrounding or symbol whitespace")
    limit = 30 if symbol else 100
    if len(keyword) > limit:
        raise Aiv2Error("E_DICT", f"keyword is too long (max {limit} characters)")
    return keyword


def _imkana_object(entry: dict) -> dict:
    replace = entry.get("replace")
    if not isinstance(replace, dict):
        raise Aiv2Error("E_DICT", "entry.replace must be an object")
    imkana = replace.get("imkana")
    if isinstance(imkana, str):
        try:
            imkana = json.loads(imkana)
        except ValueError as exc:
            raise Aiv2Error("E_DICT", "entry.replace.imkana is not valid JSON") from exc
    if not isinstance(imkana, dict):
        raise Aiv2Error("E_DICT", "entry.replace.imkana must be an imkana object")
    header = imkana.get("header")
    if not isinstance(header, dict) or header.get("contentType") != "imkana":
        raise Aiv2Error("E_DICT", "entry.replace.imkana.header.contentType must be 'imkana'")
    encryption = header.get("encryption")
    if encryption not in ("plain", "basic"):
        raise Aiv2Error("E_DICT", "entry.replace.imkana.header.encryption must be plain or basic")
    body = imkana.get("body")
    if encryption == "basic":
        if not isinstance(body, str) or not body:
            raise Aiv2Error("E_DICT", "entry.replace.imkana.body must be a non-empty encrypted string")
    elif not isinstance(body, dict) or not isinstance(body.get("sentences"), list):
        raise Aiv2Error("E_DICT", "entry.replace.imkana.body.sentences is missing")
    return imkana


def _entry_body(imkana: dict, session=None) -> dict:
    body = imkana.get("body")
    if not isinstance(body, str):
        return body
    if session is None:
        raise Aiv2Error("E_DICT", "encrypted dictionary entry requires an EngineSession to decode")
    return session.decode_imkana(imkana)


def entry_needs_session(entry) -> bool:
    """True only when a dictionary entry carries an encrypted imkana body."""
    if not isinstance(entry, dict):
        return False
    replace = entry.get("replace")
    if not isinstance(replace, dict):
        return False
    imkana = replace.get("imkana")
    if isinstance(imkana, str):
        try:
            imkana = json.loads(imkana)
        except ValueError:
            return False
    return isinstance(imkana, dict) and isinstance(imkana.get("body"), str)


def describe_json_entry(kind: str, entry: dict, session=None) -> dict:
    if not isinstance(entry, dict):
        raise Aiv2Error("E_DICT", "dictionary entry must be a JSON object")
    keyword = validate_keyword(entry.get("keyword"), symbol=(kind == "symbol"))
    imkana = _imkana_object(entry)
    replace = entry["replace"]
    out = {"keyword": keyword, "matchmode": entry.get("matchmode"),
           "bound": replace.get("bound")}
    body = _entry_body(imkana, session)
    if kind == "phrase":
        yomi = []
        count = 0
        for sent in body.get("sentences", []):
            if not isinstance(sent, dict) or not (sent.get("timeline") or []):
                continue
            count += 1
            for item in sent.get("timeline", []):
                if isinstance(item, dict) and item.get("type") == "mora":
                    yomi.append(str(item.get("mora", "")))
        out["yomi"] = "".join(yomi)
        out["sentences"] = count
    else:
        msecs = []
        for sent in body.get("sentences", []):
            for control in (sent.get("controls") or []) if isinstance(sent, dict) else []:
                for tag in control.get("tags", []) if isinstance(control, dict) else []:
                    m = SILENCE_RE.match(str(tag))
                    if m:
                        msecs.append(int(m.group(1)))
        if not msecs:
            raise Aiv2Error("E_DICT", "symbol entry has no (SILENCE msec=N) control")
        out["msec"] = msecs[0]
    return out


def validate_json_entry(kind: str, entry: dict, session=None) -> dict:
    if not isinstance(entry, dict):
        raise Aiv2Error("E_DICT", "dictionary entry must be a JSON object")
    out = describe_json_entry(kind, entry, session=session)
    expected = "boundary" if kind == "phrase" else "any"
    if out.get("matchmode") != expected:
        raise Aiv2Error("E_DICT", f"{kind} entry matchmode must be {expected!r}")
    bound = entry["replace"].get("bound")
    if not isinstance(bound, list) or not bound or not all(isinstance(x, str) for x in bound):
        raise Aiv2Error("E_DICT", f"{kind} entry replace.bound must be a non-empty array of strings")
    return out


def make_symbol_entry(keyword, ms, session=None) -> dict:
    keyword = validate_keyword(keyword, symbol=True)
    msec = _dict_integer(ms, "ms")
    if not (1 <= msec <= 120000):
        raise Aiv2Error("E_DICT", "ms must be 1..120000")
    body = {
        "metadata": {"dialect": "unknown"},
        "sentences": [{
            "bos": "S", "eos": "F",
            "timeline": [{"type": "pause", "pause": "eos"}],
            "accents": [], "controls": [{"position": 0,
                "tags": [f"SILENCE msec={msec}"]}],
        }],
    }
    if session is not None:
        wrapper = session.make_wrapper(body, "basic")
    else:
        wrapper = {"header": {"contentType": "imkana", "version": [1, 0, 0],
                              "encryption": "plain"}, "body": body}
    return {"keyword": keyword,
            "replace": {"imkana": wrapper, "bound": ["|0", "|0"]},
            "matchmode": "any"}


def make_phrase_entry(keyword, imkana: dict, session=None) -> dict:
    keyword = validate_keyword(keyword)
    if not isinstance(imkana, dict):
        raise Aiv2Error("E_DICT", "phrase replacement must be a compiled imkana object")
    imkana = copy.deepcopy(imkana)
    body = imkana.get("body")
    if isinstance(body, str):
        if session is None:
            raise Aiv2Error("E_DICT", "encrypted phrase imkana requires an EngineSession")
        body = session.decode_imkana(imkana)
    if session is not None:
        wrapper = session.make_wrapper(body, "basic")
    else:
        wrapper = {"header": {"contentType": "imkana", "version": [1, 0, 0],
                              "encryption": "plain"}, "body": body}
    entry = {"keyword": keyword,
             "replace": {"imkana": wrapper, "bound": ["$2_2", "$2_2"]},
             "matchmode": "boundary"}
    validate_json_entry("phrase", entry, session=session)
    return entry


class JsonDic:
    """Line-oriented ekdic dictionary (.pdic/.sdic); edits are explicit."""

    def __init__(self, path: Path, header: dict, entries: list[dict], kind: str,
                 newline: str = "\n", bom: bool = False, exists: bool = False):
        self.path = Path(path)
        self.header = header
        self.entries = list(entries)
        self.kind = kind
        self.newline = newline
        self.bom = bom
        self.exists = exists

    @classmethod
    def load(cls, path: str | Path, kind: str, *, create: bool = False) -> "JsonDic":
        p = Path(path)
        try:
            raw = p.read_bytes()
        except FileNotFoundError:
            if create:
                return cls(p, json.loads(json.dumps(EKDIK_HEADER)), [], kind, exists=False)
            raise Aiv2Error("E_DICT", f"{kind} dictionary not found: {p}") from None
        except OSError as exc:
            raise Aiv2Error("E_DICT", f"cannot read {kind} dictionary {p}: {exc}") from exc
        bom = raw.startswith(b"\xef\xbb\xbf")
        try:
            text = raw.decode("utf-8-sig")
        except UnicodeDecodeError as exc:
            raise Aiv2Error("E_DICT", f"{kind} dictionary is not UTF-8: {p}: {exc}") from exc
        if not text.strip():
            raise Aiv2Error("E_DICT", f"{kind} dictionary is empty: {p}")
        newline = "\r\n" if "\r\n" in text else "\n"
        lines = _split_record_lines(text)
        header = None
        entries = []
        has_separator = False
        for i, line in enumerate(lines, start=1):
            stripped = line.strip()
            if not stripped:
                continue
            if stripped == "------":
                if header is None:
                    raise Aiv2Error("E_DICT", f"line {i}: separator before the header")
                has_separator = True
                continue
            try:
                obj = json.loads(stripped)
            except ValueError as exc:
                raise Aiv2Error("E_DICT", f"line {i}: invalid JSON: {exc}") from exc
            if header is None:
                header = obj
                if not isinstance(header, dict) or header.get("contentType") != "ekdic":
                    raise Aiv2Error("E_DICT", "header must be a JSON object with contentType 'ekdic'")
            else:
                if not has_separator:
                    raise Aiv2Error("E_DICT", f"line {i}: entry must follow a '------' separator")
                if not isinstance(obj, dict):
                    raise Aiv2Error("E_DICT", f"line {i}: entry must be a JSON object")
                entries.append(obj)
                has_separator = False
        if header is None:
            raise Aiv2Error("E_DICT", f"{kind} dictionary has no header")
        return cls(p, header, entries, kind, newline, bom, True)

    def _ensure_header_metadata(self) -> None:
        if "metadata" not in self.header:
            self.header["metadata"] = json.loads(json.dumps(EKDIK_HEADER["metadata"]))

    def add(self, entry: dict, *, replace: bool = False, session=None) -> dict:
        validate_json_entry(self.kind, entry, session=session)
        keyword = entry["keyword"]
        hits = [i for i, old in enumerate(self.entries) if old.get("keyword") == keyword]
        if hits:
            if len(hits) > 1:
                raise Aiv2Error("E_DICT", f"multiple entries for {keyword!r}; edit the file directly")
            if not replace:
                raise Aiv2Error("E_DICT", f"entry already exists: {keyword}; use --replace")
            self.entries[hits[0]] = entry
            return {"action": "replaced", "index": hits[0], "entry": entry}
        self.entries.append(entry)
        return {"action": "added", "index": len(self.entries) - 1, "entry": entry}

    def remove(self, keyword: str) -> list[dict]:
        hits = [i for i, old in enumerate(self.entries) if old.get("keyword") == keyword]
        if not hits:
            raise Aiv2Error("E_DICT", f"entry not found: {keyword}")
        if len(hits) > 1:
            raise Aiv2Error("E_DICT", f"multiple entries for {keyword!r}; edit the file directly")
        return [self.entries.pop(hits[0])]

    def render(self) -> str:
        parts = [json.dumps(self.header, ensure_ascii=False, separators=(",", ":"))]
        for entry in self.entries:
            parts.append("------")
            parts.append(json.dumps(entry, ensure_ascii=False, separators=(",", ":")))
        return self.newline.join(parts) + self.newline

    def save(self, *, backup: bool = True) -> Path | None:
        self._ensure_header_metadata()
        text = self.render()
        encoding = "utf-8-sig" if self.bom else "utf-8"
        backup_path = _write_with_backup(
            self.path, text, encoding=encoding, backup=backup,
            what=f"{self.kind} dictionary")
        self.exists = True
        return backup_path
