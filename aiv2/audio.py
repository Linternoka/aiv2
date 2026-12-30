# -*- coding: utf-8 -*-
"""Audio post-processing and encoding helpers for `aiv2 export`.

Pure-Python PCM operations are stdlib-only so they can be unit tested without
an Editor.  Lossy / resampled / multichannel output is delegated to ffmpeg when
it is installed; WAV at the native 48 kHz mono 16-bit format needs no ffmpeg.
"""
from __future__ import annotations

import array
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import wave
from pathlib import Path

from . import Aiv2Error

# format -> output extension
FORMATS = {
    "wav": "wav",
    "flac": "flac",
    "mp3": "mp3",
    "ogg": "ogg",
    "opus": "opus",
    "m4a": "m4a",
}
LOSSLESS = {"wav", "flac"}


def have_ffmpeg() -> bool:
    return bool(shutil.which("ffmpeg"))


def have_ffprobe() -> bool:
    return bool(shutil.which("ffprobe"))


def _as_short_array(pcm: bytes) -> array.array:
    if len(pcm) % 2:
        raise Aiv2Error("E_AUDIO", "PCM byte length is not even (expected 16-bit samples)")
    a = array.array("h")
    a.frombytes(pcm)
    if sys.byteorder != "little":
        a.byteswap()
    return a


def _from_short_array(a: array.array) -> bytes:
    if sys.byteorder != "little":
        b = array.array("h", a)
        b.byteswap()
        return b.tobytes()
    return a.tobytes()


def pcm_seconds(pcm: bytes, sample_rate: int) -> float:
    if not isinstance(sample_rate, int) or isinstance(sample_rate, bool) or sample_rate <= 0:
        raise Aiv2Error("E_AUDIO", "sample rate must be a positive integer")
    _as_short_array(pcm)
    return len(pcm) / 2.0 / sample_rate


def silence_pcm(ms: float, sample_rate: int) -> bytes:
    frames = int(round(ms * sample_rate / 1000.0))
    if frames < 0:
        raise Aiv2Error("E_AUDIO", "silence length must not be negative")
    return b"\x00\x00" * frames


def trim_silence_info(pcm: bytes, sample_rate: int, *, threshold: int = 400,
                      head_ms: float = 30, tail_ms: float = 100,
                      fade_ms: float = 8) -> tuple[bytes, int, int]:
    """Trim leading/trailing silence and fade; return (pcm, start_frame, end_frame)."""
    arr = _as_short_array(pcm)
    n = len(arr)
    first = next((i for i, x in enumerate(arr) if abs(x) > threshold), None)
    if first is None:
        raise ValueError("no sample above the silence threshold")
    last = n - 1
    while last >= 0 and abs(arr[last]) <= threshold:
        last -= 1
    start = max(0, first - int(round(head_ms * sample_rate / 1000.0)))
    end = min(n, last + 1 + int(round(tail_ms * sample_rate / 1000.0)))
    y = array.array("h", arr[start:end])
    f = min(int(round(fade_ms * sample_rate / 1000.0)), len(y) // 2)
    if f > 0:
        for i in range(f):
            k = i / f
            y[i] = int(round(y[i] * k))
            j = len(y) - 1 - i
            y[j] = int(round(y[j] * k))
    return _from_short_array(y), start, end


def trim_silence(pcm: bytes, sample_rate: int, *, threshold: int = 400,
                 head_ms: float = 30, tail_ms: float = 100, fade_ms: float = 8) -> bytes:
    """Trim leading/trailing silence (|sample| > threshold) and fade the edges."""
    return trim_silence_info(pcm, sample_rate, threshold=threshold, head_ms=head_ms,
                             tail_ms=tail_ms, fade_ms=fade_ms)[0]


def apply_gain(pcm: bytes, db: float) -> tuple[bytes, int]:
    """Apply a constant dB gain to 16-bit PCM. Returns (pcm, clipped_samples)."""
    if not math.isfinite(db):
        raise Aiv2Error("E_AUDIO", "gain must be finite")
    arr = _as_short_array(pcm)
    if db == 0.0:
        return pcm, 0
    try:
        factor = 10.0 ** (db / 20.0)
    except OverflowError as exc:
        raise Aiv2Error("E_ARG", f"gain {db} dB is too large") from exc
    if not math.isfinite(factor):
        raise Aiv2Error("E_ARG", f"gain {db} dB is too large")
    clipped = 0
    for i, x in enumerate(arr):
        v = int(round(x * factor))
        if v > 32767:
            v = 32767
            clipped += 1
        elif v < -32768:
            v = -32768
            clipped += 1
        arr[i] = v
    return _from_short_array(arr), clipped


def concat_pcm(parts: list[bytes], gap_ms: float = 0.0, sample_rate: int = 48000) -> bytes:
    if not parts:
        return b""
    gap = silence_pcm(gap_ms, sample_rate) if gap_ms else b""
    out = []
    for i, p in enumerate(parts):
        if i and gap:
            out.append(gap)
        out.append(p)
    return b"".join(out)


def write_wav(path: Path, pcm: bytes, sample_rate: int, channels: int = 1) -> None:
    if len(pcm) % 2:
        raise Aiv2Error("E_AUDIO", "PCM byte length is not even (expected 16-bit samples)")
    if not isinstance(sample_rate, int) or isinstance(sample_rate, bool) or sample_rate <= 0:
        raise Aiv2Error("E_AUDIO", "sample rate must be a positive integer")
    if not isinstance(channels, int) or isinstance(channels, bool) or channels < 1:
        raise Aiv2Error("E_AUDIO", "channels must be a positive integer")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise Aiv2Error("E_OUTPUT", f"cannot create directory for {path}: {exc}") from exc
    tmp = path.with_name(path.name + ".partial")
    try:
        try:
            with wave.open(str(tmp), "wb") as w:
                w.setnchannels(channels)
                w.setsampwidth(2)
                w.setframerate(sample_rate)
                w.writeframes(pcm)
            tmp.replace(path)
        except OSError as exc:
            raise Aiv2Error("E_OUTPUT", f"cannot write {path}: {exc}") from exc
    finally:
        if tmp.exists():
            try:
                tmp.unlink()
            except OSError:
                pass


def _ffmpeg_path() -> str:
    exe = shutil.which("ffmpeg")
    if not exe:
        raise Aiv2Error("E_FFMPEG", "ffmpeg is required for this export but was not found on PATH")
    return exe


def encode_to(path: Path, pcm: bytes, src_rate: int, fmt: str, *,
              sample_rate: int | None = None, channels: int = 1,
              bitrate: str | None = None) -> dict:
    """Write PCM to `path` in the requested format.

    Returns {"path", "bytes", "duration_seconds", "sample_rate", "channels"}.
    """
    if fmt not in FORMATS:
        raise Aiv2Error("E_ARG", f"unsupported export format: {fmt}")
    out_rate = sample_rate or src_rate
    ext = FORMATS[fmt]
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
    except OSError as exc:
        raise Aiv2Error("E_OUTPUT", f"cannot create directory for {path}: {exc}") from exc

    # Native-style PCM WAV can be written without any external tool.
    if fmt == "wav" and (sample_rate is None or sample_rate == src_rate) and channels == 1:
        write_wav(path, pcm, src_rate)
        return {"path": str(path.resolve()), "bytes": path.stat().st_size,
                "duration_seconds": round(pcm_seconds(pcm, src_rate), 4),
                "sample_rate": src_rate, "channels": 1, "duration_source": "frames"}

    exe = _ffmpeg_path()
    tmpdir = tempfile.TemporaryDirectory(prefix="aiv2-encode-")
    tmp_out = path.with_name("." + path.name + ".partial" + "." + ext)
    try:
        src = Path(tmpdir.name) / "source.wav"
        write_wav(src, pcm, src_rate, 1)
        args = [exe, "-y", "-hide_banner", "-loglevel", "error", "-i", str(src),
                "-vn", "-map_metadata", "-1"]
        if fmt == "wav":
            args += ["-c:a", "pcm_s16le"]
        elif fmt == "flac":
            args += ["-c:a", "flac", "-compression_level", "5"]
        elif fmt == "mp3":
            args += ["-c:a", "libmp3lame", "-b:a", bitrate or "192k"]
        elif fmt == "ogg":
            args += ["-c:a", "libvorbis", "-b:a", bitrate or "160k"]
        elif fmt == "opus":
            args += ["-c:a", "libopus", "-b:a", bitrate or "128k"]
        elif fmt == "m4a":
            args += ["-c:a", "aac", "-b:a", bitrate or "192k"]
        if out_rate != src_rate:
            args += ["-ar", str(out_rate)]
        if channels != 1:
            args += ["-ac", str(channels)]
        args += [str(tmp_out)]
        try:
            r = subprocess.run(args, capture_output=True, text=True, encoding="utf-8",
                               errors="replace", timeout=600)
        except subprocess.TimeoutExpired as exc:
            raise Aiv2Error("E_ENCODE", "ffmpeg timed out after 600 seconds") from exc
        if r.returncode != 0 or not tmp_out.exists() or tmp_out.stat().st_size == 0:
            detail = [line.strip() for line in (r.stderr or r.stdout or "ffmpeg failed").splitlines()
                      if line.strip()]
            excerpt = detail[:3] + ([detail[-1]] if len(detail) > 4 else detail[3:])
            raise Aiv2Error("E_ENCODE", "ffmpeg failed: " + " | ".join(excerpt)[:1200])
        try:
            os.replace(tmp_out, path)
        except OSError as exc:
            raise Aiv2Error("E_OUTPUT", f"cannot write {path}: {exc}") from exc
    finally:
        tmpdir.cleanup()
        if tmp_out.exists():
            try:
                tmp_out.unlink()
            except OSError:
                pass

    info = probe_audio(path)
    source = "ffprobe" if info and info.get("duration") else "pcm"
    info = info or {}
    return {"path": str(path.resolve()), "bytes": path.stat().st_size,
            "duration_seconds": round(info.get("duration", pcm_seconds(pcm, src_rate)), 4),
            "sample_rate": int(info.get("sample_rate", out_rate)),
            "channels": int(info.get("channels", channels)),
            "duration_source": source}


def probe_audio(path: Path) -> dict | None:
    """Return ffprobe stream/format facts for an encoded file, or None."""
    exe = shutil.which("ffprobe")
    if not exe:
        return None
    try:
        r = subprocess.run(
            [exe, "-v", "error", "-select_streams", "a:0",
             "-show_entries", "stream=codec_name,sample_rate,channels:format=duration",
             "-of", "json", str(path)],
            capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30)
        if r.returncode != 0:
            return None
        data = json.loads(r.stdout)
        streams = data.get("streams") or []
        if not streams:
            return None
        s = streams[0]
        return {
            "codec": s.get("codec_name"),
            "sample_rate": int(s.get("sample_rate", 0)),
            "channels": int(s.get("channels", 0)),
            "duration": float((data.get("format") or {}).get("duration") or 0.0),
        }
    except Exception:
        return None


def validate_bitrate(bitrate: str | None) -> str | None:
    if bitrate is None:
        return None
    if not isinstance(bitrate, str) or not re.fullmatch(r"\d+[kKmM]", bitrate):
        raise Aiv2Error("E_ARG", "bitrate must look like 192k or 1M")
    if int(bitrate[:-1]) <= 0:
        raise Aiv2Error("E_ARG", "bitrate must be greater than zero")
    return bitrate.lower()
