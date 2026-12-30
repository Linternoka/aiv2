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
MAX_FIELD_CHARS = 30

FALLBACK_WDIC = (Path.home() / "Documents" / "AI" / "A.I.VOICE Editor" / "2.0"
                 / "UserDic" / "WordDictionaries" / "user.wdic")


def default_wdic_path() -> Path:
    """Resolve the Editor's configured word dictionary, with safe fallbacks."""
    env = os.environ.get("AIV2_WDIC_FILE")
    if env:
        return Path(env)
    local = os.environ.get("LOCALAPPDATA")
    if local:
        settings = Path(local) / "AI" / "A.I.VOICE Editor" / "2.0" / "app_settings.json"
        try:
            doc = json.loads(settings.read_text(encoding="utf-8-sig"))
            raw = ((doc.get("userdic") or {}).get("wdic") or {}).get("path")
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
    return FALLBACK_WDIC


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
    if any(ch in surface for ch in ";\r\n\t"):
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


def validate_priority(priority) -> int:
    if isinstance(priority, bool):
        raise Aiv2Error("E_DICT", "priority must be an integer")
    try:
        value = int(priority)
    except (TypeError, ValueError) as exc:
        raise Aiv2Error("E_DICT", "priority must be an integer") from exc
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
        lines = text.splitlines()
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

    def backup_path(self) -> Path:
        stamp = _dt.datetime.now().strftime("%Y%m%d-%H%M%S")
        base = self.path.with_name(f"{self.path.name}.bak-{stamp}")
        candidate = base
        n = 1
        while candidate.exists():
            candidate = base.with_name(f"{base.name}-{n}")
            n += 1
        return candidate

    def render(self) -> str:
        return self.newline.join(self.lines) + self.newline

    def save(self, *, backup: bool = True) -> Path | None:
        text = self.render()
        encoding = "utf-8-sig" if self.bom else "utf-8"
        backup_path = None
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise Aiv2Error("E_OUTPUT", f"cannot create directory for {self.path}: {exc}") from exc
        if backup and self.path.exists():
            backup_path = self.backup_path()
            try:
                shutil.copyfile(self.path, backup_path)
            except OSError as exc:
                raise Aiv2Error("E_OUTPUT", f"cannot back up {self.path}: {exc}") from exc
        tmp = self.path.with_name(self.path.name + ".tmp-aiv2")
        try:
            tmp.write_text(text, encoding=encoding, newline="")
            os.replace(tmp, self.path)
        except OSError as exc:
            raise Aiv2Error("E_OUTPUT", f"cannot write word dictionary {self.path}: {exc}") from exc
        finally:
            if tmp.exists():
                try:
                    tmp.unlink()
                except OSError:
                    pass
        self.exists = True
        return backup_path


def load_wdic(path: str | Path, *, create: bool = False) -> WordDic:
    return WordDic.load(path, create=create)


def has_entries(path: str | Path) -> bool:
    p = Path(path)
    if not p.is_file():
        return False
    dic = WordDic.load(p)
    return bool(dic.entries())
