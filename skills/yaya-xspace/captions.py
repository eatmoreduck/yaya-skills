#!/usr/bin/env python3
"""把官方字幕（WebVTT）收成蒸馏用的段落。

这不是转写：没有本地 ASR，也没有说话人分离。
带 <v 名字> 的声部会映射成 A/B/C（机器接口仍是字母）。
YouTube 自动字幕是滚动窗口，重叠的会收成一句，避免同一句话重复五遍。
"""

from __future__ import annotations

import html
import json
import re
from pathlib import Path

_CUE_TIME = re.compile(
    r"(?P<a>(?:\d+:)?\d{1,2}:\d{2}\.\d+)\s*-->\s*(?P<b>(?:\d+:)?\d{1,2}:\d{2}\.\d+)"
)
_VOICE = re.compile(r"<v(?:\.([^ >]+)|(?:\s+([^>]+)))>", re.I)
_TAG = re.compile(r"<[^>]+>")


def _sec(ts: str) -> float:
    parts = ts.split(":")
    if len(parts) == 3:
        h, m, s = parts
    elif len(parts) == 2:
        h, m, s = "0", parts[0], parts[1]
    else:
        return 0.0
    return int(h) * 3600 + int(m) * 60 + float(s)


def _clean_payload(raw: str) -> tuple[str, str]:
    voice = ""
    m = _VOICE.search(raw)
    if m:
        voice = (m.group(1) or m.group(2) or "").strip()
    text = _TAG.sub("", raw)
    text = html.unescape(text).replace("\u00a0", " ")
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\s*\n\s*", " ", text).strip()
    return voice, text


def parse_vtt(text: str) -> list[dict]:
    """WebVTT → [{start, end, text, voice}]。跳过 NOTE/STYLE/REGION。"""
    lines = text.lstrip("\ufeff").splitlines()
    i = 0
    cues: list[dict] = []
    while i < len(lines):
        line = lines[i].strip()
        if not line or line.startswith("WEBVTT"):
            i += 1
            continue
        if line.startswith(("NOTE", "STYLE", "REGION")) and not _CUE_TIME.search(line):
            i += 1
            while i < len(lines) and lines[i].strip():
                i += 1
            continue
        tm = _CUE_TIME.search(line)
        if not tm and i + 1 < len(lines):
            nxt = lines[i + 1].strip()
            tm2 = _CUE_TIME.search(nxt)
            if tm2:
                i += 1
                tm = tm2
        if not tm:
            i += 1
            continue
        i += 1
        buf: list[str] = []
        while i < len(lines) and lines[i].strip():
            buf.append(lines[i])
            i += 1
        voice, payload = _clean_payload("\n".join(buf))
        if payload:
            cues.append({
                "start": _sec(tm.group("a")),
                "end": _sec(tm.group("b")),
                "text": payload,
                "voice": voice,
            })
    return cues


def _cjk(ch: str) -> bool:
    return bool(ch) and "\u4e00" <= ch <= "\u9fff"


def _join(prev: str, extra: str) -> str:
    if not extra:
        return prev
    if prev.endswith(" ") or extra.startswith(" "):
        return (prev + extra).strip()
    if prev and extra and _cjk(prev[-1]) and _cjk(extra[0]):
        return prev + extra
    return f"{prev} {extra}".strip()


def _new_tail(prev: str, text: str) -> str | None:
    """text 相对 prev 多出来的部分。空串=被包含；None=接不上。"""
    if not text or not prev:
        return None
    if text.startswith(prev):
        return text[len(prev):].strip()
    if prev.startswith(text):
        return ""
    if " " in prev and " " in text:
        pw, tw = prev.split(), text.split()
        max_o = min(len(pw), len(tw))
        for n in range(max_o, 0, -1):
            if pw[-n:] == tw[:n]:
                if n == 1 and len(pw[-1]) < 4:
                    continue
                return " ".join(tw[n:])
        return None
    max_n = min(len(prev), len(text))
    for n in range(max_n, 3, -1):
        if prev.endswith(text[:n]):
            return text[n:].strip()
    return None


def dedupe_rolling(cues: list[dict]) -> list[dict]:
    """收掉时间重叠、文本向前滚的自动字幕。人工字幕时间相接但文本不包含，保持原样。"""
    out: list[dict] = []
    for cue in cues:
        text = (cue.get("text") or "").strip()
        if not text:
            continue
        if not out:
            out.append(dict(cue, text=text))
            continue
        prev = out[-1]
        same_voice = (prev.get("voice") or "") == (cue.get("voice") or "")
        time_close = float(cue["start"]) <= float(prev["end"]) + 0.35
        tail = _new_tail(prev["text"], text) if same_voice and time_close else None
        if tail is None:
            out.append(dict(cue, text=text))
            continue
        prev["text"] = _join(prev["text"], tail)
        prev["end"] = max(float(prev["end"]), float(cue["end"]))
    return out


def _letter(i: int) -> str:
    return chr(ord("A") + i) if i < 26 else "Z"


def build_from_vtt(text: str) -> tuple[list[dict], str]:
    """返回 (segments, voice_roster)。

    segments 形如 {speaker, start, end, text}，speaker 是字母。
    voice_roster 形如 ``A=Leon、B=Guest``；没有声部标签时为空串。
    """
    cues = dedupe_rolling(parse_vtt(text))
    voices: list[str] = []
    for c in cues:
        v = c.get("voice") or ""
        if v not in voices:
            voices.append(v)
    segs = []
    for c in cues:
        idx = voices.index(c.get("voice") or "")
        segs.append({
            "speaker": _letter(idx),
            "start": round(float(c["start"]), 2),
            "end": round(float(c["end"]), 2),
            "text": c["text"],
        })
    if len(voices) == 1 and voices[0] == "":
        roster = ""
    else:
        roster = "、".join(f"{_letter(i)}={v}" for i, v in enumerate(voices) if v)
    return segs, roster


def _ts_srt(sec: float) -> str:
    total_ms = max(0, int(round(sec * 1000)))
    h, rem = divmod(total_ms, 3_600_000)
    mi, rem = divmod(rem, 60_000)
    s, ms = divmod(rem, 1000)
    return f"{h:02d}:{mi:02d}:{s:02d},{ms:03d}"


def _atomic_write(path: Path, text: str) -> None:
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    tmp.replace(path)


def write_transcript(outdir: Path, segs: list[dict], lang: str, kind: str,
                     voice_roster: str) -> None:
    """落成与 yaya-asr 相同文件名的文本产物，并标明 source=captions。

    文件名固定用 audio.*（不用 with_suffix：stem 含点时会错位）。
    labeled.json 顶层的 source 让编排层分得清这不是 ASR 缓存。
    """
    texts = [s["text"] for s in segs if (s.get("text") or "").strip()]
    _atomic_write(outdir / "audio.txt", "\n".join(texts) + "\n")

    blocks = []
    for i, s in enumerate(segs, 1):
        if not (s.get("text") or "").strip():
            continue
        blocks.append(
            f"{i}\n{_ts_srt(float(s['start']))} --> {_ts_srt(float(s.get('end', s['start'])))}\n"
            f"{s['text']}\n")
    _atomic_write(outdir / "audio.srt", "\n".join(blocks))

    dialog = "\n\n".join(f"{s['speaker']}：{s['text']}" for s in segs) + "\n"
    _atomic_write(outdir / "audio.dialog.txt", dialog)
    dblocks = []
    for i, s in enumerate(segs, 1):
        dblocks.append(
            f"{i}\n{_ts_srt(float(s['start']))} --> {_ts_srt(float(s.get('end', s['start'])))}\n"
            f"[{s['speaker']}] {s['text']}\n")
    _atomic_write(outdir / "audio.dialog.srt", "\n".join(dblocks))

    letters = []
    for s in segs:
        if s["speaker"] not in letters:
            letters.append(s["speaker"])
    payload = {
        "source": "captions",
        "caption_lang": lang,
        "caption_kind": kind,
        "voice_roster": voice_roster,
        "num_speakers": len(letters),
        "segments": [{
            "speaker": s["speaker"],
            "start": s["start"],
            "end": s.get("end", s["start"]),
            "text": s["text"],
        } for s in segs],
    }
    _atomic_write(
        outdir / "audio.labeled.json",
        json.dumps(payload, ensure_ascii=False, indent=1) + "\n")
