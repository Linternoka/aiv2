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


# ---------------------------------------------------------------------------
# characters / voices
# ---------------------------------------------------------------------------

def load_characters() -> list[dict]:
    try:
        raw = json.loads(CHARACTERS_FILE.read_text(encoding="utf-8-sig"))
    except FileNotFoundError as exc:
        raise Aiv2Error("E_CHARACTERS", f"characters file not found: {CHARACTERS_FILE}") from exc
    out = []
    for c in raw.get("characters", []) or []:
        voice = c.get("voice")
        name = c.get("name")
        if not (isinstance(voice, str) and isinstance(name, str)):
            continue
        tuning = c.get("tuning") or {}
        defaults = {k: float(tuning.get(k, 1.0)) for k in PARAM_KEYS}
        defaults["speed"] = float(tuning.get("speed", defaults["speed"]))
        styles = {}
        for st in tuning.get("styles", []) or []:
            sid = st.get("id")
            if isinstance(sid, str):
                styles[sid] = float(st.get("value", 0.0))
        defaults["styles"] = styles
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
    except json.JSONDecodeError as exc:
        raise Aiv2Error("E_PROJECT", f"not a JSON project: {p}: {exc}") from exc
    if not isinstance(doc, dict) or not isinstance(doc.get("textblocks"), list):
        raise Aiv2Error("E_PROJECT", f"not an A.I.VOICE2 project (missing textblocks): {p}")
    return doc


def save_project(doc: dict, path: str | Path) -> None:
    p = Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(doc, ensure_ascii=False, separators=(",", ":"))
    tmp = p.with_name(p.name + ".tmp-aiv2")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, p)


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


def _resolved_params(character: dict, volume=None, speed=None, pitch=None, emph=None, styles=None) -> dict:
    d = character["defaults"]
    out = {
        "volume": d["volume"] if volume is None else float(volume),
        "speed": d["speed"] if speed is None else float(speed),
        "pitch": d["pitch"] if pitch is None else float(pitch),
        "emph": d["emph"] if emph is None else float(emph),
    }
    for k in PARAM_KEYS:
        if not math.isfinite(out[k]):
            raise Aiv2Error("E_PARAM", f"{k} must be finite")
    st = dict(d.get("styles") or {})
    if styles is not None:
        if not isinstance(styles, dict):
            raise Aiv2Error("E_PARAM", "styles must be a JSON object of id -> number")
        for sid, v in styles.items():
            if sid not in st:
                raise Aiv2Error("E_PARAM", f"unknown style id {sid!r}; known: {list(st)}")
            v = float(v)
            if not math.isfinite(v):
                raise Aiv2Error("E_PARAM", f"style {sid} must be finite")
            st[sid] = v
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
    return {
        "engine": "AITalk",
        "character": character["name"],
        "text": text,
        "imkana": json.dumps(wrapper, ensure_ascii=False, separators=(",", ":")),
        "tuning": {"slider": _slider_from_params(p),
                   "diffDetail": diff_detail_from_body(body)},
        "characterForReconstruction": _voice_effects_from_character(character),
    }


def make_project(blocks: list[dict], version: str = "3.1") -> dict:
    return {"version": version, "textblocks": blocks}


# ---------------------------------------------------------------------------
# inspect summary
# ---------------------------------------------------------------------------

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
        out_sentences.append({
            "index": si,
            "timeline": pretty_tl,
            "accents": pretty_acc,
            "controls": copy.deepcopy(sent.get("controls", [])),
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


def _remove_silence_at(sent: dict, boundary: int) -> bool:
    removed = False
    controls = sent.setdefault("controls", [])
    kept = []
    for c in controls:
        if c.get("position") == boundary:
            tags = c.get("tags", []) or []
            new = [t for t in tags if not (isinstance(t, str) and t.strip().startswith("(SILENCE") and "msec=" in t)]
            if len(new) != len(tags):
                removed = True
                c["tags"] = new
            if not c.get("tags"):
                continue
        kept.append(c)
    sent["controls"] = kept
    return removed


def _add_silence_at(sent: dict, boundary: int, ms: int) -> None:
    controls = sent.setdefault("controls", [])
    for c in controls:
        if c.get("position") == boundary:
            c.setdefault("tags", []).append(f"(SILENCE msec={ms})")
            return
    controls.append({"position": boundary, "tags": [f"(SILENCE msec={ms})"]})
    controls.sort(key=lambda c: int(c.get("position", 0)))


def _shift_indexes(sent: dict, boundary: int, delta: int, *, begin_ge: bool, ctrl_gt: bool) -> None:
    for a in sent.get("accents", []) or []:
        b = int(a.get("begin", 0))
        if (b >= boundary) if begin_ge else (b > boundary):
            a["begin"] = b + delta
    for c in sent.get("controls", []) or []:
        p = int(c.get("position", 0))
        if (p >= boundary) if ctrl_gt else (p > boundary):
            c["position"] = p + delta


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
        try:
            ms = int(ms)
        except (TypeError, ValueError) as exc:
            raise Aiv2Error("E_OP", "pause ms must be an integer") from exc
        if not (80 <= ms <= 120000):
            raise Aiv2Error("E_OP", "pause ms must be 80..120000 (the editor's dialog range)")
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
    accents = sent.get("accents", []) or []
    if not (0 <= ai < len(accents)):
        raise Aiv2Error("E_OP", f"accent index {ai} out of range (0..{len(accents) - 1})")
    if "up" not in op and "accentUp" not in op:
        raise Aiv2Error("E_OP", "accent op needs 'up' (new accentUp value)")
    new_up = _pick_i(op.get("up", op.get("accentUp")), "up")
    acc = accents[ai]
    begin = int(acc.get("begin", 0))
    end = int(accents[ai + 1].get("begin", len(sent.get("timeline", [])))) if ai + 1 < len(accents) else len(sent.get("timeline", []))
    moras = sum(1 for it in sent.get("timeline", [])[begin:end] if it.get("type") == "mora")
    if not (0 <= new_up <= moras):
        raise Aiv2Error("E_OP", f"up must be 0..{moras} for this accent phrase")
    old = acc.get("accentUp")
    acc["accentUp"] = new_up
    return {"type": "accent", "sentence": si, "accent": ai, "accentUp": [old, new_up]}


def _op_pause(body: dict, op: dict) -> dict:
    si = _pick_i(op.get("sentence", 0), "sentence")
    if "before_accent" not in op:
        raise Aiv2Error("E_OP", "pause op needs before_accent")
    before = _pick_i(op["before_accent"], "before_accent")
    kind = op.get("kind")
    if not isinstance(kind, str):
        raise Aiv2Error("E_OP", "pause op needs kind: short, long, any or none")
    sent = _sent(body, si)
    boundary = _set_pause(sent, before, kind.lower(), op.get("ms"))
    return {"type": "pause", "sentence": si, "before_accent": before, "kind": kind.lower(),
            "boundary": boundary, **({"ms": int(op["ms"])} if kind.lower() == "any" else {})}


def _op_param(block: dict, op: dict) -> dict:
    slider = block.setdefault("tuning", {}).setdefault("slider", {})
    changed = {}
    for k in PARAM_KEYS:
        if k in op:
            v = float(op[k])
            if not math.isfinite(v):
                raise Aiv2Error("E_OP", f"{k} must be finite")
            old = slider.get(k)
            slider[k] = v
            changed[k] = [old, v]
    if "styles" in op:
        if not isinstance(op["styles"], dict):
            raise Aiv2Error("E_OP", "styles must be an object of id -> number")
        styles = slider.setdefault("styles", {})
        for sid, v in op["styles"].items():
            v = float(v)
            if not math.isfinite(v):
                raise Aiv2Error("E_OP", f"style {sid} must be finite")
            styles.setdefault(sid, {"name": STYLE_NAMES.get(sid, sid), "value": 0.0})
            old = styles[sid].get("value")
            styles[sid]["value"] = v
            changed.setdefault("styles", {})[sid] = [old, v]
    if not changed:
        raise Aiv2Error("E_OP", "param op changed nothing (use volume/speed/pitch/emph/styles)")
    return {"type": "param", "changed": changed}


def apply_ops(doc: dict, session, ops: list[dict], *, encoding: str = "keep") -> dict:
    """Apply ops in order; returns {applied:[...], touched_blocks:[...]}.

    encoding: keep | plain | basic.  With 'keep' each touched block keeps its
    original encryption mode.
    """
    if not isinstance(ops, list) or not ops:
        raise Aiv2Error("E_OP", "ops must be a non-empty JSON list")
    cache: dict[int, dict] = {}
    touched: set[int] = set()
    log = []
    for oi, op in enumerate(ops):
        if not isinstance(op, dict):
            raise Aiv2Error("E_OP", f"op #{oi} is not an object")
        name = str(op.get("op", "")).lower()
        alias = {"set_accent": "accent", "set_pause": "pause", "set_param": "param"}
        name = alias.get(name, name)
        if name not in ("accent", "pause", "param"):
            raise Aiv2Error("E_OP", f"op #{oi}: unknown op {op.get('op')!r}")
        bi = _pick_i(op.get("block", 0), "block")
        blocks = doc.get("textblocks") or []
        if not (0 <= bi < len(blocks)):
            raise Aiv2Error("E_OP", f"op #{oi}: block index {bi} out of range")
        block = blocks[bi]
        if bi not in cache:
            wrapper = project_imkana_wrapper(block)
            if wrapper is None:
                raise Aiv2Error("E_IMKANA", f"block {bi} has no imkana; open it in the Editor once first")
            body = session.decode_imkana(wrapper)
            cache[bi] = {"wrapper": wrapper, "body": body, "orig_enc": wrapper.get("header", {}).get("encryption", "plain")}
        entry = cache[bi]
        if name == "accent":
            r = _op_accent(entry["body"], op)
        elif name == "pause":
            r = _op_pause(entry["body"], op)
        else:
            r = _op_param(block, op)
        r["op"] = name
        r["block"] = bi
        log.append(r)
        touched.add(bi)
    for bi in sorted(touched):
        entry = cache[bi]
        block = doc["textblocks"][bi]
        enc = entry["orig_enc"] if encoding == "keep" else encoding
        if enc not in ("plain", "basic"):
            raise Aiv2Error("E_PARAM", "encoding must be keep, plain or basic")
        # Use the original header attributes (version etc.) where possible.
        header = entry["wrapper"].get("header") or {"contentType": "imkana", "version": [1, 0, 0]}
        wrapper = session.make_wrapper(entry["body"], enc, header)
        store_imkana(block, wrapper)
    return {"applied": log, "touched_blocks": sorted(touched)}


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
