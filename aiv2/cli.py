# -*- coding: utf-8 -*-
"""The `aiv2` command line interface. Every command prints one JSON object."""
from __future__ import annotations

import argparse
import ctypes
import json
import math
import os
import re
import sys
import wave
from pathlib import Path

from . import Aiv2Error, __version__
from . import engine, project


# ---------------------------------------------------------------------------
# small helpers
# ---------------------------------------------------------------------------

def _emit(obj: dict, compact: bool = False) -> None:
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    if compact:
        sys.stdout.write(json.dumps(obj, ensure_ascii=False, separators=(",", ":")) + "\n")
    else:
        sys.stdout.write(json.dumps(obj, ensure_ascii=False, indent=2) + "\n")
    sys.stdout.flush()


def _abs(p: str | Path) -> str:
    return str(Path(p).resolve())


def _read_json_arg(value: str | None, file_value: str | None, what: str):
    if value is not None and file_value is not None:
        raise Aiv2Error("E_ARG", f"give either {what} directly or its file, not both")
    if value is None and file_value is None:
        raise Aiv2Error("E_ARG", f"missing {what}")
    if file_value is not None:
        text = Path(file_value).read_text(encoding="utf-8-sig")
    else:
        text = value if value != "-" else sys.stdin.read()
    try:
        return json.loads(text)
    except json.JSONDecodeError as exc:
        raise Aiv2Error("E_ARG", f"{what} is not valid JSON: {exc}") from exc


def _require_out_file(out: str, force: bool, source: str | None = None) -> Path:
    p = Path(out)
    if source is not None:
        try:
            if p.resolve() == Path(source).resolve() and not force:
                raise Aiv2Error("E_OUTPUT", "refusing to overwrite the input project; choose another --out or add --force")
        except FileNotFoundError:
            pass
    if p.exists() and not force:
        raise Aiv2Error("E_OUTPUT", f"output already exists: {p}; choose a new path or add --force")
    return p


def _file_version(path: Path) -> str | None:
    try:
        class VS_FIXEDFILEINFO(ctypes.Structure):
            _fields_ = [("dwSignature", ctypes.c_uint32), ("dwStrucVersion", ctypes.c_uint32),
                        ("dwFileVersionMS", ctypes.c_uint32), ("dwFileVersionLS", ctypes.c_uint32),
                        ("dwProductVersionMS", ctypes.c_uint32), ("dwProductVersionLS", ctypes.c_uint32),
                        ("dwFileFlagsMask", ctypes.c_uint32), ("dwFileFlags", ctypes.c_uint32),
                        ("dwFileOS", ctypes.c_uint32), ("dwFileType", ctypes.c_uint32),
                        ("dwFileSubtype", ctypes.c_uint32), ("dwFileDateMS", ctypes.c_uint32),
                        ("dwFileDateLS", ctypes.c_uint32)]

        v = ctypes.WinDLL("version", use_last_error=True)
        v.GetFileVersionInfoSizeW.argtypes = [ctypes.c_wchar_p, ctypes.c_void_p]
        v.GetFileVersionInfoSizeW.restype = ctypes.c_uint32
        v.GetFileVersionInfoW.argtypes = [ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p]
        v.GetFileVersionInfoW.restype = ctypes.c_int
        v.VerQueryValueW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p, ctypes.POINTER(ctypes.c_void_p),
                                      ctypes.POINTER(ctypes.c_uint32)]
        v.VerQueryValueW.restype = ctypes.c_int
        size = v.GetFileVersionInfoSizeW(str(path), None)
        if not size:
            return None
        buf = ctypes.create_string_buffer(size)
        if not v.GetFileVersionInfoW(str(path), 0, size, buf):
            return None
        ptr = ctypes.c_void_p()
        length = ctypes.c_uint32()
        if not v.VerQueryValueW(buf, "\\", ctypes.byref(ptr), ctypes.byref(length)):
            return None
        fi = ctypes.cast(ptr, ctypes.POINTER(VS_FIXEDFILEINFO)).contents
        return "%d.%d.%d.%d" % (fi.dwFileVersionMS >> 16, fi.dwFileVersionMS & 0xFFFF,
                                fi.dwFileVersionLS >> 16, fi.dwFileVersionLS & 0xFFFF)
    except Exception:
        return None


def _wav_write(path: Path, pcm: bytes, sample_rate: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(path.name + ".partial")
    try:
        with wave.open(str(tmp), "wb") as w:
            w.setnchannels(1)
            w.setsampwidth(2)
            w.setframerate(sample_rate)
            w.writeframes(pcm)
        tmp.replace(path)
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass


def _parse_block_list(value: str | None) -> list[int] | None:
    if value is None:
        return None
    out = []
    for part in value.split(","):
        part = part.strip()
        if not part:
            continue
        try:
            out.append(int(part))
        except ValueError as exc:
            raise Aiv2Error("E_ARG", f"--blocks must be comma-separated integers: {value!r}") from exc
    if not out:
        raise Aiv2Error("E_ARG", "--blocks is empty")
    return out


def _id_safe(s: str | None, index: int) -> str:
    if s is None or str(s).strip() == "":
        return f"block_{index:03d}"
    s = str(s)
    s = re.sub(r"[\\/:*?\"<>|\r\n\t]+", "_", s)
    s = s.strip(" .")
    if not s:
        s = f"block_{index:03d}"
    if len(s) > 80:
        s = s[:80]
    return s


def _block_wav_names(blocks: list[dict], ids: list | None = None) -> list[str]:
    names = []
    seen: dict[str, int] = {}
    for i, b in enumerate(blocks):
        ident = ids[i] if ids is not None and i < len(ids) else None
        base = _id_safe(ident, i)
        # Always prefix the index so sorting is deterministic and collisions are impossible.
        name = f"{i:03d}_{base}.wav"
        seen[name] = seen.get(name, 0) + 1
        names.append(name)
    return names


# ---------------------------------------------------------------------------
# commands
# ---------------------------------------------------------------------------

def cmd_doctor(args) -> dict:
    r = {"ok": True, "ready": False, "aiv2_version": __version__}
    try:
        r["engine"] = _abs(engine.DLL_PATH)
        try:
            sha = engine.engine_sha256()
            r["engine_sha256"] = sha
            r["engine_supported"] = (sha == engine.SUPPORTED_ENGINE_SHA256)
        except Aiv2Error as e:
            r["ok"] = False
            r["error"] = {"code": e.code, "message": e.message}
            return r
        r["editor"] = _abs(engine.EXE_PATH)
        r["editor_file_version"] = _file_version(engine.EXE_PATH)
        r["characters_file"] = _abs(project.CHARACTERS_FILE)
        try:
            chars = project.load_characters()
            r["voices"] = [{"name": c["name"], "voice": c["voice"], "alias": c.get("alias")}
                           for c in chars]
        except Aiv2Error as e:
            r["voices_error"] = e.code
        with engine.EngineSession() as s:
            r["editor_pid"] = s.editor_pid
            r["authenticated"] = True
            r["ready"] = True
        r["notes"] = [
            "The original A.I.VOICE2 Editor must stay running and authenticated while aiv2 runs.",
            "engine_supported=false means this Editor/engine build has not been verified; check before trusting output.",
        ]
        if not r["engine_supported"]:
            r["warning"] = "engine SHA differs from the verified build"
        return r
    except Aiv2Error as e:
        r["ok"] = False
        r["error"] = {"code": e.code, "message": e.message}
        return r


def cmd_voices(args) -> dict:
    chars = project.load_characters()
    return {"ok": True, "count": len(chars), "characters": [
        {"name": c["name"], "voice": c["voice"], "alias": c.get("alias"),
         "defaults": c["defaults"]} for c in chars]}


def cmd_inspect(args) -> dict:
    doc = project.load_project(args.project)
    chars = project.load_characters()
    blocks_out = []
    with engine.EngineSession() as sess:
        for i, block in enumerate(doc["textblocks"]):
            wrapper = project.project_imkana_wrapper(block)
            if wrapper is None:
                raise Aiv2Error("E_IMKANA", f"block {i} has no imkana; open it in the Editor first")
            body = sess.decode_imkana(wrapper)
            ch = project.character_for_block(block, chars)
            p = project.slider_params(block, ch)
            sents = project.summarize_body(body, block.get("text", ""))
            blocks_out.append({
                "index": i,
                "character": block.get("character"),
                "voice": ch["voice"],
                "text": block.get("text", ""),
                "encoding": (wrapper.get("header") or {}).get("encryption"),
                "parameters": {"volume": p["volume"], "speed": p["rate"], "pitch": p["pitch"],
                               "emph": p["emphasis"], "styles": p["styles"]},
                "sentences": sents["sentences"],
            })
    return {"ok": True, "project": _abs(args.project), "version": doc.get("version"),
            "block_count": len(doc["textblocks"]), "blocks": blocks_out}


def cmd_new(args) -> dict:
    if args.text is not None and args.text_file is not None:
        raise Aiv2Error("E_ARG", "give either --text or --text-file, not both")
    if args.text_file is not None:
        text = Path(args.text_file).read_text(encoding="utf-8-sig")
    elif args.text is not None:
        text = args.text
    else:
        raise Aiv2Error("E_ARG", "give --text or --text-file")
    chars = project.load_characters()
    ch = project.resolve_voice(args.voice, chars)
    styles = None
    if args.styles is not None:
        styles = _read_json_arg(args.styles, None, "--styles")
        if not isinstance(styles, dict):
            raise Aiv2Error("E_ARG", "--styles must be a JSON object")
    out = _require_out_file(args.out, args.force)
    with engine.EngineSession() as sess:
        block = project.build_block(sess, text=text, character=ch, volume=args.volume,
                                    speed=args.speed, pitch=args.pitch, emph=args.emph,
                                    styles=styles, language=args.language, encoding=args.encoding)
        doc = project.make_project([block])
        project.save_project(doc, out)
        body = json.loads(block["imkana"])["body"] if args.encoding == "plain" else sess.decode_imkana(block["imkana"])
    return {"ok": True, "project": _abs(out), "block_count": 1, "voice": ch["name"],
            "text": text, "encoding": args.encoding,
            "sentence_count": len(body.get("sentences", []))}


def cmd_edit(args) -> dict:
    ops = _read_json_arg(args.ops, args.ops_file, "--ops / --ops-file")
    if not isinstance(ops, list):
        raise Aiv2Error("E_ARG", "ops must be a JSON list")
    doc = project.load_project(args.project)
    out = _require_out_file(args.out, args.force, source=args.project)
    with engine.EngineSession() as sess:
        result = project.apply_ops(doc, sess, ops, encoding=args.encoding)
    project.save_project(doc, out)
    return {"ok": True, "project": _abs(out), "input": _abs(args.project),
            "encoding": args.encoding, **result}


def cmd_render(args) -> dict:
    doc = project.load_project(args.project)
    chars = project.load_characters()
    blocks = doc["textblocks"]
    wanted = _parse_block_list(args.blocks)
    if wanted is None:
        wanted = list(range(len(blocks)))
    for bi in wanted:
        if not (0 <= bi < len(blocks)):
            raise Aiv2Error("E_ARG", f"--blocks includes out-of-range block {bi}")
    outdir = Path(args.out_dir)
    outdir.mkdir(parents=True, exist_ok=True)
    names = []
    for bi in wanted:
        names.append(f"block_{bi:03d}.wav")
    targets = [outdir / n for n in names]
    if not args.force:
        for t in targets:
            if t.exists():
                raise Aiv2Error("E_OUTPUT", f"output exists: {t}; choose another --out-dir or add --force")
    out_files = []
    with engine.EngineSession() as sess:
        for bi, target in zip(wanted, targets):
            block = blocks[bi]
            wrapper = project.project_imkana_wrapper(block)
            if wrapper is None:
                raise Aiv2Error("E_IMKANA", f"block {bi} has no imkana")
            body = sess.decode_imkana(wrapper)
            ch = project.character_for_block(block, chars)
            p = project.slider_params(block, ch)
            r = sess.synthesize_imkana(sess.make_wrapper(body, "plain"), ch["voice"], language="standard",
                                       volume=p["volume"], rate=p["rate"], pitch=p["pitch"],
                                       emphasis=p["emphasis"], styles=p["styles"])
            _wav_write(target, r["pcm"], r["sample_rate"])
            out_files.append({"block": bi, "path": _abs(target), "bytes": r["bytes"],
                              "duration_seconds": round(r["duration"], 4),
                              "sample_rate": r["sample_rate"], "channels": 1,
                              "sample_width": 2})
    total = sum(f["duration_seconds"] for f in out_files)
    return {"ok": True, "project": _abs(args.project), "out_dir": _abs(outdir),
            "files": out_files, "total_duration_seconds": round(total, 4)}


def cmd_batch(args) -> dict:
    manifest = json.loads(Path(args.manifest).read_text(encoding="utf-8-sig"))
    if not isinstance(manifest, dict) or not isinstance(manifest.get("blocks"), list):
        raise Aiv2Error("E_ARG", "manifest must be a JSON object with a blocks list")
    blocks_spec = manifest["blocks"]
    if not blocks_spec:
        raise Aiv2Error("E_ARG", "manifest has no blocks")
    out_dir_raw = args.out_dir if args.out_dir is not None else manifest.get("out_dir")
    if not out_dir_raw:
        raise Aiv2Error("E_ARG", "give --out-dir or set manifest.out_dir")
    outdir = Path(out_dir_raw)
    project_arg = manifest.get("project")
    project_path = Path(project_arg) if project_arg else outdir / "project.aieprojx"
    outdir.mkdir(parents=True, exist_ok=True)
    project_path.parent.mkdir(parents=True, exist_ok=True)
    ids = [b.get("id") if isinstance(b, dict) else None for b in blocks_spec]
    wav_names = _block_wav_names(blocks_spec, ids)
    wav_targets = [outdir / n for n in wav_names]
    do_render = bool(manifest.get("render", True))
    if args.no_render:
        do_render = False
    if not args.force:
        checks = [project_path] + (wav_targets if do_render else [])
        for t in checks:
            if t.exists():
                raise Aiv2Error("E_OUTPUT", f"output exists: {t}; choose another --out-dir or add --force")
    language = manifest.get("language", "standard")
    if language != "standard":
        raise Aiv2Error("E_ARG", "v1 only supports the standard Japanese dictionary")
    chars = project.load_characters()
    built = []
    outputs = []
    with engine.EngineSession() as sess:
        for i, spec in enumerate(blocks_spec):
            if not isinstance(spec, dict):
                raise Aiv2Error("E_ARG", f"manifest block {i} is not an object")
            text = spec.get("text")
            if not isinstance(text, str) or not text.strip():
                raise Aiv2Error("E_ARG", f"manifest block {i} needs non-empty text")
            if "voice" not in spec:
                raise Aiv2Error("E_ARG", f"manifest block {i} needs voice")
            ch = project.resolve_voice(str(spec["voice"]), chars)
            block_language = spec.get("language", language)
            if block_language != "standard":
                raise Aiv2Error("E_ARG", "v1 only supports the standard Japanese dictionary")
            b = project.build_block(sess, text=text, character=ch,
                                    volume=spec.get("volume"), speed=spec.get("speed"),
                                    pitch=spec.get("pitch"), emph=spec.get("emph"),
                                    styles=spec.get("styles"), language=block_language,
                                    encoding=args.encoding)
            built.append(b)
            rec = {"block": i, "id": spec.get("id"), "voice": ch["name"], "text": text}
            if do_render:
                body = json.loads(b["imkana"])["body"] if args.encoding == "plain" else sess.decode_imkana(b["imkana"])
                params = project.slider_params(b, ch)
                r = sess.synthesize_imkana(sess.make_wrapper(body, "plain"), ch["voice"],
                                           language=block_language, volume=params["volume"],
                                           rate=params["rate"], pitch=params["pitch"],
                                           emphasis=params["emphasis"], styles=params["styles"])
                _wav_write(wav_targets[i], r["pcm"], r["sample_rate"])
                rec.update({"wav": _abs(wav_targets[i]), "duration_seconds": round(r["duration"], 4),
                            "sample_rate": r["sample_rate"]})
            outputs.append(rec)
        project.save_project(project.make_project(built), project_path)
    return {"ok": True, "project": _abs(project_path), "out_dir": _abs(outdir),
            "block_count": len(built), "rendered": do_render, "blocks": outputs}


# ---------------------------------------------------------------------------
# parser
# ---------------------------------------------------------------------------

def _add_json_flag(p: argparse.ArgumentParser) -> None:
    p.add_argument("--json", action="store_true", default=argparse.SUPPRESS,
                   help="JSON 输出（本来也是默认输出，保留此开关便于统一调用）")
    p.add_argument("--compact", action="store_true", default=argparse.SUPPRESS,
                   help="输出单行 JSON（省 token）")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="aiv2", description="AI-friendly CLI for A.I.VOICE2 Editor (local, Windows).")
    p.add_argument("--version", action="version", version=f"aiv2 {__version__}")
    p.add_argument("--json", action="store_true", help="JSON 输出（本来也是默认输出，保留此开关便于统一调用）")
    p.add_argument("--compact", action="store_true", help="输出单行 JSON（省 token）")
    sub = p.add_subparsers(dest="command", required=True)

    sp = sub.add_parser("doctor", help="检查编辑器、引擎、认证和声库状态")
    _add_json_flag(sp)
    sp.set_defaults(func=cmd_doctor)

    sp = sub.add_parser("voices", help="列出已安装角色和默认参数")
    _add_json_flag(sp)
    sp.set_defaults(func=cmd_voices)

    sp = sub.add_parser("inspect", help="解码工程，查看句子、アクセント句、停顿与参数")
    sp.add_argument("project")
    _add_json_flag(sp)
    sp.set_defaults(func=cmd_inspect)

    sp = sub.add_parser("new", help="用文本编译一个单块工程 (.aieprojx)")
    sp.add_argument("--text")
    sp.add_argument("--text-file")
    sp.add_argument("--voice", required=True, help="别名 akane/aoi、角色名或 voice key")
    sp.add_argument("--out", required=True)
    sp.add_argument("--volume", type=float)
    sp.add_argument("--speed", type=float)
    sp.add_argument("--pitch", type=float)
    sp.add_argument("--emph", type=float)
    sp.add_argument("--styles", help='JSON 风格的强度，如 {"J":0.2}')
    sp.add_argument("--language", choices=["standard"], default="standard",
                    help="v1 only supports the standard Japanese dictionary")
    sp.add_argument("--encoding", choices=["plain", "basic"], default="plain")
    sp.add_argument("--force", action="store_true")
    _add_json_flag(sp)
    sp.set_defaults(func=cmd_new)

    sp = sub.add_parser("edit", help="对工程应用重音/停顿/参数修改（写新文件）")
    sp.add_argument("project")
    sp.add_argument("--out", required=True)
    sp.add_argument("--ops", help="JSON 数组字符串，或 - 从 stdin 读")
    sp.add_argument("--ops-file")
    sp.add_argument("--encoding", choices=["keep", "plain", "basic"], default="keep")
    sp.add_argument("--force", action="store_true")
    _add_json_flag(sp)
    sp.set_defaults(func=cmd_edit)

    sp = sub.add_parser("render", help="用引擎把工程中每块合成为 WAV")
    sp.add_argument("project")
    sp.add_argument("--out-dir", required=True)
    sp.add_argument("--blocks", help="逗号分隔的块下标，默认全部")
    sp.add_argument("--force", action="store_true")
    _add_json_flag(sp)
    sp.set_defaults(func=cmd_render)

    sp = sub.add_parser("batch", help="按 JSON 清单批量编译 + 建立工程 + 合成 WAV")
    sp.add_argument("manifest")
    sp.add_argument("--out-dir")
    sp.add_argument("--no-render", action="store_true", help="只建工程，不合成 WAV")
    sp.add_argument("--encoding", choices=["plain", "basic"], default="plain")
    sp.add_argument("--force", action="store_true")
    _add_json_flag(sp)
    sp.set_defaults(func=cmd_batch)

    return p


def main(argv: list[str] | None = None) -> int:
    try:
        args = build_parser().parse_args(argv)
    except SystemExit as exc:
        return int(exc.code) if isinstance(exc.code, int) else 2
    try:
        result = args.func(args)
    except Aiv2Error as exc:
        _emit({"ok": False, "error": {"code": exc.code, "message": exc.message}}, args.compact)
        return 2
    except Exception as exc:  # keep stdout machine-readable; traceback only for debugging
        if os.environ.get("AIV2_DEBUG"):
            import traceback
            traceback.print_exc()
        _emit({"ok": False, "error": {"code": "E_INTERNAL",
                                       "message": f"{type(exc).__name__}: {exc}"}}, args.compact)
        return 1
    _emit(result, args.compact)
    return 0 if result.get("ok", True) else 2
