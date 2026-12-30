# -*- coding: utf-8 -*-
"""Project (.aieprojx) reading and the small, verified edit vocabulary.

Verified on 2026-12-15 against A.I.VOICE2 Editor 2.15.1:
* accent: `sentences[s].accents[a].accentUp`
* short/long pause before accent phrase b: timeline pause token `_1`/_2,
  previous accent bound `$1`/$2 and begin indexes shift by one
* any-length pause: controls at the boundary index with `(SILENCE msec=N)`,
  previous accent bound `$2`, no timeline token
"""
from __future__ import annotations

import copy
import json
import math
import os
import re
from pathlib import Path

from . import Aiv2Error

CHARACTERS_FILE = Path(os.environ.get(
    "AIV2_CHARACTERS_FILE",
    str(Path.home() / "Documents" / "AI" / "A.I.VOICE Editor" / "2.0" / "characters.vpcx"),
))

STYLE_NAMES = {"J": "喜び", "A": "怒り", "S": "悲しみ", "C": "蕾"}
PARAM_KEYS = ("volume", "speed", "pitch", "emph")
PARAM_TAG_NAMES = {"volume": "VOLUME", "speed": "RATE", "pitch": "PITCH", "emph": "EMPH"}
LANGUAGES = ("standard", "kansai")
ENDING_CODES = {"normal": "F", "question": "R", "call": "H", "assertion": "A"}
ENDING_NAMES = {code: name for name, code in ENDING_CODES.items()}
# Public op values -> the strings stored in imkana timeline items.  A real
# editor sample (and the engine's enum) uses D=devoice, V=not devoiced, auto.
DEVOICE_CODES = {"auto": "auto", "voiced": "V", "unvoiced": "D"}
KANA_RE = re.compile(r"^[\u30a0-\u30ff]+$")
BOUND_RE = re.compile(r"^[|/$][0-2]$")
_SENT_TERMS = "。！？!?｡\n"
_SENT_CLOSERS = "」』）)】》〉”’〕]"


def split_text_sentences(text: str) -> list[str]:
    """Split text at sentence terminators, keeping trailing closing quotes."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    out: list[str] = []
    buf: list[str] = []
    i = 0
    n = len(text)
    while i < n:
        ch = text[i]
        buf.append(ch)
        i += 1
        if ch in _SENT_TERMS:
            while i < n and (text[i] in _SENT_TERMS or text[i] in _SENT_CLOSERS):
                buf.append(text[i])
                i += 1
            while i < n and text[i] in " \t\u3000\n":
                i += 1
            seg = "".join(buf).strip()
            if seg:
                out.append(seg)
            buf = []
    tail = "".join(buf).strip()
    if tail:
        out.append(tail)
    return out


def check_language(value, code: str = "E_ARG") -> str:
    """Validate and return a language name used by build_block/ops."""
    if not isinstance(value, str) or value not in LANGUAGES:
        raise Aiv2Error(code, f"unsupported language {value!r}; supported: {', '.join(LANGUAGES)}")
    return value


def block_language(block: dict, body: dict | None = None) -> str:
    """Language stored on the block, with imkana metadata as a fallback."""
    lang = block.get("language")
    if isinstance(lang, str) and lang in LANGUAGES:
        return lang
    if isinstance(body, dict):
        meta = body.get("metadata")
        if isinstance(meta, dict):
            dialect = meta.get("dialect")
            if isinstance(dialect, str) and dialect in LANGUAGES:
                return dialect
    return "standard"


# ---------------------------------------------------------------------------
# imkana controls (local parameter overrides stored in the decoded body)
# ---------------------------------------------------------------------------

def _tag_kind(tag) -> str | None:
    """Return VOLUME/RATE/PITCH/EMPH/STYLE/SILENCE for a control tag."""
    if not isinstance(tag, str):
        return None
    m = re.match(r"\s*\(?\s*([A-Za-z_]+)", tag)
    return m.group(1).upper() if m else None


def _format_style_tag(styles: dict) -> str:
    order = [s for s in "JASC" if s in styles] + [s for s in styles if s not in "JASC"]
    body = ",".join(f"{sid}:{float(styles[sid]):.2f}" for sid in order)
    return f'(STYLE color="{body}")'


def _param_tag(kind: str, value) -> str:
    """Build the editor's tag text for a block/position parameter."""
    kind = kind.upper()
    if kind == "STYLE":
        return _format_style_tag(value)
    units = {"VOLUME": "abslevel", "RATE": "absspeed", "PITCH": "abslevel", "EMPH": "abslevel"}
    if kind not in units:
        raise Aiv2Error("E_OP", f"unknown control tag kind {kind!r}")
    return f"({kind} {units[kind]}={float(value)})"


def _controls_list(sent: dict) -> list:
    controls = sent.get("controls")
    if controls is None:
        controls = []
        sent["controls"] = controls
    elif not isinstance(controls, list):
        raise Aiv2Error("E_OP", "sentence controls must be a list")
    return controls


def _tags_list(entry: dict) -> list:
    tags = entry.get("tags")
    if tags is None:
        tags = []
        entry["tags"] = tags
    elif not isinstance(tags, list):
        raise Aiv2Error("E_OP", "control tags must be a list")
    return tags


def _upsert_control_tag(sent: dict, position: int, tag: str) -> None:
    """Set (or add) one kind of tag in the sentence's controls at position."""
    controls = _controls_list(sent)
    entry = None
    for c in controls:
        if int(c.get("position", -1)) == position:
            entry = c
            break
    if entry is None:
        entry = {"position": position, "tags": []}
        controls.append(entry)
        controls.sort(key=lambda c: int(c.get("position", 0)))
    tags = _tags_list(entry)
    kind = _tag_kind(tag)
    for i, old in enumerate(tags):
        if _tag_kind(old) == kind:
            tags[i] = tag
            return
    tags.append(tag)


def _as_float(value, name: str) -> float:
    """Convert a JSON number; raise a structured error instead of a bare ValueError."""
    if isinstance(value, bool):
        raise Aiv2Error("E_OP", f"{name} must be a number")
    try:
        out = float(value)
    except (TypeError, ValueError) as exc:
        raise Aiv2Error("E_OP", f"{name} must be a number") from exc
    if not math.isfinite(out):
        raise Aiv2Error("E_OP", f"{name} must be finite")
    if not (-1000.0 < out < 1000.0):
        raise Aiv2Error("E_OP", f"{name} must be between -1000 and 1000")
    return out


def _style_ids(block: dict, character: dict | None = None) -> set[str]:
    ids = set(STYLE_NAMES)
    if character:
        ids.update((character.get("defaults") or {}).get("styles", {}).keys())
    slider = ((block.get("tuning") or {}).get("slider") or {})
    ids.update((slider.get("styles") or {}).keys())
    return ids


def _checked_styles(op_styles, block: dict, character: dict | None) -> dict[str, float]:
    """Validate style ids/values; Editor's style quantities use 0.01 steps."""
    if not isinstance(op_styles, dict):
        raise Aiv2Error("E_OP", "styles must be an object of id -> number")
    allowed = _style_ids(block, character)
    out = {}
    for sid, v in op_styles.items():
        if sid not in allowed:
            raise Aiv2Error("E_OP", f"unknown style id {sid!r}; known: {', '.join(sorted(allowed))}")
        val = _as_float(v, f"styles.{sid}")
        if not (0.0 <= val <= 1.0):
            raise Aiv2Error("E_OP", f"style {sid} must be between 0 and 1")
        out[sid] = round(val, 2)
    return out


def _effective_base(block: dict, character: dict | None = None) -> dict:
    """Block-level parameters as render would use them (slider over character defaults)."""
    defaults = {"volume": 1.0, "speed": 1.0, "pitch": 1.0, "emph": 1.0,
                "styles": {sid: 0.0 for sid in STYLE_NAMES}}
    if character:
        d = character.get("defaults") or {}
        for k in PARAM_KEYS:
            if k in d:
                defaults[k] = float(d[k])
        defaults["styles"].update({sid: float(v) for sid, v in (d.get("styles") or {}).items()})
    slider = ((block.get("tuning") or {}).get("slider") or {})
    out = {k: float(slider[k]) if k in slider else defaults[k] for k in PARAM_KEYS}
    styles = dict(defaults["styles"])
    for sid, sv in (slider.get("styles") or {}).items():
        styles[sid] = float(sv.get("value", 0.0) if isinstance(sv, dict) else sv)
    for sid in STYLE_NAMES:
        styles.setdefault(sid, 0.0)
    out["styles"] = {sid: round(v, 2) for sid, v in styles.items()}
    return out


def _param_tags(base: dict, keys) -> dict[str, str]:
    out = {}
    for k in keys:
        if k == "styles":
            out["STYLE"] = _param_tag("STYLE", base["styles"])
        elif k in PARAM_TAG_NAMES:
            out[PARAM_TAG_NAMES[k]] = _param_tag(PARAM_TAG_NAMES[k], base[k])
    return out


def _parse_tag_number(tag: str) -> float | None:
    m = re.search(r"=\s*([-+]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][-+]?\d+)?)\s*\)\s*$", tag or "")
    if not m:
        return None
    try:
        return float(m.group(1))
    except ValueError:
        return None


def _rebase_controls(body: dict, old_base: dict, new_base: dict, keys) -> bool:
    """Move block-level control tags from old_base to new_base, keeping overrides.

    Controls are stateful: a tag persists until a later tag of the same kind.
    When `param` changes the block baseline, a tag equal to the old baseline is
    a baseline/restore tag and must follow the new value.  A tag whose value
    differs is a per-phrase override and stays.  For STYLE the comparison is
    done per component (J/A/S/C) so changing a global style does not wipe a
    local override on another style.
    """
    keys = set(keys)
    scalar_kinds = {PARAM_TAG_NAMES[k] for k in keys if k in PARAM_TAG_NAMES}
    change_styles = "styles" in keys
    if not scalar_kinds and not change_styles:
        return False
    old_styles = old_base.get("styles") or {}
    new_styles = new_base.get("styles") or {}
    changed = False
    for sent in body.get("sentences") or []:
        for c in sent.get("controls") or []:
            tags = c.get("tags") or []
            for i, tag in enumerate(list(tags)):
                kind = _tag_kind(tag)
                if kind in scalar_kinds:
                    key = {"VOLUME": "volume", "RATE": "speed",
                           "PITCH": "pitch", "EMPH": "emph"}[kind]
                    old_v = float(old_base[key])
                    new_v = float(new_base[key])
                    if math.isclose(old_v, new_v, rel_tol=0.0, abs_tol=1e-12):
                        continue
                    value = _parse_tag_number(tag)
                    if value is not None and math.isclose(value, old_v, rel_tol=0.0, abs_tol=1e-9):
                        new_tag = _param_tag(kind, new_v)
                        if new_tag != tag:
                            tags[i] = new_tag
                            changed = True
                elif change_styles and kind == "STYLE":
                    parsed = _parse_style_tag(tag)
                    if not parsed:
                        continue
                    result = {}
                    sids = list(dict.fromkeys(list(old_styles) + list(new_styles) + list(parsed)))
                    for sid in sids:
                        old_s = float(old_styles.get(sid, 0.0))
                        new_s = float(new_styles.get(sid, old_s))
                        if sid in parsed and not math.isclose(parsed[sid], old_s, rel_tol=0.0, abs_tol=1e-9):
                            result[sid] = parsed[sid]       # local override stays
                        else:
                            result[sid] = new_s             # follows new baseline
                    new_tag = _format_style_tag(result)
                    if new_tag != tag:
                        tags[i] = new_tag
                        changed = True
    return changed


# ---------------------------------------------------------------------------
# characters / voices
# ---------------------------------------------------------------------------

def load_characters() -> list[dict]:
    try:
        raw = json.loads(CHARACTERS_FILE.read_text(encoding="utf-8-sig"))
    except FileNotFoundError as exc:
        raise Aiv2Error("E_CHARACTERS", f"characters file not found: {CHARACTERS_FILE}") from exc
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise Aiv2Error("E_CHARACTERS", f"cannot read characters file {CHARACTERS_FILE}: {exc}") from exc
    if not isinstance(raw, dict):
        raise Aiv2Error("E_CHARACTERS", "characters file must contain a JSON object")
    entries = raw.get("characters") or []
    if not isinstance(entries, list):
        raise Aiv2Error("E_CHARACTERS", "characters must be a list")
    out = []
    for c in entries:
        if not isinstance(c, dict):
            continue
        voice = c.get("voice")
        name = c.get("name")
        if not (isinstance(voice, str) and isinstance(name, str)):
            continue
        try:
            tuning = c.get("tuning") or {}
            defaults = {k: float(tuning.get(k, 1.0)) for k in PARAM_KEYS}
            defaults["speed"] = float(tuning.get("speed", defaults["speed"]))
            styles = {}
            for st in tuning.get("styles", []) or []:
                sid = st.get("id")
                if isinstance(sid, str):
                    styles[sid] = float(st.get("value", 0.0))
            defaults["styles"] = styles
        except (TypeError, ValueError, AttributeError) as exc:
            raise Aiv2Error("E_CHARACTERS", f"invalid character entry {name!r}: {exc}") from exc
        alias = None
        if voice.lower().startswith("kotonoha"):
            alias = voice[8:].split("_", 1)[0].lower()
        out.append({
            "name": name,
            "voice": voice,
            "engine": c.get("engine", "AITalk"),
            "alias": alias,
            "defaults": defaults,
            "raw_tuning": tuning,
        })
    if not out:
        raise Aiv2Error("E_CHARACTERS", "no characters are installed")
    return out


def resolve_voice(spec: str, characters: list[dict] | None = None) -> dict:
    if not isinstance(spec, str) or not spec.strip():
        raise Aiv2Error("E_VOICE", "voice must be a non-empty string")
    chars = characters or load_characters()
    s = spec.strip()
    low = s.casefold()
    for c in chars:
        keys = [c["name"], c["voice"]]
        if c.get("alias"):
            keys.append(c["alias"])
        if any(low == k.casefold() for k in keys):
            return c
    # allow lowering the parentheses for names such as 琴葉 茜(NV)
    for c in chars:
        if low == re.sub(r"[\s()（）]", "", c["name"]).casefold():
            return c
    names = ", ".join(f"{c['name']} ({c.get('alias') or c['voice']})" for c in chars)
    raise Aiv2Error("E_VOICE", f"unknown voice {spec!r}; installed: {names}")


def character_for_block(block: dict, characters: list[dict]) -> dict:
    name = block.get("character")
    voice = (block.get("characterForReconstruction") or {}).get("voice")
    for c in characters:
        if name and c["name"] == name:
            return c
        if voice and c["voice"] == voice:
            return c
    if isinstance(voice, str) and voice:
        # Still usable: custom/not-in-vpcx voice. Defaults fall back to 1.0.
        return {"name": name or voice, "voice": voice, "alias": None,
                "defaults": {"volume": 1.0, "speed": 1.0, "pitch": 1.0, "emph": 1.0,
                             "styles": {}}, "raw_tuning": {}}
    raise Aiv2Error("E_VOICE", f"cannot determine the voice of block {block.get('character')!r}")


# ---------------------------------------------------------------------------
# project JSON
# ---------------------------------------------------------------------------

def load_project(path: str | Path) -> dict:
    p = Path(path)
    try:
        doc = json.loads(p.read_text(encoding="utf-8-sig"))
    except FileNotFoundError as exc:
        raise Aiv2Error("E_PROJECT_NOT_FOUND", f"project not found: {p}") from exc
    except (OSError, UnicodeDecodeError) as exc:
        raise Aiv2Error("E_PROJECT", f"cannot read project {p}: {exc}") from exc
    except json.JSONDecodeError as exc:
        raise Aiv2Error("E_PROJECT", f"not a JSON project: {p}: {exc}") from exc
    if not isinstance(doc, dict) or not isinstance(doc.get("textblocks"), list):
        raise Aiv2Error("E_PROJECT", f"not an A.I.VOICE2 project (missing textblocks): {p}")
    return doc


def save_project(doc: dict, path: str | Path) -> None:
    p = Path(path)
    text = json.dumps(doc, ensure_ascii=False, separators=(",", ":"))
    tmp = p.with_name(p.name + ".tmp-aiv2")
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, p)
    except OSError as exc:
        raise Aiv2Error("E_OUTPUT", f"cannot write project {p}: {exc}") from exc
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass


def project_imkana_wrapper(block: dict):
    """Return the parsed imkana wrapper object from a textblock (or None)."""
    raw = block.get("imkana")
    if raw is None:
        return None
    if isinstance(raw, str):
        try:
            return json.loads(raw)
        except json.JSONDecodeError as exc:
            raise Aiv2Error("E_IMKANA", f"textblock imkana is not JSON: {exc}") from exc
    return raw


def store_imkana(block: dict, wrapper: dict) -> None:
    block["imkana"] = json.dumps(wrapper, ensure_ascii=False, separators=(",", ":"))


def diff_detail_from_body(body: dict) -> dict:
    """Mirror the editor's tuning.diffDetail enough for a freshly compiled block."""
    sentence_list = []
    for sent in body.get("sentences", []) or []:
        timeline = sent.get("timeline", []) or []
        accents = sent.get("accents", []) or []
        accent_list = []
        for i, acc in enumerate(accents):
            begin = int(acc.get("begin", 0))
            end = int(accents[i + 1].get("begin", len(timeline))) if i + 1 < len(accents) else len(timeline)
            moras = []
            for j in range(begin, min(end, len(timeline))):
                it = timeline[j]
                if it.get("type") == "mora":
                    moras.append({"mora": it.get("mora", ""), "parameter": {"styles": {}}})
            accent_list.append({"moraList": moras})
        sentence_list.append({"accentList": accent_list})
    return {"sentenceList": sentence_list}


def _param_number(value, name: str) -> float:
    if isinstance(value, bool):
        raise Aiv2Error("E_PARAM", f"{name} must be a number")
    try:
        return float(value)
    except (TypeError, ValueError) as exc:
        raise Aiv2Error("E_PARAM", f"{name} must be a number") from exc


def _resolved_params(character: dict, volume=None, speed=None, pitch=None, emph=None, styles=None) -> dict:
    d = character["defaults"]
    out = {
        "volume": d["volume"] if volume is None else _param_number(volume, "volume"),
        "speed": d["speed"] if speed is None else _param_number(speed, "speed"),
        "pitch": d["pitch"] if pitch is None else _param_number(pitch, "pitch"),
        "emph": d["emph"] if emph is None else _param_number(emph, "emph"),
    }
    for k in PARAM_KEYS:
        if not math.isfinite(out[k]) or not (-1000.0 < out[k] < 1000.0):
            raise Aiv2Error("E_PARAM", f"{k} must be a finite number between -1000 and 1000")
    st = dict(d.get("styles") or {})
    if styles is not None:
        if not isinstance(styles, dict):
            raise Aiv2Error("E_PARAM", "styles must be a JSON object of id -> number")
        for sid, v in styles.items():
            if sid not in st:
                raise Aiv2Error("E_PARAM", f"unknown style id {sid!r}; known: {list(st)}")
            v = _param_number(v, f"style {sid}")
            if not math.isfinite(v):
                raise Aiv2Error("E_PARAM", f"style {sid} must be finite")
            if not (0.0 <= v <= 1.0):
                raise Aiv2Error("E_PARAM", f"style {sid} must be between 0 and 1")
            st[sid] = round(v, 2)
    out["styles"] = st
    return out


def _slider_from_params(p: dict) -> dict:
    return {
        "volume": p["volume"], "speed": p["speed"], "pitch": p["pitch"], "emph": p["emph"],
        "styles": {sid: {"name": STYLE_NAMES.get(sid, sid), "value": float(v)}
                   for sid, v in p["styles"].items()},
    }


def _voice_effects_from_character(character: dict) -> dict:
    raw = character.get("raw_tuning") or {}
    out = {
        "volume": float(raw.get("volume", 1.0)),
        "rate": float(raw.get("speed", 1.0)),
        "pitch": float(raw.get("pitch", 1.0)),
        "emph": float(raw.get("emph", 1.0)),
        "middlePause": float(raw.get("middlePause", 149.0)),
        "longPause": float(raw.get("longPause", 373.0)),
        "eosPause": float(raw.get("sentencePause", 803.0)),
    }
    for st in raw.get("styles", []) or []:
        sid = st.get("id")
        if isinstance(sid, str):
            out[f"style:{sid}"] = float(st.get("value", 0.0))
    return {"voice": character["voice"], "voiceEffects": out}


def build_block(session, *, text: str, character: dict, volume=None, speed=None, pitch=None,
                emph=None, styles=None, language: str = "standard",
                encoding: str = "plain") -> dict:
    """Compile one text block via the engine and return a textblock dict."""
    if not isinstance(text, str) or not text.strip():
        raise Aiv2Error("E_TEXT", "block text must be a non-empty string")
    language = check_language(language, "E_ARG")
    p = _resolved_params(character, volume, speed, pitch, emph, styles)
    wrapper = session.compile_text(
        text, character["voice"], language,
        volume=p["volume"], rate=p["speed"], pitch=p["pitch"], emphasis=p["emph"], styles=p["styles"],
    )
    body = wrapper["body"]
    if encoding == "basic":
        wrapper = session.make_wrapper(body, "basic", header=wrapper.get("header"))
    elif encoding != "plain":
        raise Aiv2Error("E_PARAM", "encoding must be plain or basic")
    block = {
        "engine": "AITalk",
        "character": character["name"],
        "text": text,
        "imkana": json.dumps(wrapper, ensure_ascii=False, separators=(",", ":")),
        "tuning": {"slider": _slider_from_params(p),
                   "diffDetail": diff_detail_from_body(body)},
        "characterForReconstruction": _voice_effects_from_character(character),
    }
    if language != "standard":
        block["language"] = language
    return block


def make_project(blocks: list[dict], version: str = "3.1") -> dict:
    return {"version": version, "textblocks": blocks}


# ---------------------------------------------------------------------------
# inspect summary
# ---------------------------------------------------------------------------

def _silence_ms_at(sent: dict, position: int) -> int | None:
    """Sum of (SILENCE msec=N) tags at one control position, or None."""
    total = 0
    found = False
    for c in sent.get("controls") or []:
        if not isinstance(c, dict) or int(c.get("position", -1)) != position:
            continue
        for tag in c.get("tags") or []:
            if isinstance(tag, str) and "SILENCE" in tag:
                m = re.search(r"msec=(\d+)", tag)
                if m:
                    total += int(m.group(1))
                    found = True
    return total if found else None


def _end_pause_position(timeline: list) -> int | None:
    """Control position used by the editor's EOS pause (last item before eos)."""
    if not timeline:
        return None
    pos = len(timeline) - 1
    last = timeline[pos]
    if isinstance(last, dict) and last.get("type") == "pause" and last.get("pause") == "eos":
        pos -= 1
    return pos if pos >= 0 else None


def summarize_body(body: dict, text: str = "") -> dict:
    """Compact, indexed view for an agent (does not mutate body)."""
    out_sentences = []
    for si, sent in enumerate(body.get("sentences", []) or []):
        timeline = sent.get("timeline", []) or []
        accents = sent.get("accents", []) or []
        pretty_tl = []
        for i, it in enumerate(timeline):
            t = dict(it)
            t["index"] = i
            pretty_tl.append(t)
        pretty_acc = []
        mora_no = 0
        for ai, acc in enumerate(accents):
            begin = int(acc.get("begin", 0))
            end = int(accents[ai + 1].get("begin", len(timeline))) if ai + 1 < len(accents) else len(timeline)
            moras = [it.get("mora") for it in timeline[begin:end] if it.get("type") == "mora"]
            x = dict(acc)
            x["index"] = ai
            x["moraStart"] = begin
            x["moras"] = moras
            x["moraText"] = "".join(m for m in moras if m)
            pretty_acc.append(x)
        eos_raw = sent.get("eos")
        end_pos = _end_pause_position(timeline)
        out_sentences.append({
            "index": si,
            "bos": sent.get("bos"),
            "eos": eos_raw,
            "ending": ENDING_NAMES.get(eos_raw) if isinstance(eos_raw, str) else None,
            "start_pause_ms": _silence_ms_at(sent, 0),
            "end_pause_ms": _silence_ms_at(sent, end_pos) if end_pos is not None else None,
            "timeline": pretty_tl,
            "accents": pretty_acc,
            "controls": copy.deepcopy(sent.get("controls") or []),
        })
    return {"sentences": out_sentences}


# ---------------------------------------------------------------------------
# verified edit operations
# ---------------------------------------------------------------------------

def _as_int(v, name: str) -> int:
    if isinstance(v, bool) or not isinstance(v, int):
        raise Aiv2Error("E_OP", f"{name} must be an integer")
    return v


def _sent(body: dict, si: int) -> dict:
    ss = body.get("sentences") or []
    if not (0 <= si < len(ss)):
        raise Aiv2Error("E_OP", f"sentence index {si} out of range (0..{len(ss) - 1})")
    return ss[si]


def _pick_i(v, name: str) -> int:
    return _as_int(v, name)


def _pause_msec(value) -> int:
    """Validate an explicit pause length without silently truncating a float."""
    if isinstance(value, bool):
        raise Aiv2Error("E_OP", "pause ms must be an integer")
    if isinstance(value, int):
        ms = value
    elif isinstance(value, str) and re.fullmatch(r"[+-]?\d+", value.strip()):
        ms = int(value.strip())
    else:
        raise Aiv2Error("E_OP", "pause ms must be an integer")
    if not (80 <= ms <= 120000):
        raise Aiv2Error("E_OP", "pause ms must be 80..120000 (the editor's dialog range)")
    return ms


def _remove_silence_at(sent: dict, boundary: int) -> bool:
    removed = False
    controls = _controls_list(sent)
    kept = []
    for c in controls:
        if c.get("position") == boundary:
            tags = c.get("tags", []) or []
            new = [t for t in tags if _tag_kind(t) != "SILENCE"]
            if len(new) != len(tags):
                removed = True
                c["tags"] = new
            if not c.get("tags"):
                continue
        kept.append(c)
    sent["controls"] = kept
    return removed


def _add_silence_at(sent: dict, boundary: int, ms: int) -> None:
    controls = _controls_list(sent)
    for c in controls:
        if c.get("position") == boundary:
            _tags_list(c).append(f"(SILENCE msec={ms})")
            return
    controls.append({"position": boundary, "tags": [f"(SILENCE msec={ms})"]})
    controls.sort(key=lambda c: int(c.get("position", 0)))


def _set_pause(sent: dict, before: int, kind: str, ms: int | None) -> str:
    """Set/remove a pause before accent phrase `before` (1-based index into accents)."""
    accents = sent.get("accents", []) or []
    timeline = sent.get("timeline", []) or []
    if not (1 <= before < len(accents)):
        raise Aiv2Error("E_OP", f"before_accent must be 1..{len(accents) - 1} (cannot target sentence start)")
    acc = accents[before]
    b = int(acc.get("begin", 0))
    if not (0 < b <= len(timeline)):
        raise Aiv2Error("E_OP", f"accent phrase {before} has invalid begin {b}")
    # find the existing explicit pause token just before this accent phrase
    token_idx = b - 1 if b > 0 and timeline[b - 1].get("type") == "pause" else None
    boundary = token_idx if token_idx is not None else b
    # Only explicit short/long tokens are removed here. A pause that is the last
    # element (eos) cannot be in this position because an accent follows.
    if token_idx is not None:
        timeline.pop(token_idx)
        for a in accents:
            if int(a.get("begin", 0)) > token_idx:
                a["begin"] = int(a["begin"]) - 1
        for c in sent.get("controls", []) or []:
            if int(c.get("position", 0)) > token_idx:
                c["position"] = int(c["position"]) - 1
    # If an arbitrary pause had been placed at this boundary, drop its tags.
    _remove_silence_at(sent, boundary)

    prev = accents[before - 1]
    if kind == "none":
        prev["bound"] = "|0"
        return boundary
    if kind == "any":
        if ms is None:
            raise Aiv2Error("E_OP", "pause kind 'any' requires ms")
        ms = _pause_msec(ms)
        _add_silence_at(sent, boundary, ms)
        prev["bound"] = "$2"
        return boundary
    if kind not in ("short", "long"):
        raise Aiv2Error("E_OP", f"unknown pause kind {kind!r}; use short, long, any, none")
    token = "_1" if kind == "short" else "_2"
    timeline.insert(boundary, {"type": "pause", "pause": token})
    # Inserting the token shifts every later beginning and control position.
    for a in accents:
        if int(a.get("begin", 0)) >= boundary:
            a["begin"] = int(a["begin"]) + 1
    for c in sent.get("controls", []) or []:
        if int(c.get("position", 0)) >= boundary:
            c["position"] = int(c["position"]) + 1
    prev["bound"] = "$1" if kind == "short" else "$2"
    return boundary


def _op_accent(body: dict, op: dict) -> dict:
    si = _pick_i(op.get("sentence", 0), "sentence")
    ai = _pick_i(op.get("accent"), "accent")
    sent = _sent(body, si)
    accents, moras = _accent_span(sent, ai)
    if "up" not in op and "accentUp" not in op:
        raise Aiv2Error("E_OP", "accent op needs 'up' (new accentUp value)")
    new_up = _pick_i(op.get("up", op.get("accentUp")), "up")
    acc = accents[ai]
    if not (0 <= new_up <= moras):
        raise Aiv2Error("E_OP", f"up must be 0..{moras} for this accent phrase")
    old = acc.get("accentUp")
    old_down = acc.get("accentDown", 0)
    down = int(old_down or 0)
    if new_up == 0:
        down = 0
    elif down != 0 and new_up > down:
        raise Aiv2Error("E_OP", "up must not exceed accentDown (0 means no downstep)")
    acc["accentUp"] = new_up
    acc["accentDown"] = down
    out = {"type": "accent", "sentence": si, "accent": ai, "accentUp": [old, new_up]}
    if down != int(old_down or 0):
        out["accentDown"] = [old_down, down]
    return out


def _accent_span(sent: dict, ai: int) -> tuple[list, int]:
    """Return this accent phrase's mora count, validating its index."""
    accents = sent.get("accents") or []
    if not (0 <= ai < len(accents)):
        raise Aiv2Error("E_OP", f"accent index {ai} out of range (0..{len(accents) - 1})")
    timeline = sent.get("timeline") or []
    begin = int(accents[ai].get("begin", 0))
    end = (int(accents[ai + 1].get("begin", len(timeline)))
           if ai + 1 < len(accents) else len(timeline))
    moras = sum(1 for it in timeline[begin:end] if it.get("type") == "mora")
    return accents, moras


def _op_accent_down(body: dict, op: dict) -> dict:
    """Set accentDown (1-based index of the last high-pitch mora)."""
    si = _pick_i(op.get("sentence", 0), "sentence")
    ai = _pick_i(op.get("accent"), "accent")
    if "down" not in op and "accentDown" not in op:
        raise Aiv2Error("E_OP", "accent_down op needs 'down' (new accentDown value)")
    new_down = _pick_i(op.get("down", op.get("accentDown")), "down")
    sent = _sent(body, si)
    accents, moras = _accent_span(sent, ai)
    acc = accents[ai]
    up = int(acc.get("accentUp", 0))
    if not (0 <= new_down <= moras):
        raise Aiv2Error("E_OP", f"down must be 0..{moras} for this accent phrase")
    if up == 0 and new_down != 0:
        raise Aiv2Error("E_OP", "down must be 0 when accentUp is 0")
    if new_down != 0 and up > new_down:
        raise Aiv2Error("E_OP", "down must be 0 or >= accentUp")
    old = acc.get("accentDown")
    acc["accentDown"] = new_down
    return {"type": "accent_down", "sentence": si, "accent": ai,
            "accentDown": [old, new_down]}


def _op_bound(body: dict, op: dict) -> dict:
    """Edit one accent phrase's raw bound marker without touching timeline/controls.

    Useful for restore/testing; normal pause changes should use the pause op,
    which keeps the token and SILENCE controls consistent with bound.
    """
    si = _pick_i(op.get("sentence", 0), "sentence")
    ai = _pick_i(op.get("accent"), "accent")
    if "value" not in op and "bound" not in op:
        raise Aiv2Error("E_OP", "bound op needs 'value' (or 'bound')")
    value = op.get("value", op.get("bound"))
    if not isinstance(value, str) or not BOUND_RE.match(value):
        raise Aiv2Error("E_OP", "bound must be |, / or $ followed by 0, 1 or 2")
    sent = _sent(body, si)
    accents, _ = _accent_span(sent, ai)
    acc = accents[ai]
    old = acc.get("bound")
    acc["bound"] = value
    return {"type": "bound", "sentence": si, "accent": ai,
            "bound": [old, value], "raw_only": True}


def _op_pause(body: dict, op: dict) -> dict:
    si = _pick_i(op.get("sentence", 0), "sentence")
    if "at" in op:
        return _op_edge_pause(body, op, si)
    if "before_accent" not in op:
        raise Aiv2Error("E_OP", "pause op needs before_accent or at")
    before = _pick_i(op["before_accent"], "before_accent")
    kind = op.get("kind")
    if not isinstance(kind, str):
        raise Aiv2Error("E_OP", "pause op needs kind: short, long, any or none")
    sent = _sent(body, si)
    boundary = _set_pause(sent, before, kind.lower(), op.get("ms"))
    return {"type": "pause", "sentence": si, "before_accent": before, "kind": kind.lower(),
            "boundary": boundary, **({"ms": int(op["ms"])} if kind.lower() == "any" else {})}


def _op_edge_pause(body: dict, op: dict, si: int) -> dict:
    """Pause at the very start (BOS) or end (EOS) of a sentence."""
    at = op.get("at")
    if not isinstance(at, str) or at.lower() not in ("start", "end"):
        raise Aiv2Error("E_OP", "pause at must be 'start' or 'end'")
    at = at.lower()
    if "before_accent" in op:
        raise Aiv2Error("E_OP", "pause op needs either before_accent or at, not both")
    kind = op.get("kind")
    if not isinstance(kind, str):
        raise Aiv2Error("E_OP", "pause op needs kind: any or none for sentence edges")
    kind = kind.lower()
    if kind not in ("any", "none"):
        raise Aiv2Error("E_OP", "sentence edge pause supports kind 'any' or 'none' only")
    sent = _sent(body, si)
    timeline = sent.get("timeline") or []
    if not timeline:
        raise Aiv2Error("E_OP", f"sentence {si} has an empty timeline")
    if at == "start":
        position = 0
    else:
        position = _end_pause_position(timeline)
        if position is None:
            raise Aiv2Error("E_OP", f"sentence {si} has no mora for an end pause")
    ms = None
    if kind == "any":
        raw_ms = op.get("ms")
        if raw_ms is None:
            raise Aiv2Error("E_OP", "pause kind 'any' requires ms")
        ms = _pause_msec(raw_ms)
    _remove_silence_at(sent, position)
    out = {"type": "pause", "sentence": si, "at": at, "kind": kind, "position": position}
    if kind == "any":
        _add_silence_at(sent, position, ms)
        out["ms"] = ms
    return out


def _op_ending(body: dict, op: dict) -> dict:
    """Set the sentence-ending tone (the editor's 語尾 mark)."""
    si = _pick_i(op.get("sentence", 0), "sentence")
    sent = _sent(body, si)
    typ = op.get("type")
    if not isinstance(typ, str) or typ.lower() not in ENDING_CODES:
        raise Aiv2Error("E_OP", "ending type must be normal, question, call or assertion")
    typ = typ.lower()
    old = sent.get("eos")
    sent["eos"] = ENDING_CODES[typ]
    return {"type": "ending", "sentence": si, "ending": typ,
            "eos": [old, sent["eos"]]}


def _op_mora(body: dict, op: dict) -> dict:
    """Edit one mora's reading or devoice state without touching indexes."""
    si = _pick_i(op.get("sentence", 0), "sentence")
    sent = _sent(body, si)
    timeline = sent.get("timeline") or []
    idx = _pick_i(op.get("index"), "index")
    if not (0 <= idx < len(timeline)):
        raise Aiv2Error("E_OP", f"timeline index {idx} out of range (0..{len(timeline) - 1})")
    item = timeline[idx]
    if not isinstance(item, dict) or item.get("type") != "mora":
        raise Aiv2Error("E_OP", f"timeline index {idx} is not a mora")
    new_mora = None
    new_devoice = None
    if "mora" in op:
        value = op["mora"]
        if not isinstance(value, str) or not KANA_RE.match(value):
            raise Aiv2Error("E_OP", "mora must be a non-empty katakana string")
        new_mora = value
    if "devoice" in op:
        value = op["devoice"]
        if not isinstance(value, str) or value.lower() not in DEVOICE_CODES:
            raise Aiv2Error("E_OP", "devoice must be auto, voiced or unvoiced")
        new_devoice = DEVOICE_CODES[value.lower()]
    if new_mora is None and new_devoice is None:
        raise Aiv2Error("E_OP", "mora op needs mora or devoice")
    changed = {}
    if new_mora is not None:
        changed["mora"] = [item.get("mora"), new_mora]
        item["mora"] = new_mora
    if new_devoice is not None:
        changed["devoice"] = [item.get("devoice"), new_devoice]
        item["devoice"] = new_devoice
    return {"type": "mora", "sentence": si, "index": idx, "changed": changed}


def _op_accent_split(body: dict, op: dict) -> dict:
    """Split one accent phrase before timeline index `at`."""
    si = _pick_i(op.get("sentence", 0), "sentence")
    ai = _pick_i(op.get("accent"), "accent")
    at = _pick_i(op.get("at"), "at")
    sent = _sent(body, si)
    timeline = sent.get("timeline") or []
    accents = sent.get("accents") or []
    if not (0 <= ai < len(accents)):
        raise Aiv2Error("E_OP", f"accent index {ai} out of range (0..{len(accents) - 1})")
    begin = int(accents[ai].get("begin", 0))
    end = (int(accents[ai + 1].get("begin", len(timeline)))
           if ai + 1 < len(accents) else len(timeline))
    if not (begin < at < end):
        raise Aiv2Error("E_OP", f"split point must be inside accent phrase {ai} ({begin}..{end - 1})")
    if not (0 <= at < len(timeline)) or timeline[at].get("type") != "mora":
        raise Aiv2Error("E_OP", f"split point {at} is not a mora")
    if at > 0 and timeline[at - 1].get("type") == "pause":
        raise Aiv2Error("E_OP", "cannot split next to an explicit pause token")
    first_moras = sum(1 for it in timeline[begin:at] if it.get("type") == "mora")
    if first_moras <= 0:
        raise Aiv2Error("E_OP", "split would leave the first accent phrase empty")
    old_up = int(accents[ai].get("accentUp", 0))
    old_down = int(accents[ai].get("accentDown", 0) or 0)
    new_up = min(old_up, first_moras)
    if new_up == 0:
        new_down = 0
    elif old_down:
        new_down = min(old_down, first_moras)
    else:
        new_down = 0
    clamped_up = new_up != old_up
    clamped_down = new_down != old_down
    accents[ai]["accentUp"] = new_up
    accents[ai]["accentDown"] = new_down
    old_bound = accents[ai].get("bound", "|0")
    new_acc = {"begin": at, "accentUp": 0, "accentDown": 0, "bound": old_bound}
    accents[ai]["bound"] = "|0"
    accents.insert(ai + 1, new_acc)
    return {"type": "accent_split", "sentence": si, "accent": ai, "at": at,
            "clamped_up": clamped_up, "clamped_down": clamped_down, "new_accent": ai + 1,
            "accentUp": [old_up, new_up], "accentDown": [old_down, new_down]}


def _op_accent_merge(body: dict, op: dict) -> dict:
    """Merge accent phrase ai+1 into ai; requires a pause-free boundary."""
    si = _pick_i(op.get("sentence", 0), "sentence")
    ai = _pick_i(op.get("accent"), "accent")
    sent = _sent(body, si)
    timeline = sent.get("timeline") or []
    accents = sent.get("accents") or []
    if not (0 <= ai < len(accents) - 1):
        raise Aiv2Error("E_OP", f"accent index {ai} cannot be merged; need 0..{len(accents) - 2}")
    boundary = int(accents[ai + 1].get("begin", 0))
    if str(accents[ai].get("bound", "|0")) != "|0":
        raise Aiv2Error("E_OP", "cannot merge across a pause boundary")
    if boundary > 0 and timeline[boundary - 1].get("type") == "pause":
        raise Aiv2Error("E_OP", "cannot merge across a pause token")
    if _silence_ms_at(sent, boundary) is not None:
        raise Aiv2Error("E_OP", "cannot merge across a SILENCE control tag")
    accents[ai]["bound"] = accents[ai + 1].get("bound", "|0")
    removed = accents.pop(ai + 1)
    return {"type": "accent_merge", "sentence": si, "accent": ai,
            "merged_accent": removed, "bound": accents[ai].get("bound")}


def _op_param(block: dict, body: dict, op: dict, character: dict | None = None) -> dict:
    slider = block.setdefault("tuning", {}).setdefault("slider", {})
    # Validate everything before mutating the block, then rebase the controls
    # from the old effective baseline to the new one.
    pending = {}
    for k in PARAM_KEYS:
        if k in op:
            pending[k] = _as_float(op[k], k)
    pending_styles = None
    if "styles" in op:
        checked = _checked_styles(op["styles"], block, character)
        if checked:
            pending_styles = checked
    if not pending and not pending_styles:
        raise Aiv2Error("E_OP", "param op changed nothing (use volume/speed/pitch/emph/styles)")
    old_base = _effective_base(block, character)
    changed = {}
    for k, v in pending.items():
        old = slider.get(k)
        slider[k] = v
        changed[k] = [old, v]
    if pending_styles:
        styles = slider.setdefault("styles", {})
        for sid, v in pending_styles.items():
            old_entry = styles.get(sid)
            if isinstance(old_entry, dict):
                old = old_entry.get("value")
                old_entry["value"] = v
            else:
                # Legacy/hand-written project may store a bare float.
                old = old_entry
                styles[sid] = {"name": STYLE_NAMES.get(sid, sid), "value": v}
            changed.setdefault("styles", {})[sid] = [old, v]
    new_base = _effective_base(block, character)
    keys = list(pending) + (["styles"] if pending_styles else [])
    synced = _rebase_controls(body, old_base, new_base, keys)
    return {"type": "param", "changed": changed, "synced_controls": synced}


def _ordered_controls(body: dict):
    """Yield (sentence_index, position, tag) in application order."""
    for si, sent in enumerate(body.get("sentences") or []):
        controls = sent.get("controls") or []
        for c in sorted(controls, key=lambda x: int(x.get("position", 0))):
            for tag in c.get("tags") or []:
                yield si, int(c.get("position", 0)), tag


def _parse_style_tag(tag: str) -> dict[str, float]:
    m = re.search(r'color="([^"]*)"', tag)
    out = {}
    if not m:
        return out
    for part in m.group(1).split(","):
        if ":" not in part:
            continue
        sid, val = part.split(":", 1)
        try:
            out[sid.strip()] = float(val)
        except ValueError:
            continue
    return out


def _control_tag_at(sent: dict, position: int, kind: str) -> str | None:
    for c in sent.get("controls") or []:
        if int(c.get("position", -1)) == position:
            for tag in c.get("tags") or []:
                if _tag_kind(tag) == kind:
                    return tag
    return None


def _op_phrase_param(block: dict, body: dict, op: dict, character: dict | None = None) -> dict:
    """Set parameter overrides for one accent phrase, restoring at the next one.

    Controls persist from their position onward in talkByImKana, so a phrase
    override is written at the phrase's first mora and the previous value is
    restored at the next accent phrase's first mora (unless that position
    already has its own explicit value).
    """
    si = _pick_i(op.get("sentence", 0), "sentence")
    if "accent" not in op and "phrase" not in op:
        raise Aiv2Error("E_OP", "phrase_param needs 'accent' (0-based accent phrase index)")
    ai = _pick_i(op.get("accent", op.get("phrase")), "accent")
    sent = _sent(body, si)
    accents = sent.get("accents") or []
    if not (0 <= ai < len(accents)):
        raise Aiv2Error("E_OP", f"accent index {ai} out of range (0..{len(accents) - 1})")
    target_pos = int(accents[ai].get("begin", 0))

    # Build the new values from the op, validating like the block-level param op.
    changed_keys = []
    new_values = {}
    for k in PARAM_KEYS:
        if k in op:
            new_values[k] = _as_float(op[k], k)
            changed_keys.append(k)
    new_styles = None
    if "styles" in op:
        new_styles = _checked_styles(op["styles"], block, character)
        if new_styles:
            changed_keys.append("styles")
    if not changed_keys:
        raise Aiv2Error("E_OP", "phrase_param needs volume/speed/pitch/emph/styles")

    # Effective values before this phrase. Controls are the source of truth;
    # tuning.slider supplies the starting state when no earlier tag exists.
    base = _effective_base(block, character)
    base_tags = _param_tags(base, changed_keys)
    previous: dict[str, str | None] = {}
    for k in PARAM_KEYS:
        if k not in new_values:
            continue
        kind = PARAM_TAG_NAMES[k]
        # A tag already at the target position is what we are replacing; it
        # becomes the value to restore after this phrase. Otherwise take the
        # last earlier tag (controls state carries across positions/sentences).
        prev_tag = _control_tag_at(sent, target_pos, kind)
        if prev_tag is None:
            for tsi, tpos, tag in _ordered_controls(body):
                if (tsi, tpos) >= (si, target_pos):
                    break
                if _tag_kind(tag) == kind:
                    prev_tag = tag
        previous[kind] = prev_tag or base_tags.get(kind)
    if new_styles:
        prev_tag = _control_tag_at(sent, target_pos, "STYLE")
        if prev_tag is None:
            for tsi, tpos, tag in _ordered_controls(body):
                if (tsi, tpos) >= (si, target_pos):
                    break
                if _tag_kind(tag) == "STYLE":
                    prev_tag = tag
        prev_styles = dict(base["styles"])
        if prev_tag:
            prev_styles.update(_parse_style_tag(prev_tag))
        merged = dict(prev_styles)
        merged.update(new_styles)
        new_values["styles"] = merged
        # Always restore a complete J/A/S/C tag, even if the inherited tag
        # from an older build was incomplete.
        previous["STYLE"] = _param_tag("STYLE", prev_styles)

    # Apply the new tags at the phrase start.
    for k, v in new_values.items():
        kind = PARAM_TAG_NAMES.get(k, "STYLE")
        _upsert_control_tag(sent, target_pos, _param_tag(kind, v))

    # Find the next accent phrase start where the old value should resume.
    next_si = next_pos = None
    if ai + 1 < len(accents):
        next_si, next_pos = si, int(accents[ai + 1].get("begin", 0))
    else:
        for j in range(si + 1, len(body.get("sentences") or [])):
            accs = body["sentences"][j].get("accents") or []
            if accs:
                next_si, next_pos = j, int(accs[0].get("begin", 0))
                break
    restores = []
    if next_si is not None:
        nsent = body["sentences"][next_si]
        # Controls are stateful across positions and sentences. Any explicit
        # tag between this phrase and the next accent phrase already owns the
        # state there, even in a sentence without accents; do not overwrite it.
        explicit = set()
        for j in range(si, next_si + 1):
            for c in body["sentences"][j].get("controls") or []:
                pos = int(c.get("position", 0))
                if (j, pos) <= (si, target_pos) or (j, pos) > (next_si, next_pos):
                    continue
                explicit.update(_tag_kind(t) for t in c.get("tags") or [])
        for kind, prev_tag in previous.items():
            if kind in explicit or prev_tag is None:
                continue
            _upsert_control_tag(nsent, next_pos, prev_tag)
            restores.append({"sentence": next_si, "position": next_pos, "tag": prev_tag})

    return {"type": "phrase_param", "sentence": si, "accent": ai,
            "position": target_pos, "changed": new_values,
            "restored_at": restores}


def _existing_block_params(block: dict) -> dict:
    """Read tuning.slider values, falling back to character defaults."""
    slider = ((block.get("tuning") or {}).get("slider") or {})
    styles = {}
    for sid, sv in (slider.get("styles") or {}).items():
        styles[sid] = float(sv.get("value", 0.0) if isinstance(sv, dict) else sv)
    return {
        "volume": float(slider["volume"]) if "volume" in slider else None,
        "speed": float(slider["speed"]) if "speed" in slider else None,
        "pitch": float(slider["pitch"]) if "pitch" in slider else None,
        "emph": float(slider["emph"]) if "emph" in slider else None,
        "styles": styles if styles else None,
    }


_BLOCK_FIELDS = {"engine", "character", "text", "imkana", "tuning",
                 "characterForReconstruction", "language"}


def _replace_block_content(block: dict, built: dict, *, keep_text_meta: bool = False) -> None:
    """Replace recompiled fields but keep unknown fields (and text-op Editor metadata)."""
    extras = {k: copy.deepcopy(v) for k, v in block.items() if k not in _BLOCK_FIELDS}
    old_cfr = copy.deepcopy(block.get("characterForReconstruction"))
    old_tuning = copy.deepcopy(block.get("tuning") or {})
    block.clear()
    block.update(extras)
    block.update(built)
    if keep_text_meta:
        built_cfr = built.get("characterForReconstruction") or {}
        if old_cfr is not None and old_cfr.get("voice") == built_cfr.get("voice"):
            block["characterForReconstruction"] = old_cfr
        for k, v in old_tuning.items():
            if k not in ("slider", "diffDetail"):
                block.setdefault("tuning", {})[k] = v


def _nonempty_sentence_indices(body: dict) -> list[int]:
    return [i for i, sent in enumerate(body.get("sentences") or [])
            if any(it.get("type") == "mora" for it in (sent.get("timeline") or []))]


def _slice_sentence_tuning(tuning: dict | None, all_count: int,
                           nonempty: list[int], idx: int, rank: int) -> dict:
    out = copy.deepcopy(tuning or {})
    dd = out.get("diffDetail")
    if dd is None:
        return out
    if not isinstance(dd, dict):
        raise Aiv2Error("E_OP", "tuning.diffDetail must be an object")
    sentences = dd.get("sentenceList")
    if sentences is None or sentences == []:
        return out
    if not isinstance(sentences, list):
        raise Aiv2Error("E_OP", "tuning.diffDetail.sentenceList must be a list")
    if len(sentences) == all_count:
        item = sentences[idx]
    elif len(sentences) == len(nonempty):
        item = sentences[rank]
    else:
        raise Aiv2Error("E_OP", "tuning.diffDetail.sentenceList does not match sentence count")
    dd["sentenceList"] = [copy.deepcopy(item)]
    return out


def _encode_block_body(session, wrapper: dict, body: dict, encoding: str = "keep") -> dict:
    header = wrapper.get("header") or {
        "contentType": "imkana", "version": [1, 0, 0], "encryption": "plain"}
    if encoding == "keep":
        enc = header.get("encryption", "plain")
    elif encoding in ("plain", "basic"):
        enc = encoding
    else:
        raise Aiv2Error("E_PARAM", "encoding must be keep, plain or basic")
    return session.make_wrapper(body, enc, header)


def split_block_by_sentence(block: dict, session, wrapper: dict | None = None,
                            body: dict | None = None, *, encoding: str = "keep") -> list[dict]:
    """Split one text block into one block per non-empty imkana sentence."""
    if wrapper is None:
        wrapper = project_imkana_wrapper(block)
    if wrapper is None:
        raise Aiv2Error("E_IMKANA", "block has no imkana; open it in the Editor once first")
    if body is None:
        body = session.decode_imkana(wrapper)
    sentences = body.get("sentences") or []
    nonempty = _nonempty_sentence_indices(body)
    texts = split_text_sentences(block.get("text", ""))
    if len(texts) != len(nonempty):
        raise Aiv2Error(
            "E_OP", f"block text has {len(texts)} sentence(s) but imkana has "
                     f"{len(nonempty)} non-empty sentence(s)")
    if len(texts) < 2:
        raise Aiv2Error("E_OP", "block has only one sentence; nothing to split")
    # A newline-only boundary disappears from stripped segments. Keep one on
    # the preceding segment so the split blocks can be merged back together.
    texts = list(texts)
    for i in range(len(texts) - 1):
        if split_text_sentences(texts[i] + texts[i + 1]) != [texts[i], texts[i + 1]]:
            texts[i] += "\n"
    language = block_language(block, body)
    base = copy.deepcopy(block)
    out = []
    for rank, idx in enumerate(nonempty):
        one_body = {k: copy.deepcopy(v) for k, v in body.items() if k != "sentences"}
        one_body["sentences"] = [copy.deepcopy(sentences[idx])]
        new_block = copy.deepcopy(base)
        new_block["text"] = texts[rank]
        new_block["language"] = language
        new_block["tuning"] = _slice_sentence_tuning(
            block.get("tuning"), len(sentences), nonempty, idx, rank)
        store_imkana(new_block, _encode_block_body(session, wrapper, one_body, encoding))
        out.append(new_block)
    return out


def _merge_block_tuning(t1: dict | None, t2: dict | None) -> dict:
    a = t1 or {}
    b = t2 or {}
    base_a = {k: v for k, v in a.items() if k != "diffDetail"}
    base_b = {k: v for k, v in b.items() if k != "diffDetail"}
    if base_a != base_b:
        raise Aiv2Error("E_OP", "cannot merge blocks with different tuning sliders")
    out = copy.deepcopy(a)
    dd1, dd2 = a.get("diffDetail"), b.get("diffDetail")
    if dd1 is None and dd2 is None:
        return out

    def detail_list(dd, side: int):
        if dd is None:
            return None
        if not isinstance(dd, dict):
            raise Aiv2Error("E_OP", f"block {side} diffDetail is not an object")
        sentences = dd.get("sentenceList")
        if sentences is None or sentences == []:
            return None
        if not isinstance(sentences, list):
            raise Aiv2Error("E_OP", f"block {side} diffDetail.sentenceList is not a list")
        return sentences

    s1, s2 = detail_list(dd1, 1), detail_list(dd2, 2)
    if s1 is None and s2 is None:
        if dd1 is not None:
            out["diffDetail"] = copy.deepcopy(dd1)
        elif dd2 is not None:
            out["diffDetail"] = copy.deepcopy(dd2)
        return out
    if s1 is None or s2 is None:
        raise Aiv2Error("E_OP", "cannot merge: only one block has diffDetail")
    new_dd = copy.deepcopy(dd1)
    new_dd["sentenceList"] = copy.deepcopy(s1) + copy.deepcopy(s2)
    out["diffDetail"] = new_dd
    return out


def merge_adjacent_blocks(block1: dict, block2: dict, session, *, encoding: str = "keep") -> dict:
    """Merge adjacent blocks when voice, language and slider/tuning scope match."""
    w1, w2 = project_imkana_wrapper(block1), project_imkana_wrapper(block2)
    if w1 is None or w2 is None:
        raise Aiv2Error("E_IMKANA", "both blocks need imkana to merge")
    b1, b2 = session.decode_imkana(w1), session.decode_imkana(w2)
    lang1, lang2 = block_language(block1, b1), block_language(block2, b2)
    if lang1 != lang2:
        raise Aiv2Error("E_OP", "cannot merge blocks with different languages")
    for key in sorted((set(block1) | set(block2)) - {"text", "imkana", "tuning", "language"}):
        if block1.get(key) != block2.get(key):
            raise Aiv2Error("E_OP", f"cannot merge blocks with different {key}")
    sentences1, sentences2 = b1.get("sentences") or [], b2.get("sentences") or []
    n1, n2 = len(sentences1), len(sentences2)
    dd1 = ((block1.get("tuning") or {}).get("diffDetail") or {}).get("sentenceList")
    dd2 = ((block2.get("tuning") or {}).get("diffDetail") or {}).get("sentenceList")
    if isinstance(dd1, list) and dd1 and len(dd1) != n1:
        raise Aiv2Error("E_OP", "block 1 diffDetail.sentenceList does not match sentence count")
    if isinstance(dd2, list) and dd2 and len(dd2) != n2:
        raise Aiv2Error("E_OP", "block 2 diffDetail.sentenceList does not match sentence count")
    t1, t2 = block1.get("text", ""), block2.get("text", "")
    parts1, parts2 = split_text_sentences(t1), split_text_sentences(t2)
    ne1, ne2 = len(_nonempty_sentence_indices(b1)), len(_nonempty_sentence_indices(b2))
    if len(parts1) != ne1 or len(parts2) != ne2:
        raise Aiv2Error("E_OP", "block text and imkana sentence counts do not match")
    merged_text = t1 + t2
    if split_text_sentences(merged_text) != parts1 + parts2:
        raise Aiv2Error("E_OP", "cannot merge: first block must end at a sentence boundary")
    if b1.get("metadata") != b2.get("metadata"):
        raise Aiv2Error("E_OP", "cannot merge blocks with different imkana metadata")
    body = copy.deepcopy(b1)
    body["sentences"] = copy.deepcopy(sentences1) + copy.deepcopy(sentences2)
    merged = copy.deepcopy(block1)
    merged["text"] = merged_text
    merged["language"] = lang1
    merged["tuning"] = _merge_block_tuning(block1.get("tuning"), block2.get("tuning"))
    store_imkana(merged, _encode_block_body(session, w1, body, encoding))
    return merged


def apply_ops(doc: dict, session, ops: list[dict], *, encoding: str = "keep") -> dict:
    """Apply ops in order; returns {applied:[...], touched_blocks:[...]}.

    encoding: keep | plain | basic.  With 'keep' each touched block keeps its
    original encryption mode.  Operations run on a working copy: if any op
    fails, `doc` is left unchanged (the CLI also only writes after success).
    """
    if not isinstance(ops, list) or not ops:
        raise Aiv2Error("E_OP", "ops must be a non-empty JSON list")
    if encoding not in ("keep", "plain", "basic"):
        raise Aiv2Error("E_PARAM", "encoding must be keep, plain or basic")
    working = copy.deepcopy(doc)
    if not isinstance(working.get("textblocks"), list):
        raise Aiv2Error("E_PROJECT", "project is missing a textblocks list")
    cache: dict[int, dict] = {}
    chars: list[dict] | None = None
    touched_ids: set[int] = set()
    log = []

    def get_chars() -> list[dict]:
        nonlocal chars
        if chars is None:
            try:
                chars = load_characters()
            except Aiv2Error as exc:
                # A param edit on projects whose slider has all keys can work
                # without the installed character table; treat it as empty and
                # let character_for_block fall back to block metadata.
                if exc.code != "E_CHARACTERS":
                    raise
                chars = []
        return chars

    def flush_cache() -> None:
        """Write pending decodes back to their blocks and drop index-keyed state."""
        for entry in list(cache.values()):
            enc = entry["orig_enc"] if encoding == "keep" else encoding
            header = entry["wrapper"].get("header") or {
                "contentType": "imkana", "version": [1, 0, 0]}
            wrapper = session.make_wrapper(entry["body"], enc, header)
            store_imkana(entry["block"], wrapper)
        cache.clear()

    def get_entry(bi: int, block: dict) -> dict:
        if bi not in cache:
            wrapper = project_imkana_wrapper(block)
            if wrapper is None:
                raise Aiv2Error("E_IMKANA", f"block {bi} has no imkana; open it in the Editor once first")
            body = session.decode_imkana(wrapper)
            cache[bi] = {"block": block, "wrapper": wrapper, "body": body,
                         "orig_enc": wrapper.get("header", {}).get("encryption", "plain")}
        return cache[bi]

    def reencode_block(block: dict) -> None:
        """Apply an explicit output encoding to one block that is not cached."""
        if encoding == "keep":
            return
        wrapper = project_imkana_wrapper(block)
        if wrapper is None:
            return
        body = session.decode_imkana(wrapper)
        store_imkana(block, _encode_block_body(session, wrapper, body, encoding))

    aliases = {
        "set_accent": "accent", "set_pause": "pause", "set_param": "param",
        "accent_param": "phrase_param", "set_phrase_param": "phrase_param",
        "eos": "ending", "sentence_end": "ending", "set_ending": "ending",
        "set_accent_down": "accent_down", "accentdown": "accent_down",
        "set_bound": "bound",
        "reading": "mora", "set_mora": "mora",
        "split_accent": "accent_split", "merge_accent": "accent_merge",
        "add_block": "block_add", "remove_block": "block_remove",
        "duplicate_block": "block_duplicate", "move_block": "block_move",
        "split_block": "block_split", "split_block_sentences": "block_split",
        "merge_block": "block_merge", "merge_blocks": "block_merge",
    }
    block_ops = ("block_add", "block_remove", "block_duplicate", "block_move",
                 "block_split", "block_merge")
    edit_ops = ("accent", "accent_down", "bound", "pause", "ending", "mora", "accent_split", "accent_merge",
                "param", "phrase_param", "text", "voice")

    for oi, op in enumerate(ops):
        if not isinstance(op, dict):
            raise Aiv2Error("E_OP", f"op #{oi} is not an object")
        name = str(op.get("op", "")).lower()
        name = aliases.get(name, name)
        if name not in block_ops and name not in edit_ops:
            raise Aiv2Error("E_OP", f"op #{oi}: unknown op {op.get('op')!r}")
        if name in block_ops:
            flush_cache()
            blocks = working["textblocks"]
            if name == "block_add":
                text = op.get("text")
                if not isinstance(text, str) or not text.strip():
                    raise Aiv2Error("E_OP", f"op #{oi}: block_add needs non-empty 'text'")
                if "voice" not in op:
                    raise Aiv2Error("E_OP", f"op #{oi}: block_add needs 'voice'")
                ch = resolve_voice(str(op["voice"]), get_chars())
                language = check_language(op.get("language", "standard"), "E_OP")
                at = _pick_i(op.get("at", len(blocks)), "at")
                if not (0 <= at <= len(blocks)):
                    raise Aiv2Error("E_OP", f"op #{oi}: at index {at} out of range (0..{len(blocks)})")
                params = {}
                for k in PARAM_KEYS:
                    if k in op:
                        params[k] = _as_float(op[k], k)
                if "styles" in op:
                    params["styles"] = _checked_styles(op["styles"], {}, ch)
                enc = encoding if encoding in ("plain", "basic") else "plain"
                built = build_block(session, text=text, character=ch, language=language,
                                    encoding=enc, **params)
                blocks.insert(at, built)
                touched_ids.add(id(built))
                log.append({"op": name, "type": "block_add", "block": at, "at": at,
                            "voice": ch["name"], "text": text, "language": language,
                            "recompiled": True})
                continue
            bi = _pick_i(op.get("block", 0), "block")
            if not (0 <= bi < len(blocks)):
                raise Aiv2Error("E_OP", f"op #{oi}: block index {bi} out of range")
            if name == "block_split":
                wrapper = project_imkana_wrapper(blocks[bi])
                if wrapper is None:
                    raise Aiv2Error("E_IMKANA", f"block {bi} has no imkana; open it in the Editor once first")
                body = session.decode_imkana(wrapper)
                new_blocks = split_block_by_sentence(
                    blocks[bi], session, wrapper, body, encoding=encoding)
                blocks[bi:bi + 1] = new_blocks
                for nb in new_blocks:
                    touched_ids.add(id(nb))
                log.append({"op": name, "type": "block_split", "block": bi, "at": bi,
                            "count": len(new_blocks),
                            "texts": [b.get("text") for b in new_blocks]})
                continue
            if name == "block_merge":
                if bi + 1 >= len(blocks):
                    raise Aiv2Error("E_OP", f"op #{oi}: block {bi} has no next block to merge")
                merged = merge_adjacent_blocks(
                    blocks[bi], blocks[bi + 1], session, encoding=encoding)
                blocks[bi:bi + 2] = [merged]
                touched_ids.add(id(merged))
                log.append({"op": name, "type": "block_merge", "block": bi,
                            "with": bi + 1, "text": merged.get("text")})
                continue
            if name == "block_remove":
                if len(blocks) <= 1:
                    raise Aiv2Error("E_OP", f"op #{oi}: cannot remove the last text block")
                removed = blocks.pop(bi)
                log.append({"op": name, "type": "block_remove", "block": bi,
                            "removed_character": removed.get("character")})
                continue
            if name == "block_duplicate":
                at = _pick_i(op.get("at", bi + 1), "at")
                if not (0 <= at <= len(blocks)):
                    raise Aiv2Error("E_OP", f"op #{oi}: at index {at} out of range (0..{len(blocks)})")
                dup = copy.deepcopy(blocks[bi])
                reencode_block(dup)
                blocks.insert(at, dup)
                touched_ids.add(id(dup))
                log.append({"op": name, "type": "block_duplicate", "block": bi, "at": at})
                continue
            if name == "block_move":
                to = _pick_i(op.get("to"), "to")
                if not (0 <= to < len(blocks)):
                    raise Aiv2Error("E_OP", f"op #{oi}: to index {to} out of range (0..{len(blocks) - 1})")
                moved = blocks.pop(bi)
                blocks.insert(to, moved)
                log.append({"op": name, "type": "block_move", "block": bi, "to": to})
                continue
        bi = _pick_i(op.get("block", 0), "block")
        blocks = working["textblocks"]
        if not (0 <= bi < len(blocks)):
            raise Aiv2Error("E_OP", f"op #{oi}: block index {bi} out of range")
        block = blocks[bi]
        entry = get_entry(bi, block)
        if name in ("text", "voice"):
            language = check_language(
                op.get("language", block_language(block, entry["body"])), "E_OP")
            if name == "text":
                new_text = op.get("text")
                if not isinstance(new_text, str) or not new_text.strip():
                    raise Aiv2Error("E_OP", f"op #{oi}: text op needs non-empty 'text'")
                ch = character_for_block(block, get_chars())
                params = _existing_block_params(block)
                new_ch = ch
            else:
                new_text = block.get("text", "")
                if not isinstance(new_text, str) or not new_text.strip():
                    raise Aiv2Error("E_OP", f"op #{oi}: block has no text to recompile")
                if "voice" not in op:
                    raise Aiv2Error("E_OP", f"op #{oi}: voice op needs 'voice'")
                new_ch = resolve_voice(str(op["voice"]), get_chars())
                # New character defaults, optionally overridden in the op.
                params = {"styles": None}
                for k in PARAM_KEYS:
                    if k in op:
                        params[k] = _as_float(op[k], k)
                if "styles" in op:
                    checked = _checked_styles(op["styles"], block, new_ch)
                    params["styles"] = checked or None
            # A text/voice op resets all tuning edits in this block by recompiling it.
            old_enc = entry["orig_enc"]
            built = build_block(
                session, text=new_text, character=new_ch,
                volume=params.get("volume"), speed=params.get("speed"),
                pitch=params.get("pitch"), emph=params.get("emph"),
                styles=params.get("styles"), language=language, encoding="plain")
            _replace_block_content(block, built, keep_text_meta=(name == "text"))
            new_wrapper = project_imkana_wrapper(block)
            cache[bi] = {"block": block, "wrapper": new_wrapper,
                         "body": new_wrapper["body"], "orig_enc": old_enc}
            log.append({"type": name, "block": bi, "text": new_text,
                        "voice": new_ch["name"], "language": language,
                        "recompiled": True})
            touched_ids.add(id(block))
            continue
        if name == "accent":
            r = _op_accent(entry["body"], op)
        elif name == "accent_down":
            r = _op_accent_down(entry["body"], op)
        elif name == "bound":
            r = _op_bound(entry["body"], op)
        elif name == "pause":
            r = _op_pause(entry["body"], op)
        elif name == "ending":
            r = _op_ending(entry["body"], op)
        elif name == "mora":
            r = _op_mora(entry["body"], op)
        elif name == "accent_split":
            r = _op_accent_split(entry["body"], op)
        elif name == "accent_merge":
            r = _op_accent_merge(entry["body"], op)
        elif name == "param":
            character = character_for_block(block, get_chars())
            r = _op_param(block, entry["body"], op, character)
        else:
            character = character_for_block(block, get_chars())
            if name != "phrase_param":
                raise Aiv2Error("E_OP", f"op #{oi}: unknown op {op.get('op')!r}")
            r = _op_phrase_param(block, entry["body"], op, character)
        r["op"] = name
        r["block"] = bi
        log.append(r)
        touched_ids.add(id(block))
    flush_cache()
    doc.clear()
    doc.update(working)
    final_blocks = working["textblocks"]
    touched_blocks = [i for i, b in enumerate(final_blocks) if id(b) in touched_ids]
    return {"applied": log, "touched_blocks": touched_blocks}


def slider_params(block: dict, character: dict) -> dict:
    """Effective engine parameters for rendering one block."""
    slider = ((block.get("tuning") or {}).get("slider") or {})
    d = character["defaults"]
    out = {
        "volume": float(slider.get("volume", d["volume"])),
        "rate": float(slider.get("speed", d["speed"])),
        "pitch": float(slider.get("pitch", d["pitch"])),
        "emphasis": float(slider.get("emph", d["emph"])),
    }
    st = dict(d.get("styles") or {})
    for sid, sv in (slider.get("styles") or {}).items():
        if isinstance(sv, dict):
            st[sid] = float(sv.get("value", 0.0))
        else:
            st[sid] = float(sv)
    out["styles"] = st
    return out
