#!/usr/bin/env python3
"""
yaya-vdl —— 视频链接 → 本地 audio.m4a（下载即归档）

只管下载：YouTube 以及 yt-dlp 能处理的其它点播链接，进；audio.m4a 出。
不认识 Space、不转写、不蒸馏。X Space 走 yaya-xdl（那边有 Space ID 正则
包装，混进来会把两种下载缠在一起）。

官方字幕是可选侧车（--captions → captions.vtt），不是转写结果。
用不用它做笔记，由编排层显式决定；本技能默认只下音频。

用法:
    bash run.sh "https://www.youtube.com/watch?v=<id>"
    bash run.sh "<url>" -o /path/to/archive
    bash run.sh "<url>" --captions
    bash run.sh "<url>" --cookies-from-browser chrome
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
import time
import urllib.parse
from pathlib import Path

SKILL_DIR = Path(__file__).resolve().parent
OUT_ROOT = SKILL_DIR / "out"

# yt-dlp 的 pip/uv 安装不带官方二进制里的 EJS 脚本，YouTube 签名解不开。
# --with yt-dlp-ejs 让组件留在 uv 缓存里，不在每次下载时再去拉远程脚本。
_YTDLP = ["uvx", "--from", "yt-dlp", "--with", "yt-dlp-ejs", "yt-dlp"]

VIDEO_EXT = {".mp4", ".mkv", ".mov", ".avi", ".flv", ".webm"}
AUDIO_EXT = {".m4a", ".mp3", ".wav", ".aac", ".flac", ".ogg", ".opus", ".wma"}

_YT_ID = re.compile(r"^[A-Za-z0-9_-]{11}$")
_YT_HOSTS = {
    "youtube.com", "m.youtube.com", "music.youtube.com",
    "youtube-nocookie.com", "youtu.be",
}
# 这些查询参数不改变「是哪一条视频」，不参与非 YouTube 链接的目录名。
_DROP_QUERY = {
    "t", "time_continue", "start", "list", "index", "feature", "si", "pp",
    "ab_channel", "start_radio", "playsinline",
}
_LANG_SKIP = {"live_chat", "live_chat_replay"}


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def _size(n: int) -> str:
    if n >= 1_000_000:
        return f"{n / 1e6:.1f}MB"
    return f"{n / 1e3:.1f}KB"


def is_space_url(url: str) -> bool:
    """Space 链接（含位数不对的残缺链接）不归这里。判断与 yaya-xspace 的分流一致。"""
    s = url.strip()
    if re.fullmatch(r"[0-9a-zA-Z]{13,14}", s):
        return True
    if re.search(r"spaces/[0-9a-zA-Z]{13,14}", s):
        return True
    if re.search(r"(?:x|twitter)\.com/i/spaces(?:/|$|\?)", s, re.I):
        return True
    return False


def youtube_id(url: str) -> str | None:
    """从常见 YouTube 链接里取出 11 位视频 ID。认不出就返回 None，不要猜。"""
    try:
        u = urllib.parse.urlsplit(url.strip())
    except ValueError:
        return None
    host = (u.hostname or "").lower()
    if host.startswith("www."):
        host = host[4:]
    if host not in _YT_HOSTS:
        return None
    if host == "youtu.be":
        cand = (u.path.strip("/").split("/") or [""])[0]
        return cand if _YT_ID.fullmatch(cand or "") else None
    q = urllib.parse.parse_qs(u.query)
    v = (q.get("v") or [None])[0]
    if v and _YT_ID.fullmatch(v):
        return v
    parts = [p for p in u.path.split("/") if p]
    for i, part in enumerate(parts[:-1]):
        if part in {"shorts", "embed", "live", "v", "e"} and _YT_ID.fullmatch(parts[i + 1]):
            return parts[i + 1]
    return None


def _slug(s: str, n: int = 48) -> str:
    t = re.sub(r"[^0-9A-Za-z\u4e00-\u9fff]+", "-", s).strip("-")
    return t[:n]


def archive_key(url: str) -> str:
    """归档目录名。YouTube 用视频 ID；其它链接用站点+路径的短名加稳定哈希。"""
    vid = youtube_id(url)
    if vid:
        return vid
    c = urllib.parse.urlsplit(url.strip())
    host = (c.hostname or "video").lower()
    if host.startswith("www."):
        host = host[4:]
    q = [(k, v) for k, v in urllib.parse.parse_qsl(c.query, keep_blank_values=True)
         if k not in _DROP_QUERY and not k.lower().startswith("utm_")]
    canon = urllib.parse.urlunsplit((
        (c.scheme or "https").lower(), host, c.path, urllib.parse.urlencode(q), ""))
    digest = hashlib.sha256(canon.encode()).hexdigest()[:8]
    base = _slug(f"{host}{c.path}")
    key = f"{base}-{digest}" if base else digest
    key = key.strip(".-") or digest
    if key in {".", ".."} or "/" in key or "\\" in key:
        key = digest
    return key[:96]


def _primary(lang: str) -> str:
    return (lang or "").lower().replace("_", "-").split("-", 1)[0]


def _lang_score(lang: str) -> int:
    l = lang.lower().replace("_", "-")
    if l in {"zh-hans", "zh-cn", "zh", "cmn-hans", "cmn"} or l.startswith(("zh-hans", "zh-cn")):
        return 0
    if l.startswith(("zh", "cmn", "yue")):
        return 1
    if l == "en" or l.startswith("en-"):
        return 2
    return 5


def _caption_kind(bucket: str, lang: str, original: str) -> str:
    if bucket == "manual":
        return "manual"
    if original and _primary(lang) == _primary(original):
        return "auto"
    if original and _primary(lang) != _primary(original):
        return "auto-translated"
    return "auto"


def pick_caption(subs: dict, auto: dict, original: str = "") -> tuple[str, str] | None:
    """在人工/自动字幕里挑一条。返回 (lang, kind)。

    人工优先于自动（哪怕人工不是中文——自动翻译的中文往往更差）。
    自动里优先原语言，其次中文，再次英文。跳过 live chat。
    """
    cands: list[tuple[int, int, str, str]] = []
    for lang in subs or {}:
        if not lang or lang.lower() in _LANG_SKIP:
            continue
        cands.append((0, _lang_score(lang), lang, "manual"))
    for lang in auto or {}:
        if not lang or lang.lower() in _LANG_SKIP:
            continue
        kind = _caption_kind("auto", lang, original)
        sc = _lang_score(lang)
        if kind == "auto":
            pri = 1
        elif sc <= 1:
            pri = 2
        elif sc == 2:
            pri = 3
        else:
            pri = 4
        cands.append((pri, sc, lang, kind))
    if not cands:
        return None
    cands.sort(key=lambda x: (x[0], x[1], x[2].lower()))
    _pri, _sc, lang, kind = cands[0]
    return lang, kind


def failure_hint(text: str) -> str:
    """把 yt-dlp 的报错翻成一句能执行的限制说明。不提供绕过登录墙的客户端。"""
    blob = text.lower()
    hints: list[str] = []
    if any(s in blob for s in (
        "not a bot", "sign in to confirm", "cookies-from-browser",
        "use --cookies", "login required", "sign in",
    )):
        hints.append(
            "平台要求登录，或把这次访问判成机器人。自己浏览器里能打开的话，"
            "重跑时加 --cookies-from-browser chrome（或 firefox / safari），"
            "也可以 --cookies /path/to/cookies.txt。数据中心 IP 上这道墙很常见。"
            "本技能不会换播放器客户端、也不会改用字幕来绕过它。")
    if any(s in blob for s in (
        "javascript runtime", "no supported javascript", "signature solving",
        "n challenge", "found 0 javascript", "yt-dlp-ejs",
    )):
        hints.append(
            "YouTube 签名需要 JS 运行时。安装 deno 或 node 并放进 PATH；"
            "本技能会启用其中已安装的。两个都没有时，YouTube 下不了。")
    if "ffmpeg" in blob or "ffprobe" in blob:
        hints.append("抽音频需要 ffmpeg 和 ffprobe。")
    if any(s in blob for s in (
        "private video", "video unavailable", "has been removed",
        "account associated", "this video is unavailable",
    )):
        hints.append("视频不可用、已删除，或只有登录账号能看。")
    if "age" in blob and any(s in blob for s in ("restrict", "confirm your age", "inappropriate")):
        hints.append("年龄限制通常也要 cookie。")
    if not hints:
        hints.append(
            "没下到音频。确认这是已经落地的点播（不录正在进行的直播）、本机有 ffmpeg。"
            "YouTube 遇登录墙时再加 cookie。官方字幕不是默认的替代方案。")
    out: list[str] = []
    for h in hints:
        if h not in out:
            out.append(h)
    return " ".join(out)


def _js_runtime_args() -> list[str]:
    """yt-dlp 默认只启用 deno。本机有 node 时一并启用，否则家用机器经常解不开签名。"""
    args: list[str] = []
    if shutil.which("deno"):
        args += ["--js-runtimes", "deno"]
    if shutil.which("node"):
        args += ["--js-runtimes", "node"]
    return args


def _cmd(extra: list[str]) -> list[str]:
    return [*_YTDLP, "--ignore-config", "--no-playlist", *_js_runtime_args(), *extra]


def _auth(browser: str, cookies: str) -> list[str]:
    a: list[str] = []
    if browser:
        a += ["--cookies-from-browser", browser]
    if cookies:
        a += ["--cookies", str(Path(cookies).expanduser())]
    return a


def _run(cmd: list[str], timeout: float | None = None) -> subprocess.CompletedProcess[str]:
    try:
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except FileNotFoundError:
        sys.exit("❌ 找不到 uvx。yaya-vdl 和 yaya-xdl 一样用 uvx 跑 yt-dlp，请先安装 uv。")
    except subprocess.TimeoutExpired:
        sys.exit("❌ yt-dlp 超时（探测阶段）。网络不稳或平台没响应，稍后重试。")


def _parse_info(stdout: str) -> dict:
    s = (stdout or "").strip()
    i = s.find("{")
    if i < 0:
        raise ValueError("yt-dlp 没有返回 JSON")
    obj, _end = json.JSONDecoder().raw_decode(s[i:])
    if not isinstance(obj, dict):
        raise ValueError("yt-dlp JSON 不是对象")
    return obj


def _is_live(info: dict) -> bool:
    if info.get("is_live"):
        return True
    return info.get("live_status") in {"is_live", "is_upcoming"}


def _merge_meta(path: Path, updates: dict) -> None:
    cur: dict = {}
    if path.exists():
        try:
            loaded = json.loads(path.read_text(encoding="utf-8"))
            if isinstance(loaded, dict):
                cur = loaded
        except (OSError, json.JSONDecodeError):
            cur = {}
    for k, v in updates.items():
        if v is None or v == "":
            continue
        cur[k] = v
    tmp = path.with_name(path.name + ".tmp")
    tmp.write_text(json.dumps(cur, ensure_ascii=False, indent=1) + "\n", encoding="utf-8")
    tmp.replace(path)


def _check_tools() -> None:
    missing = [b for b in ("uvx", "ffmpeg", "ffprobe") if shutil.which(b) is None]
    if missing:
        sys.exit(
            f"❌ 缺少 {'、'.join(missing)}。yt-dlp 用 uvx 拉起（零安装），"
            "抽音频需要 ffmpeg 和 ffprobe。")


def _probe(url: str, auth: list[str]) -> dict:
    p = _run(_cmd(["--no-warnings", "-J", "--skip-download", *auth, url]), timeout=180)
    out = (p.stdout or "").strip()
    if out == "null":
        out = ""
    if p.returncode != 0 or not out:
        tail = ((p.stderr or "") + ("\n" + out if out else ""))[-2000:]
        sys.stderr.write(tail.rstrip() + "\n")
        sys.exit("❌ 读不到视频信息。" + failure_hint(tail))
    try:
        return _parse_info(p.stdout)
    except (json.JSONDecodeError, ValueError) as e:
        tail = ((p.stderr or "") + "\n" + (p.stdout or ""))[-2000:]
        sys.stderr.write(tail + "\n")
        sys.exit(f"❌ 视频信息解析失败（{e}）。" + failure_hint(tail))


def _meta_from(info: dict, url: str) -> dict:
    dur = info.get("duration")
    try:
        dur_s = "" if dur is None else str(int(dur))
    except (TypeError, ValueError):
        dur_s = ""
    return {
        "id": info.get("id") or "",
        "url": url,
        "webpage_url": info.get("webpage_url") or "",
        "title": info.get("title") or "",
        "duration": dur_s,
        "uploader": info.get("uploader") or "",
        "extractor": info.get("extractor_key") or info.get("extractor") or "",
        "upload_date": info.get("upload_date") or "",
        "language": info.get("language") or "",
    }


def _audio_files(outdir: Path) -> list[Path]:
    """真正落盘的音频容器。不认 meta.json、captions.vtt、.part，也不认未改名的 audio.dl.*。"""
    return sorted(
        e for e in outdir.glob("audio.*")
        if e.is_file()
        and e.suffix.lower() in (VIDEO_EXT | AUDIO_EXT)
        and not e.name.startswith("audio.dl."))


def _download_audio(url: str, outdir: Path, auth: list[str]) -> Path:
    got = _audio_files(outdir)
    if got:
        log(f"音频已存在，跳过下载 ({_size(got[0].stat().st_size)})")
        return got[0]

    log("下载音频中（yt-dlp）…")
    p = _run(_cmd([
        "--no-warnings", "--newline", "-x", "--audio-format", "m4a",
        "-o", str(outdir / "audio.dl.%(ext)s"), *auth, url,
    ]))
    done = [e for e in outdir.glob("audio.dl.*")
            if e.is_file() and e.suffix.lower() in (VIDEO_EXT | AUDIO_EXT)]
    m4a = [e for e in done if e.suffix.lower() == ".m4a"]
    if not m4a:
        for residue in outdir.glob("audio.dl.*"):
            residue.unlink(missing_ok=True)
        tail = ((p.stdout or "") + "\n" + (p.stderr or ""))[-2000:]
        sys.stderr.write(tail + "\n")
        sys.exit("❌ 音频下载失败。" + failure_hint(tail))
    audio = outdir / "audio.m4a"
    m4a[0].replace(audio)
    for residue in outdir.glob("audio.dl.*"):
        residue.unlink(missing_ok=True)
    log(f"下载完成 {_size(audio.stat().st_size)}")
    return audio


def _download_captions(url: str, outdir: Path, auth: list[str], info: dict) -> Path | None:
    """有官方字幕就落成 captions.vtt。没有就返回 None，不当成失败。"""
    dest = outdir / "captions.vtt"
    if dest.exists() and dest.stat().st_size > 0:
        log("字幕已存在，跳过下载")
        return dest
    picked = pick_caption(
        info.get("subtitles") or {},
        info.get("automatic_captions") or {},
        str(info.get("language") or ""),
    )
    if not picked:
        log("这个视频没有可用的官方字幕（人工和自动都没有）。音频照常归档。")
        return None
    lang, kind = picked
    log(f"下载字幕 {lang}（{kind}）…")
    flag = "--write-subs" if kind == "manual" else "--write-auto-subs"
    p = _run(_cmd([
        "--no-warnings", "--skip-download", flag,
        "--sub-langs", lang, "--sub-format", "vtt/best", "--convert-subs", "vtt",
        "-o", str(outdir / "captions.dl"), *auth, url,
    ]))
    files = sorted(e for e in outdir.glob("captions.dl*.vtt") if e.is_file() and e.stat().st_size > 0)
    if not files:
        for residue in outdir.glob("captions.dl*"):
            residue.unlink(missing_ok=True)
        tail = ((p.stderr or "") + "\n" + (p.stdout or ""))[-500:]
        log(f"字幕没下到（{lang}）。音频已保留。{tail.strip()[:300]}")
        return None
    chosen = files[0]
    # 同语言可能落下不止一个容器，优先文件名里带语言标记的那个。
    lang_l = lang.lower()
    for f in files:
        if lang_l in f.name.lower():
            chosen = f
            break
    chosen.replace(dest)
    for residue in outdir.glob("captions.dl*"):
        residue.unlink(missing_ok=True)
    _merge_meta(outdir / "meta.json", {"caption_lang": lang, "caption_kind": kind})
    log(f"字幕就位 {dest.name}（{lang}，{kind}）")
    return dest


def main() -> int:
    ap = argparse.ArgumentParser(
        description="yaya-vdl：视频链接 → audio.m4a（下载即归档，不处理 X Space）")
    ap.add_argument("src", help="YouTube 或其它 yt-dlp 能下的视频链接")
    ap.add_argument("-o", "--outdir", default=None,
                    help="输出目录（默认 skill 自己的 out/<视频ID或稳定短名>/）")
    ap.add_argument("--captions", action="store_true",
                    help="同时保存官方字幕为 captions.vtt（没有就跳过，仍只保证音频）。"
                         "这不是转写，默认关闭。")
    ap.add_argument("--cookies-from-browser", default="",
                    help="从浏览器读 cookie 交给 yt-dlp，例如 chrome、firefox、safari。"
                         "用于登录墙和年龄限制。")
    ap.add_argument("--cookies", default="",
                    help="Netscape 格式的 cookie 文件")
    ap.add_argument("--print-key", action="store_true",
                    help="只打印归档目录名，不下载、不联网")
    args = ap.parse_args()

    url = args.src.strip()
    if is_space_url(url):
        sys.exit(
            "❌ 这是 X Space，不是普通视频。\n"
            "   只下载用 yaya-xdl，要笔记用 yaya-xspace。\n"
            "   yaya-vdl 不处理 Space，避免和 Space 专用下载逻辑缠在一起。")
    if not url.lower().startswith(("http://", "https://")):
        sys.exit("❌ yaya-vdl 只接受 http(s) 视频链接。本地文件请直接交给 yaya-asr 或 yaya-xspace。")

    if args.print_key:
        print(archive_key(url))
        return 0

    if args.cookies and not Path(args.cookies).expanduser().is_file():
        sys.exit(f"❌ cookie 文件不存在：{args.cookies}")

    _check_tools()
    if not shutil.which("deno") and not shutil.which("node"):
        log("PATH 里没有 deno 或 node。不需要签名的站点仍可下；YouTube 多半会解不开签名。")

    outdir = (Path(args.outdir).expanduser().resolve() if args.outdir
              else OUT_ROOT / archive_key(url))
    outdir.mkdir(parents=True, exist_ok=True)
    log(f"工作目录: {outdir}")

    audio_path = outdir / "audio.m4a"
    cap_path = outdir / "captions.vtt"
    need_audio = not (audio_path.exists() and audio_path.stat().st_size > 0)
    need_meta = not (outdir / "meta.json").exists()
    need_caps = bool(args.captions) and not (cap_path.exists() and cap_path.stat().st_size > 0)
    auth = _auth(args.cookies_from_browser, args.cookies)

    info: dict | None = None
    if need_audio or need_meta or need_caps:
        info = _probe(url, auth)
        if need_audio and _is_live(info):
            sys.exit("❌ 这是正在进行（或尚未开始）的直播。yaya-vdl 只归档已经落地的点播，等回放出来再下。")
        _merge_meta(outdir / "meta.json", _meta_from(info, url))
        if info.get("title"):
            dur = info.get("duration")
            dur_txt = "未知" if dur in (None, "None", "") else f"{dur}s"
            log(f"标题: {info.get('title')} | 时长: {dur_txt} | "
                f"{info.get('extractor_key') or ''}")

    audio = _download_audio(url, outdir, auth)
    if args.captions:
        if info is None and need_caps:
            info = _probe(url, auth)
        if info is not None and need_caps:
            _download_captions(url, outdir, auth, info)
        elif cap_path.exists():
            log("字幕已存在，跳过下载")
    log(f"音频就位: {audio}")
    print(str(audio))
    return 0


if __name__ == "__main__":
    sys.exit(main())
