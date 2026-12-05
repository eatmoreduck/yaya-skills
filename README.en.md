# yaya-skills

English | [简体中文](README.md)

![yaya-skills](assets/banner.png)

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![GitHub Stars](https://img.shields.io/github/stars/eatmoreduck/yaya-skills?style=social)](https://github.com/eatmoreduck/yaya-skills)
[![Works with](https://img.shields.io/badge/Works%20with-Claude%20Code%20%7C%20Codex%20%7C%20Cursor%20%7C%20Windsurf%20%7C%20ZCode-blueviolet)](#install)
![Platform](https://img.shields.io/badge/macOS%20Apple%20Silicon%20%2F%20Linux%20x86__64-black)
![Local](https://img.shields.io/badge/audio-never%20leaves%20your%20machine-success)

> **Wave 1: turn X Space audio into text.** You catch something great while driving or cooking and want to note it down — but your hands are busy. By the time you're free, all that's left is a vague impression, and the replay gets deleted after 30 days anyway. One link turns a two-hour Space into speaker-grouped notes with every quotable line preserved verbatim — **plus a ready-to-post share card**.

**yaya-skills is a toolset that helps writers work faster.** Wave 1 is a **distiller for X Spaces** ([yaya-xspace](skills/yaya-xspace/)): it turns Spaces you had no time to listen to into ready-to-use notes, backed by atomic skills for download / transcription / speaker separation. The same command also accepts YouTube and other video links (download is a separate atomic skill; transcription and distillation are not reimplemented). Wave 2 is its reverse — **scripts into listenable material** ([yaya-corpus](skills/yaya-corpus/)): turn a draft into audio with bilingual subtitles. More tools for writers will follow. Audio never leaves your machine.

> Note: the distilled notes are written in Chinese (the pipeline is tuned for Chinese-language Spaces).

## Quick start (the hero scenario)

```bash
bash skills/yaya-xspace/run.sh "https://x.com/i/spaces/<13-char-id>"
# → skills/yaya-xspace/out/<id>/distilled.md

# Same command, with a video link
bash skills/yaya-xspace/run.sh "https://www.youtube.com/watch?v=_h0ZHgeujpM"
# → skills/yaya-xspace/out/<_h0ZHgeujpM>/audio.m4a
# → skills/yaya-xspace/out/<_h0ZHgeujpM>/distilled.md
```

Models download automatically on first run. A two-hour Space takes about 30 minutes on Apple Silicon — GPU transcription and speaker separation run in parallel (Linux runs on CPU: a 120-second slice measured at roughly 1/4 the GPU transcription speed; full sessions not yet benchmarked — see the yaya-asr docs).

Video links still use local yaya-asr by default; official captions are not swapped in just because they exist. The transcription engine is picked per platform: Apple Silicon uses MLX/GPU, Linux uses faster-whisper on CPU (slower — slice-level measurements in the yaya-asr docs; Windows shares the code path, untested). YouTube downloads are login-free by default (default client → android_vr, both without cookies); only when both hit a sign-in wall or age gate, add `--cookies-from-browser chrome`. Pass `--use-captions` only when you explicitly skip local transcription (no speaker separation; if the platform has no captions, the run falls back to ASR). Audio only, no notes: `bash skills/yaya-vdl/run.sh "<url>"`. A single-speaker talk should pass `--speakers 1` (omit it and a video uses automatic clustering; a Space still defaults to 12).

## See it on a real session

The full pipeline output of a real 119-minute Space — **["Noise After: Why Your IP Needs Its Own 'Theory'"](https://x.com/i/spaces/1AKEmvYqbrOKL)** (Chinese, 10 speakers — on personal IP, persona and monetization):

| Artifact | What you're looking at |
|---|---|
| [**distilled.png**](demo/1AKEmvYqbrOKL/distilled.png) | ★ **The one-image card** — the notes auto-rendered into a share card, ready to post |
| [**distilled.md**](demo/1AKEmvYqbrOKL/distilled.md) | ★ The final distilled notes (Chinese): one-line summary / key conclusions / per-speaker points / master term list / disagreements / action items |
| [Speaker-labeled transcript (excerpt)](demo/1AKEmvYqbrOKL/dialog-excerpt.txt) | Intermediate artifact: raw audio → who-said-what (full transcript: 29,930 chars, 10 speakers) |

<img src="demo/1AKEmvYqbrOKL/distilled.png" width="520" alt="Share card (Swiss style, full-length card — click to enlarge)">

Four card styles are built in — switch with `--style` (click a name to open the full-size card):

- [**Swiss**](assets/styles/swiss.png) (default) — off-white, heavy grotesk, red sound-wave arcs, hairlines
- [**Editorial**](assets/styles/editorial.png) — cream paper, Songti serif, vermilion blocks, newsprint feel
- [**Riso**](assets/styles/riso.png) — risograph blue/orange misregistration, halftone dots
- [**Midnight**](assets/styles/midnight.png) — dark, gold hairlines, serif, premium feel

> 119 minutes of audio → a distilled note plus a share card in 29.5 minutes (GPU transcription and CPU speaker separation run in parallel the whole way). Source Space ID: `1AKEmvYqbrOKL`. X replays expire after 30 days — the text artifacts are archived here; the audio stays in the local `out/`. There is also an experimental hand-drawn style, `hand`.

## Architecture

<img src="assets/architecture.png" width="440" alt="yaya-skills pipeline">

**Layering rule: upper layers depend on lower ones, one direction only.**

- **Atomic skills know nothing about each other**: `yaya-xdl` only downloads Spaces — a link in, `audio.m4a` out (download = archive); `yaya-vdl` only downloads ordinary videos — a YouTube-or-similar link in, `audio.m4a` out, and it does not know what a Space is; `yaya-asr` only transcribes — audio in, speaker-labeled text out; `yaya-diarize` only separates — audio in, a "who spoke when" timeline out; `yaya-corpus` only synthesizes — a script in, MP3 + bilingual subtitles out. No business concepts in any of them.
- **`yaya-asr` is a pipeline inside**: transcription (Apple Silicon = MLX/GPU, other platforms = faster-whisper on CPU) spawns separation ([yaya-diarize](skills/yaya-diarize/), CPU) in a background process the moment it starts. Both run **in parallel** without contending for resources.
- **`yaya-corpus` is the mirror image of `yaya-asr`**: one turns sound into text, the other turns text into sound. They share no code and each has its own environment — they complement each other conceptually only.
- **`yaya-xspace` is the orchestrator**: a Space link calls xdl, any other video link calls vdl, then both call asr and the same distillation step. Every stage is invoked through the sibling skill's `run.sh` — no duplicated implementation.

The payoff of this split is straightforward: only want a Space archived? Use `yaya-xdl`. Only want a video's audio archived? `yaya-vdl`. Only need speaker turns? `yaya-diarize`. Need a transcript? `yaya-asr`. Want a script turned into audio? `yaya-corpus`. Notes from a Space or a video need `yaya-xspace`.

> 📐 **Implementation details and measured performance** live in [TECHNICAL.md](TECHNICAL.md) (in Chinese): model list, caching, parallel design, per-stage timings (119-minute audio → a 29.3-minute run).

## Why this exists

**Good content has to be saved before it can be processed.** X offers no archive or search for Spaces, and replays are deleted after 30 days — **download is archiving**, otherwise that audio is gone forever. What you save no longer evaporates with a platform's policies: note by note, it compounds into a content library of your own — cite it any time, replay it any time.

Running locally also means: free, zero logins, no cloud accounts.

## Skills

**Hero (scenario skill)**

| Skill | What it does |
|---|---|
| [yaya-xspace](skills/yaya-xspace/) | X Space or video link → distilled Chinese notes (verbatim quotes / key terms / enumerations fully preserved). Video links still use local transcription by default |

**Supporting (atomic skills — the pipeline above is built from these, usable standalone)**

| Skill | What it does |
|---|---|
| [yaya-vdl](skills/yaya-vdl/) | YouTube and other video links → audio.m4a (download = archive; not for Spaces) |
| [yaya-xdl](skills/yaya-xdl/) | X Space link → audio.m4a (download = archive) |
| [yaya-asr](skills/yaya-asr/) | Any audio/video → speaker-labeled text (transcribe ∥ separate, in parallel) |
| [yaya-diarize](skills/yaya-diarize/) | Audio → speaker timeline turns.json (who spoke when) |
| [yaya-corpus](skills/yaya-corpus/) | Narration scripts (docx, PDF, plain text) → proofread & translated → listenable material: MP3 + bilingual subtitles + embedded tags (the mirror of yaya-asr: text in, audio out) |

## Roadmap

- ✅ **Wave 1**: X Space → notes + share card (the pipeline above)
- ✅ **Wave 2**: scripts → listenable material ([yaya-corpus](skills/yaya-corpus/): proofread/translate → MP3 + bilingual subtitles + embedded tags, the mirror of Wave 1)
- ✅ **Video links**: on-demand videos yt-dlp can fetch (YouTube and others) enter the same `yaya-xspace` command ([yaya-vdl](skills/yaya-vdl/) downloads → yaya-asr transcribes → the existing distillation). Official captions require an explicit `--use-captions`; they do not replace local transcription by default
- 🔜 **Next**: web-first outputs & self-hosted archiving — each session becomes an interactive page (click a segment, hear that moment), audio lands in your own storage; the 30-day replay expiry is no longer the end
- 🔜 **Later**: more tools for writers (transcription, separation, and synthesis stay atomic — a new source plugs into the orchestrator)

## Models (auto-downloaded on first run, nothing to prepare)

| Model | Purpose | Size | Location | Source |
|---|---|---|---|---|
| whisper-large-v3-turbo (MLX or CTranslate2 build, picked per platform) | Transcription | **~1.5GB** | `~/.cache/huggingface/` (shared globally) | HuggingFace |
| pyannote segmentation + CAM++ voiceprint | Speaker separation | ~33MB | `skills/yaya-asr/models/` (gitignored) | GitHub Releases |
| Kokoro-82M (for yaya-corpus) | Text-to-speech | ~337MB | `skills/yaya-corpus/models/kokoro/` (gitignored) | GitHub Releases |

- All are **token-free**; they download on the first run of the corresponding skill and never again.
- Downloading Whisper requires access to HuggingFace. On unstable networks set a mirror first: `export HF_ENDPOINT=https://hf-mirror.com`.
- Disk-sensitive? The 1.5GB transcription model is the big one; separation models are 33MB and Kokoro is ~337MB.

## Where your data lives (outputs & archives)

**Data follows the skill**: outputs, audio archives and caches all live under the skill's own `out/` — deleting the skill folder deletes the data, and `git pull` updates leave it untouched (`out/` is gitignored).

```
skills/yaya-xspace/out/<id>/        ← one directory per session (a Space id, or a YouTube 11-character video id)
├── audio.m4a                        audio archive (kept by default — download = archive)
├── distilled.md                     ★ the distilled notes
├── audio.labeled.json / audio.dialog.txt / …   transcript artifacts
└── .audio.asr/                      intermediate caches (deleting only costs recompute time)
```

- Deleting one session = deleting one directory. Don't want the audio kept? Add `--no-keep-audio`.
- ⚠️ `out/` is your private data (notes + audio) and is listed in `.gitignore` — it will never be committed. (`demo/` is a hand-picked public sample, unrelated to `out/`.)

## Install

Skills are plain Markdown + scripts (the Agent Skills format) — **not bound to any single agent**. Claude Code, Codex, Cursor, Windsurf, ZCode, and anything else that supports the format can install and run them.

```bash
# Option 1: plugin marketplace (incremental updates)
/plugin marketplace add eatmoreduck/yaya-skills
/plugin install yaya-skills@yaya-skills

# Option 2: skills CLI
npx skills add eatmoreduck/yaya-skills

# Option 3: manual (project-level)
# Copy or symlink the skills/<name>/ directories you need into <project>/.agents/skills/
# ⚠️ yaya-xspace depends on yaya-xdl (Spaces) or yaya-vdl (other videos), plus yaya-asr; yaya-asr depends on yaya-diarize — copying one alone breaks it
```

## Design principles

1. **Local-first**: if it can run locally, it never touches the cloud. Audio never leaves your machine (transcription is fully local; only the extracted text goes to the LLM).
2. **Cut filler, never information**: distillation means removing redundancy, not summarizing away substance. Quotable lines, key terms, and enumerations must survive intact.
3. **Atomic capabilities, decoupled from business**: `yaya-asr` doesn't know what a Space is; scenario skills only add the part that is uniquely theirs.
4. **Honest boundaries**: every skill states what it cannot do, instead of pretending to handle everything.

## Repository layout

```
yaya-skills/
├── .claude-plugin/
│   └── marketplace.json     ★ declares which skills this repo ships
├── demo/                    ★ sample output from a real session (hand-picked, public)
├── skills/
│   ├── yaya-asr/            atomic (no deps)
│   │   ├── SKILL.md
│   │   ├── README.md
│   │   ├── run.sh
│   │   ├── scripts/asr.py
│   │   └── models/          separation models (gitignored, auto-downloaded)
│   ├── yaya-vdl/            atomic (no deps)
│   │   └── SKILL.md / README.md / run.sh / vdl.py
│   ├── yaya-xdl/            atomic (no deps)
│   │   └── SKILL.md / README.md / run.sh / xdl.py
│   ├── yaya-diarize/        atomic (no deps)
│   │   └── SKILL.md / README.md / run.sh / diarize.py
│   ├── yaya-corpus/         atomic (no deps)
│   │   ├── SKILL.md
│   │   ├── README.md
│   │   ├── run.sh
│   │   ├── scripts/         extract / decrypt / synthesize / subtitles / tags
│   │   └── models/kokoro/   TTS model (gitignored, auto-downloaded)
│   └── yaya-xspace/         scenario orchestrator (Space→yaya-xdl, video→yaya-vdl, transcript→yaya-asr)
│       ├── SKILL.md
│       ├── README.md
│       ├── run.sh
│       ├── distill.py
│       ├── card.py          share-card renderer: distilled.md → 5-style PNG
│       ├── page.py          listen page: notes + transcript + audio, click-to-listen
│       ├── publish.py       publisher: audio → R2, pages → Cloudflare Pages (--publish)
│       ├── fonts/           handwriting fonts (OFL, used by the renderer)
│       └── out/             outputs & audio archives (gitignored — data follows the skill)
├── README.md
└── TECHNICAL.md             architecture overview + measured performance
```

## Adding a new skill

This repo is **one repository, many skills**. Three steps:

1. **Create the directory**: `skills/yaya-<name>/` with a `SKILL.md` (the frontmatter must include `name`/`description` — the description decides when an agent thinks to use it).
2. **Register**: add one line `"./skills/yaya-<name>"` to `plugins[0].skills[]` in `.claude-plugin/marketplace.json`. **This step is mandatory**: when `source` is `"./"` with an explicit skills list, only the listed directories are loaded — `skills/` is not scanned automatically.
3. **Declare dependencies**: if it depends on another skill in this repo (e.g. yaya-asr), state the dependency direction and the addressing path in its SKILL.md (the current convention: sibling directory `../yaya-asr`), and what happens when it's missing.

Keep the `yaya-` prefix for all skills. A local skill directory (e.g. `~/.zcode/skills/`) is a different thing from this repo: the repo is the source; installation happens via the marketplace or manual symlinks.

## Naming

All skills use the `yaya-` prefix.

## Follow & Contact

<table>
  <tr>
    <td align="center" width="50%">
      <img src="assets/official-account.jpg" width="200" alt="WeChat official account QR"><br>
      <sub>WeChat Official Account 「多吃鸭」 · updates, requests, chat</sub>
    </td>
    <td align="center" width="50%">
      <img src="assets/wechat-personal-qr.png" width="200" alt="Personal WeChat QR"><br>
      <sub>Personal WeChat · questions & requests, I reply fast</sub>
    </td>
  </tr>
</table>

## License

MIT
