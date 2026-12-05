#!/usr/bin/env python3
"""
yaya-xspace 发布 —— 一场 Space 的收听页 + 音频上云，成为自己的线上内容资产。

架构（全部 Cloudflare 免费档，一条命令搞定）：
  音频 → R2 桶（yaya-audio），经一个极小 Worker（yaya-audio-cdn）代理：
        支持 Range 请求（拖动进度条即点即播），Worker 免 10 万请求/天
  页面 → Cloudflare Pages（yaya-assets）：
        /            全部场次列表（manifest.json 生成，每次发布重建）
        /s/<id>/     单场收听页（distilled.html，音频指向 Worker 域名）

默认绝不发布（out/ 里有私人场）——只有显式 `--publish` 指定场次才上传。
发布即声明：该场为公开内容、发言者知情可接受。

用法:
    python3 publish.py <outdir> [--dry-run]
    （distill.py 会经 --publish 调用）
依赖：wrangler（npx，OAuth 已登录）；wrangler 未登录先 `npx wrangler login`。
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.parse
from pathlib import Path

import card    # 同目录：esc / parse_distilled
import page    # 同目录：收听页生成（audio_url 参数化）

SKILL_DIR = Path(__file__).resolve().parent
OUT_ROOT = SKILL_DIR / "out"
PUB_ROOT = OUT_ROOT / ".publish"      # 发布工位：manifest 源数据 + pages 持久页 + site 镜像（out/ 已 gitignore）
MANIFEST = PUB_ROOT / "manifest.json"  # 源数据（持久）；site/ 是派生物，每次发布全量重建
PAGES_DIR = PUB_ROOT / "pages"         # 每场收听页的持久副本（改模板后全量重建不丢场次）
SITE_DIR = PUB_ROOT / "site"
FAVICON_SRC = SKILL_DIR / "site-favicon.svg"  # 主站同款鸭子 logo（与 eatmoreduck.com 一致）
SITE_ASSETS = ["site-favicon.svg", "site-jbmono-400.woff2", "site-jbmono-500.woff2"]
# ↑ 随站点部署的主站资产：favicon + JetBrains Mono（收听页 mono 字体与主站一致）

R2_BUCKET = "yaya-audio"
WORKER_NAME = "yaya-audio-cdn"
PAGES_PROJECT = "yaya-assets"
PAGES_BASE = "https://audio.eatmoreduck.com"  # 自定义域（Pages 项目绑定的 production domain）

WORKER_JS = """export default {
  async fetch(request, env) {
    const url = new URL(request.url);
    const m = url.pathname.match(/^\\/audio\\/([A-Za-z0-9._\\-]+)$/);
    if (!m) return new Response('not found', { status: 404 });
    // R2 键带 audio/ 目录前缀；URL 的 /audio/ 是路由，正则消耗掉了，取键时补回
    const key = 'audio/' + decodeURIComponent(m[1]);
    const base = {
      'Content-Type': 'audio/mp4',
      'Accept-Ranges': 'bytes',
      'Cache-Control': 'public, max-age=86400',
    };
    let obj, status = 200, extra = {};
    const rng = request.headers.get('range');
    const mm = rng && /bytes=(\\d+)-(\\d*)/.exec(rng);
    if (mm) {
      const offset = Number(mm[1]);
      const length = mm[2] ? Number(mm[2]) - offset + 1 : undefined;
      obj = await env.R2.get(key, { range: { offset, length } });
      if (obj) {
        // R2 约定：obj.size 是对象总长，obj.range.length 是本次片段长
        const len = (obj.range && obj.range.length) || (obj.size - offset);
        status = 206;
        extra = { 'Content-Range': `bytes ${offset}-${offset + len - 1}/${obj.size}` };
      }
    } else {
      obj = await env.R2.get(key);
    }
    if (!obj) return new Response('not found', { status: 404 });
    return new Response(obj.body, { status, headers: { ...base, ...extra } });
  },
};
"""

WORKER_TOML = f"""name = "{WORKER_NAME}"
main = "worker.js"
compatibility_date = "2025-01-01"

[[r2_buckets]]
binding = "R2"
bucket_name = "{R2_BUCKET}"
"""


def log(msg: str) -> None:
    print(f"[{time.strftime('%H:%M:%S')}] {msg}", flush=True)


def wrangler(*args: str, timeout: int = 600, check: bool = True) -> str:
    """跑 wrangler 命令，返回 stdout+stderr（wrangler 的报错多在 stderr）。"""
    cmd = ["npx", "--yes", "wrangler", *args]
    p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    out = p.stdout + ("\n" + p.stderr if p.stderr.strip() else "")
    if check and p.returncode != 0:
        raise RuntimeError(f"wrangler {' '.join(args[:2])} 失败：\n{out[-800:]}")
    return out


def _ensure_worker() -> str:
    """确保 R2 桶 + Range 代理 Worker 就位，返回 Worker 公网基址。"""
    out = wrangler("r2", "bucket", "create", R2_BUCKET, check=False)
    if "10042" in out or "enable R2" in out.lower():
        sys.exit("❌ 这个 Cloudflare 账号还没开通 R2（免费档 10GB，流出流量免费）。\n"
                 "   开通：https://dash.cloudflare.com → 左侧 R2 → 按提示开通\n"
                 "   （需绑一张卡做验证；不放音频不产生扣费）。开通后重跑 --publish。")
    with tempfile.TemporaryDirectory(prefix="yaya-worker-") as td:
        td = Path(td)
        (td / "worker.js").write_text(WORKER_JS, encoding="utf-8")
        (td / "wrangler.toml").write_text(WORKER_TOML, encoding="utf-8")
        out = wrangler("deploy", "--config", str(td / "wrangler.toml"))
    m = re.search(r"https://[a-zA-Z0-9-]+\.[a-zA-Z0-9.-]+\.workers\.dev", out)
    if not m:
        raise RuntimeError(f"部署成功但没拿到 workers.dev 域名，输出：\n{out[-500:]}")
    return m.group(0).rstrip("/")


def _entry(outdir: Path, audio_url: str, ctype: str = "auto") -> dict:
    """单场 manifest 条目（资产库的"表结构"）+ 生成收听页 HTML。

    type 是来源类型位：space / interview / youtube / audio。
    auto：Space 链接 → space，YouTube 主机名 → youtube，其余 → audio。"""
    meta = {}
    mj = outdir / "meta.json"
    if mj.exists():
        meta = json.loads(mj.read_text(encoding="utf-8"))
    dist = card.parse_distilled((outdir / "distilled.md").read_text(encoding="utf-8"))
    if ctype == "auto":
        u = meta.get("url") or ""
        if "x.com/i/spaces" in u or "twitter.com/i/spaces" in u:
            ctype = "space"
        else:
            host = (urllib.parse.urlsplit(u).hostname or "").lower()
            if host.startswith("www."):
                host = host[4:]
            ctype = "youtube" if host in {
                "youtube.com", "m.youtube.com", "music.youtube.com",
                "youtube-nocookie.com", "youtu.be",
            } else "audio"
    duration_sec, chars = 0, 0
    lj = outdir / "audio.labeled.json"
    if lj.exists():
        try:
            segs = json.loads(lj.read_text(encoding="utf-8")).get("segments") or []
            if segs:
                duration_sec = int(float(segs[-1]["end"]))
                chars = sum(len(s.get("text") or "") for s in segs)
        except (OSError, json.JSONDecodeError, KeyError, ValueError):
            pass
    sid = meta.get("id") or outdir.name
    # URL 即结构：/<type>/<id>/（Pages 尾斜杠自动出 index.html，无需 .html 后缀）
    path = f"{ctype}/{sid}"
    # Space 日期：优先 meta.recorded_at（流水线落盘），回退音频 mtime（下载日≈办场日）
    # 注意 audio 路径在本函数内自取（publish() 的 audio 变量进不来）
    audio_file = outdir / "audio.m4a"
    date = meta.get("recorded_at") or time.strftime(
        "%Y-%m-%d", time.localtime(audio_file.stat().st_mtime))
    # write=False：只取 HTML 内容组装线上页，别把占位音频地址写进本地收听页
    # mast=True：线上版带主站同款报头（鸭子 logo + 回资产库）
    page_html = page.build(outdir, audio_url=audio_url, write=False, mast=True)
    summary = dist.get("summary") or ""
    return {"id": sid, "type": ctype, "lang": "zh", "path": path, "date": date,
            "title": dist.get("title") or meta.get("title") or sid,
            "summary": summary[:120], "url": meta.get("url") or "",
            "n_spk": dist.get("n_spk") or "", "duration_sec": duration_sec,
            "chars": chars, "published_at": time.strftime("%Y-%m-%d"),
            "page_html": page_html}


TYPE_LABEL = {"space": "SPACE", "interview": "INTERVIEW", "youtube": "YOUTUBE", "audio": "AUDIO"}

# 视觉语言与主站 eatmoreduck.com 瑞士精密编辑风对齐：微暖纸白底、#FFD23F 鸭黄信号色、
# 1060px 统一版心与家族式无框报头
SITE_CSS = {
    "bg": "#FAF9F5", "surface": "#FFFFFF", "ink": "#141413",
    "muted": "#727068", "hairline": "#CBC6B8", "accent": "#FFD23F",
    "serif": "'Serif Local','Noto Serif SC','Songti SC',serif",
    "mono": "'JetBrains Mono',ui-monospace,'SF Mono',Menlo,Consolas,monospace",
}


def _index_html(entries: list[dict]) -> str:
    e = card.esc
    c = SITE_CSS

    def _fmt_dur(sec: int) -> str:
        h, rem = divmod(sec, 3600)
        return f"{h}h{rem // 60:02d}m" if h else f"{sec // 60}min"
    cards = ""
    # 倒序：按 Space 日期（date，回退发布日），新的在前
    for idx, it in enumerate(sorted(entries, key=lambda x: (x.get("date") or x.get("published_at") or "",
                                                            x.get("published_at") or ""), reverse=True), 1):
        t = it.get("type") or "audio"
        label = TYPE_LABEL.get(t, t.upper())
        summary = f'<p class="sum">{e(it["summary"])}</p>' if it.get("summary") else ""
        meta_bits = [f"{idx:02d}", e(it.get("date") or it.get("published_at") or "")]
        if it.get("duration_sec"):
            meta_bits.append(_fmt_dur(int(it["duration_sec"])))
        if it.get("n_spk"):
            meta_bits.append(f'{e(str(it["n_spk"]))} speakers')
        if it.get("chars"):
            meta_bits.append(f'{int(it["chars"]):,} 字')
        cards += (f'<a class="card" data-type="{e(t)}" href="{e(it["path"])}/">'
                  f'<div class="row1"><h3>{e(it["title"])}</h3>'
                  f'<span class="badge">{e(label)}</span></div>'
                  f'<div class="meta"><span class="dt"></span>{" · ".join(meta_bits)}'
                  f'<span class="go">收听原声 ↗</span></div>'
                  f'{summary}</a>')
    return f"""<!DOCTYPE html><html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<link rel="icon" type="image/svg+xml" href="/site-favicon.svg">
<title>鸭鸭留声 · eatmoreduck 多吃鸭</title>
<style>
@font-face{{font-family:"JetBrains Mono";font-style:normal;font-weight:400;font-display:swap;
 src:url("/site-jbmono-400.woff2") format("woff2")}}
@font-face{{font-family:"JetBrains Mono";font-style:normal;font-weight:500;font-display:swap;
 src:url("/site-jbmono-500.woff2") format("woff2")}}
:root{{--bg:{c['bg']};--surface:{c['surface']};--ink:{c['ink']};--muted:{c['muted']};
 --hairline:{c['hairline']};--accent:{c['accent']};--ease-out:cubic-bezier(.16,1,.3,1)}}
*{{margin:0;padding:0;box-sizing:border-box}}
body{{background:var(--bg);color:var(--ink);line-height:1.78;
 font-family:-apple-system,BlinkMacSystemFont,'PingFang SC','Noto Sans SC','Microsoft YaHei',sans-serif;
 -webkit-font-smoothing:antialiased}}
::selection{{background:var(--accent);color:var(--ink)}}
.wrap{{max-width:1060px;margin:0 auto;padding:28px 28px 60px}}
@media (max-width:760px){{.wrap{{padding:22px 20px 48px}}}}
/* 家族统一报头：与主站 www.eatmoreduck.com 像素级对齐 */
.mast{{display:flex;justify-content:space-between;align-items:center;flex-wrap:wrap;gap:10px 18px;
 border-bottom:1.5px solid var(--ink);padding-bottom:14px;
 font-family:{c['mono']};font-size:12.5px}}
.mast .brand{{display:inline-flex;align-items:center;gap:8px;font-weight:500;
 color:var(--ink);text-decoration:none;letter-spacing:-.01em}}
.mast .brand img{{display:block;flex:none}}
.mast .brand-sep{{color:var(--muted);margin:0 2px}}
.mast .brand-zh{{font-style:normal;font-family:-apple-system,BlinkMacSystemFont,'PingFang SC','Noto Sans SC',sans-serif;
 font-weight:600;font-size:13px}}
.mast-links{{display:flex;align-items:center;flex-wrap:wrap;gap:8px 20px;margin-left:auto}}
.mast-links a{{color:var(--muted);text-decoration:none;padding:1px 0;transition:color .18s ease}}
.mast-links a:hover{{color:var(--ink);
 background:linear-gradient(transparent 62%,var(--accent) 62%,var(--accent) 96%,transparent 96%)}}
.hero{{padding:34px 0 22px}}
.kicker{{display:inline-flex;align-items:center;gap:8px;font-family:{c['mono']};
 font-size:11.5px;color:var(--muted);letter-spacing:.06em;margin-bottom:10px}}
.kicker-sq{{width:8px;height:8px;background:var(--accent);border:1.5px solid var(--ink)}}
h1{{font-family:{c['serif']};font-weight:900;font-size:clamp(32px,4.8vw,48px);
 line-height:1.2;margin:0 0 10px}}
h1 .hl{{background:linear-gradient(transparent 58%,var(--accent) 58%,var(--accent) 94%,transparent 94%);padding:0 3px}}
.sub{{font-family:{c['mono']};font-size:13px;color:var(--muted)}}
#filters{{display:flex;gap:8px;flex-wrap:wrap;margin:20px 0 22px}}
#filters .f{{border:1px solid var(--hairline);background:var(--surface);color:var(--ink);
 padding:5px 14px;font-size:12px;font-weight:500;cursor:pointer;letter-spacing:.05em;
 font-family:{c['mono']};transition:background .18s ease,border-color .18s ease}}
#filters .f:hover{{border-color:var(--ink);background:#FFF5CE}}
#filters .f.on{{background:var(--ink);color:var(--accent);border-color:var(--ink)}}
.card{{position:relative;display:block;background:var(--surface);border:1px solid var(--hairline);
 padding:20px 24px 18px;margin-bottom:14px;text-decoration:none;color:inherit;
 transition:transform .24s var(--ease-out),border-color .24s var(--ease-out),box-shadow .24s var(--ease-out)}}
.card::before{{content:"";position:absolute;top:-1px;left:-1px;right:-1px;height:3px;
 background:var(--accent);transform:scaleX(0);transform-origin:left center;transition:transform .3s var(--ease-out)}}
.card:hover{{transform:translateY(-2px);border-color:var(--ink);box-shadow:0 12px 28px -10px rgba(20,20,19,.1)}}
.card:hover::before{{transform:scaleX(1)}}
.card[hidden]{{display:none}}
.row1{{display:flex;justify-content:space-between;align-items:flex-start;gap:14px}}
.card h3{{font-family:{c['serif']};font-size:20px;font-weight:900;line-height:1.42}}
.card:hover h3{{background:linear-gradient(transparent 66%,var(--accent) 66%,var(--accent) 96%,transparent 96%);display:inline}}
.badge{{flex:none;background:#FFF5CE;border:1px solid rgba(20,20,19,.24);
 padding:2px 9px;font-size:10.5px;font-weight:500;letter-spacing:.06em;
 font-family:{c['mono']}}}
.card:hover .badge{{background:var(--accent);border-color:var(--ink)}}
.card .meta{{font-family:{c['mono']};font-size:12px;color:var(--muted);margin-top:9px;
 display:flex;align-items:center;gap:7px;flex-wrap:wrap}}
.card .dt{{width:7px;height:7px;border-radius:50%;background:#15803D;flex:none}}
.card .go{{margin-left:auto;color:var(--ink);font-weight:500}}
.card .sum{{font-size:14px;color:#3A3935;margin-top:10px;line-height:1.78}}
.foot{{margin-top:40px;border-top:1px solid var(--hairline);padding-top:18px;
 font-family:{c['mono']};font-size:12px;color:var(--muted);
 display:flex;justify-content:space-between;flex-wrap:wrap;gap:8px}}
.foot a{{color:var(--ink);text-decoration:none}}
.foot a:hover{{background:linear-gradient(transparent 62%,var(--accent) 62%,var(--accent) 96%,transparent 96%)}}
</style></head><body><div class="wrap">
<header><nav class="mast"><a class="brand" href="/"><img src="/site-favicon.svg" alt="eatmoreduck" width="20" height="20"><span>eatmoreduck <span class="brand-sep">/</span> <em class="brand-zh">鸭鸭留声</em></span></a><span class="mast-links"><a href="https://www.eatmoreduck.com/#contact" target="_blank" rel="noopener">公众号 ↗</a><a href="https://www.eatmoreduck.com/" target="_blank" rel="noopener">主站 ↗</a><a href="https://github.com/eatmoreduck/yaya-skills" target="_blank" rel="noopener">GitHub ↗</a></span></nav></header>
<div class="hero">
<div class="kicker"><span class="kicker-sq"></span>AUDIO ARCHIVE // YAYA-SKILLS</div>
<h1>把值得听的，<span class="hl">沉淀成资产</span>。</h1>
<p class="sub">语音内容 → 结论要点 + 原声归档，点哪段听哪段。平台回放会过期，这里长期在。</p>
</div>
<div id="filters"></div>
{cards}
<div class="foot"><span>© 2026 <a href="https://www.eatmoreduck.com/">eatmoreduck 多吃鸭</a> · 由 yaya-skills 本地蒸馏生成</span><span><a href="https://github.com/eatmoreduck/yaya-skills" target="_blank" rel="noopener">yaya-skills · MIT ↗</a></span></div>
</div>
<script>
const cards = [...document.querySelectorAll('.card')];
const types = [...new Set(cards.map(c => c.dataset.type))];
const box = document.getElementById('filters');
let active = null;
function chip(label, val) {{
  const b = document.createElement('button');
  b.className = 'f'; b.textContent = label;
  b.onclick = () => {{
    active = (active === val) ? null : val;
    box.querySelectorAll('.f').forEach(x => x.classList.remove('on'));
    if (active) b.classList.add('on');
    cards.forEach(c => c.hidden = !!(active && c.dataset.type !== active));
  }};
  box.appendChild(b);
  return b;
}}
chip('全部', null);
types.forEach(t => chip(t.toUpperCase(), t));
</script></body></html>"""


def _audio_exists(url: str) -> bool:
    """音频是否已在 R2（经 Worker HEAD 探测）——在就不重传，改模板重发布秒级。"""
    import urllib.request
    try:
        req = urllib.request.Request(url, method="HEAD")
        with urllib.request.urlopen(req, timeout=15) as r:
            return r.status in (200, 206)
    except Exception:
        return False


def publish(outdir: Path, dry_run: bool = False, ctype: str = "auto") -> dict:
    """发布单场：音频→R2，收听页+列表→Pages。返回 {listen_url, site_url}。"""
    outdir = outdir.resolve()
    md, audio = outdir / "distilled.md", outdir / "audio.m4a"
    if not md.exists():
        sys.exit(f"❌ {outdir} 下没有 distilled.md，先完整蒸馏")
    if not audio.exists():
        sys.exit(f"❌ {outdir} 下没有 audio.m4a（音频被删的场发不了，回放还在就重跑一遍下载）")
    SITE_DIR.mkdir(parents=True, exist_ok=True)

    sid_full = (outdir / "meta.json")
    sid = "space"
    if sid_full.exists():
        sid = json.loads(sid_full.read_text(encoding="utf-8")).get("id") or outdir.name
    audio_key = f"audio/{sid}.m4a"

    if dry_run:
        # 离线组装：不碰 Cloudflare，Worker 域名用占位（只看站点结构与页面效果）
        worker_base = f"https://{WORKER_NAME}.example.workers.dev"
        log(f"① dry-run：跳过 R2/Worker，音频地址用占位 {worker_base}")
    else:
        log("① 准备 R2 桶与 Range 代理 Worker…")
        worker_base = _ensure_worker()
        log(f"   Worker: {worker_base}")
    audio_url = f"{worker_base}/{audio_key}"

    log("② 生成线上版收听页…")
    entry = _entry(outdir, audio_url, ctype=ctype)

    if not dry_run:
        if _audio_exists(audio_url):
            log("③ 音频已在 R2，跳过上传")
        else:
            log(f"③ 上传音频到 R2（{audio.stat().st_size/1e6:.0f}MB，几分钟看带宽）…")
            wrangler("r2", "object", "put", f"{R2_BUCKET}/{audio_key}",
                     f"--file={audio}", "--remote", timeout=1800)

    # ④ 组装站点：manifest upsert（v2，源数据在 site 外持久）→ 收听页存持久目录
    #    → site 全量重建（pages 拷入 + manifest + 索引页 + favicon）
    log("④ 组装站点与索引页…")
    PUB_ROOT.mkdir(parents=True, exist_ok=True)
    try:
        data = json.loads(MANIFEST.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        data = []
    entries = data.get("entries") if isinstance(data, dict) else data
    entries = [m for m in (entries or []) if m.get("id") != entry["id"]]
    entries.append({k: v for k, v in entry.items() if k != "page_html"})
    MANIFEST.write_text(json.dumps({"version": 2, "entries": entries},
                                   ensure_ascii=False, indent=1), encoding="utf-8")
    # 本场的线上页写进持久目录（改模板后重发布不丢其他场次）
    page_dir = PAGES_DIR / entry["path"]
    page_dir.mkdir(parents=True, exist_ok=True)
    (page_dir / "index.html").write_text(entry["page_html"], encoding="utf-8")
    # site/ 是纯派生物：pages 拷入 + manifest + 索引 + favicon，旧结构不残留
    if SITE_DIR.exists():
        shutil.rmtree(SITE_DIR)
    SITE_DIR.mkdir(parents=True, exist_ok=True)
    if PAGES_DIR.exists():
        shutil.copytree(PAGES_DIR, SITE_DIR, dirs_exist_ok=True)
    (SITE_DIR / "manifest.json").write_text(
        json.dumps({"version": 2, "entries": entries}, ensure_ascii=False, indent=1),
        encoding="utf-8")
    for asset in SITE_ASSETS:
        src = SKILL_DIR / asset
        if src.exists():
            shutil.copy2(src, SITE_DIR / asset)
    (SITE_DIR / "index.html").write_text(_index_html(entries), encoding="utf-8")

    if dry_run:
        log("✔ dry-run 完成：站点已组装在 " + str(SITE_DIR) + "，未上传")
        return {"listen_url": "(dry-run)", "site_url": "(dry-run)"}

    log("⑤ 部署到 Cloudflare Pages…")
    # --force 绕过 wrangler 4.x 的"新 Pages"代理（该代理在 project create 时
    # 误报 static files 检测失败）；项目建好后后续命令自动走经典通道，无需再加
    wrangler("pages", "project", "create", PAGES_PROJECT,
             "--production-branch=main", "--force", check=False)  # 已存在不算错
    wrangler("pages", "deploy", str(SITE_DIR), f"--project-name={PAGES_PROJECT}",
             "--branch=main", "--commit-dirty=true")  # 固定生产分支，别跟本地 git 分支走

    listen = f"{PAGES_BASE}/{entry['path']}/"
    log("=" * 60)
    log(f"🎉 已发布：{listen}")
    log(f"📚 资产库：{PAGES_BASE}")
    log("=" * 60)
    return {"listen_url": listen, "site_url": PAGES_BASE}


def main() -> int:
    args = [a for a in sys.argv[1:] if not a.startswith("--")]
    if not args:
        sys.exit("用法: python3 publish.py <outdir> [--dry-run] [--type space|interview|youtube|audio]")
    ctype = "auto"
    if "--type" in sys.argv:
        i = sys.argv.index("--type")
        ctype = sys.argv[i + 1] if i + 1 < len(sys.argv) else "auto"
    publish(Path(args[0]).expanduser().resolve(),
            dry_run="--dry-run" in sys.argv, ctype=ctype)
    return 0


if __name__ == "__main__":
    sys.exit(main())
