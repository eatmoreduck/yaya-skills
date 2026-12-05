---
name: yaya-vdl
description: Downloads audio from a YouTube or other video URL to a local m4a — archive-first, via yt-dlp. Use when the user shares a youtube.com / youtu.be / similar video link and asks to "下载视频音频", "只存音频", "把这期视频的声音存下来", or wants the audio without transcription. Not for X Spaces (use yaya-xdl). Optional --captions saves official subtitles beside the audio and does not transcribe. This is the download step yaya-xspace uses for non-Space video links.
version: 0.1.0
metadata:
  openclaw:
    homepage: https://github.com/eatmoreduck/yaya-skills#yaya-vdl
    requires:
      anyBins:
        - uv
        - ffmpeg
---

# yaya-vdl —— 视频音频下载（下载即归档）

**视频链接 → 本地 audio.m4a。** 只管下载这一件事。转写找 [yaya-asr](../yaya-asr/)，要干货笔记找 [yaya-xspace](../yaya-xspace/)（它会调用本 skill）。

X Space 不归这里。[yaya-xdl](../yaya-xdl/) 里有 Space ID 的专用处理，两种下载不混在一个脚本里。

## 何时使用

- 用户发来 YouTube / youtu.be，或其它 yt-dlp 能下的**点播**链接，只想把声音存下来
- 用户说「下载这个视频的音频」「先存下来」「只要 m4a」

**不适用**：

- X Space 链接或 13/14 位 Space ID → `yaya-xdl`（只存音频）或 `yaya-xspace`（要笔记）
- 要文字稿或干货笔记 → `yaya-xspace`（它下载后走本地转写再蒸馏）
- 手里已经是音频文件 → `yaya-asr`
- 正在进行的直播（等回放落地再下）
- 整个播放列表（一条命令只下链接指向的那一个视频，`--no-playlist`）

## 快速开始

```bash
bash {baseDir}/run.sh "https://www.youtube.com/watch?v=_h0ZHgeujpM"
bash {baseDir}/run.sh "<url>" -o /path/to/archive
bash {baseDir}/run.sh "<url>" --cookies-from-browser chrome
bash {baseDir}/run.sh "<url>" --captions
```

`--print-key` 只打印归档目录名，不下载、不联网。YouTube 的目录名就是 11 位视频 ID。

## 产物

默认归档到 skill 自己的 `out/`，一条视频一个目录：

```
skills/yaya-vdl/out/<id>/
├── audio.m4a      音频（先下临时名 audio.dl.*，完整后原子改名）
├── meta.json      标题、时长、上传日、extractor
└── captions.vtt   仅 --captions 且平台真有字幕时才有
```

`yaya-xspace` 调用时会把 `-o` 指到它自己的 `out/<id>/`，笔记和音频放在一起。单独跑本 skill 时，数据仍在 `yaya-vdl/out/`。

## 参数

| 参数 | 说明 |
|---|---|
| `-o DIR` | 输出目录。不传则 `out/<目录名>/` |
| `--captions` | 额外保存官方字幕为 `captions.vtt`。没有字幕就跳过，**音频照常留下**。这不是转写 |
| `--cookies-from-browser NAME` | **退路**。从 chrome / firefox / safari 等读 cookie 交给 yt-dlp——只有默认免登录客户端仍撞墙时才用得上 |
| `--cookies FILE` | **退路**。Netscape 格式的 cookie 文件，同上 |
| `--print-key` | 只打印目录名 |

字幕挑选顺序：人工字幕优先于自动字幕（哪怕人工不是中文）；自动字幕里优先原语言，其次中文，再次英文。自动翻译会在 `meta.json` 的 `caption_kind` 里标成 `auto-translated`。

## 必读边界

1. **默认免登录。** 公开视频先不传 cookies 走默认客户端（公开 IP 上实测直接可下，且能拿到纯音频流）；被墙时第二枪换免登录播放器客户端 `youtube:player_client=android_vr`（裸 `android` 常被 YouTube 降级成只返回 storyboard，`android_vr` 是仍给媒体流的等效方案）。两枪都撞登录墙/机器人校验（数据中心 IP 常见）才需要 `--cookies-from-browser chrome`（或 firefox / safari）或 `--cookies 文件`。选流 `-f ba/b --audio-quality 160K`：优先纯音频流；免登录客户端只给低清合一流（如 360p itag 18）时退到它——抽完音频只留 audio.m4a，不归档视频；重编码时上限 160K AAC（人声够听）。探测哪组参数成功，下载和字幕就用哪组，同一条视频不反复换客户端撞墙。失败时每次尝试的半截 `audio.dl.*` 都会清掉，不留垃圾。
2. **YouTube 签名需要 JS 运行时。** yt-dlp 默认只启用 deno。本技能在 PATH 里有 deno 或 node 时会显式启用。两个都没有，YouTube 解不开签名；不需要签名的直链仍可下。脚本用 `uvx --from yt-dlp --with yt-dlp-ejs`，EJS 组件留在 uv 缓存里。
3. **不录直播。** `is_live` / 尚未开始的场会直接拒绝。已经落地的回放可以下。
4. **一条链接一个视频。** 带 `list=` 的观看链接也只下这一个视频。
5. **年龄限制、会员、私享**通常同样要 cookie。视频已删除或地区不可用，下不了就是下不了。
6. **站点覆盖面 = 当前这版 yt-dlp。** B 站之类能下就能走，下不了就看 yt-dlp 的报错，本 skill 不给单个站点写特例。
7. **官方字幕是侧车，不是文字稿。** 要带说话人的转写，用 yaya-asr（Apple Silicon 走 MLX/GPU，其余平台走 faster-whisper/CPU）。要笔记，用 yaya-xspace，默认仍走本地转写。

## 环境

`uv`（yt-dlp 用 uvx 拉起，不用单独 pip install）+ `ffmpeg` 与 `ffprobe`。实现是标准库，系统 python3（3.9+）即可。
