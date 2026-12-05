# yaya-vdl —— 视频音频下载（下载即归档）

一条命令：**YouTube 或其它视频链接 → 本地 audio.m4a**。只管下载，不管转写和蒸馏。X Space 请用 [yaya-xdl](../yaya-xdl/)，不要把两种下载塞进一个脚本。

```bash
bash skills/yaya-vdl/run.sh "https://www.youtube.com/watch?v=_h0ZHgeujpM"
bash skills/yaya-vdl/run.sh "<url>" -o /path/to/archive
bash skills/yaya-vdl/run.sh "<url>" --cookies-from-browser chrome   # 登录墙 / 年龄限制
bash skills/yaya-vdl/run.sh "<url>" --captions                      # 有官方字幕才多一个 captions.vtt
```

产物：`skills/yaya-vdl/out/<id>/audio.m4a`（YouTube 的 `<id>` 就是 11 位视频 ID；先下临时名，完整后才改成正式名）+ `meta.json`。

- 依赖：`uv`（`uvx --from yt-dlp --with yt-dlp-ejs`）+ `ffmpeg` / `ffprobe`。YouTube 签名还要 PATH 里有 deno 或 node。
- **登录墙要 cookie，没有就失败。** 不会换客户端、也不会改用字幕把失败伪装成成功。
- 不录正在进行的直播；一条命令只下一个视频，不拉整张播放列表。
- 要文字稿或干货笔记用 [yaya-xspace](../yaya-xspace/)（它会调用本 skill，再走本地 [yaya-asr](../yaya-asr/)）。`--captions` 只是把平台字幕存成 `captions.vtt`，不是转写。
