#!/usr/bin/env python3
"""yaya 单元测试：分流逻辑 + yaya-vdl「默认免登录、只下音频」的行为契约。

纯标准库（unittest），不联网、不下载。跑法（系统 python3 ≥ 3.10 即可，
代码用 `from __future__ import annotations`，3.9 也能跑）：

    python3 -m unittest discover -s tests -v
"""

from __future__ import annotations

import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO / "skills" / "yaya-vdl"))
sys.path.insert(0, str(REPO / "skills" / "yaya-xspace"))

import vdl            # noqa: E402
import distill        # noqa: E402


class TestSpaceRouting(unittest.TestCase):
    """分流：Space 归 xdl/xspace，视频归 vdl。两边判断必须一致。"""

    def test_space_urls(self):
        for s in (
            "https://x.com/i/spaces/1oKMvNAwRdNGQ",
            "https://twitter.com/i/spaces/1oKMvNAwRdNGQ?s=20",
            "1oKMvNAwRdNGQ",        # 13 位裸 ID
            "1a2b3c4d5e6f7a",        # 14 位裸 ID（X 已扩位）
            "https://x.com/i/spaces/1oKMvNAwRdNGQ/peek",
        ):
            self.assertTrue(vdl.is_space_url(s), s)
            self.assertEqual(distill.classify_src(s), "space", s)

    def test_video_urls_not_space(self):
        for s in (
            "https://www.youtube.com/watch?v=_h0ZHgeujpM",
            "https://youtu.be/_h0ZHgeujpM",
            "https://www.bilibili.com/video/BV1xx411c7mD",
        ):
            self.assertFalse(vdl.is_space_url(s), s)
            self.assertEqual(distill.classify_src(s), "video", s)

    def test_bare_id_length_guard(self):
        # 12 位 / 15 位裸字符串不是 Space（位数防误伤，只认 13/14）
        self.assertFalse(vdl.is_space_url("a1b2c3d4e5f6"))
        self.assertFalse(vdl.is_space_url("a1b2c3d4e5f6g7h"))

    def test_local_and_missing(self):
        with tempfile.TemporaryDirectory() as d:
            f = Path(d) / "rec.m4a"
            f.write_bytes(b"x")
            self.assertEqual(distill.classify_src(str(f)), "local")
            self.assertEqual(distill.classify_src(str(Path(d) / "nope.mp4")), "missing")
            self.assertEqual(distill.classify_src("plain-words"), "space")  # 非 http 非本地 → Space 路径兜底


class TestYoutubeId(unittest.TestCase):
    def test_watch(self):
        self.assertEqual(vdl.youtube_id("https://www.youtube.com/watch?v=_h0ZHgeujpM&t=42s"), "_h0ZHgeujpM")

    def test_short_forms(self):
        self.assertEqual(vdl.youtube_id("https://youtu.be/_h0ZHgeujpM?t=1"), "_h0ZHgeujpM")
        self.assertEqual(vdl.youtube_id("https://www.youtube.com/shorts/_h0ZHgeujpM"), "_h0ZHgeujpM")
        self.assertEqual(vdl.youtube_id("https://www.youtube.com/embed/_h0ZHgeujpM"), "_h0ZHgeujpM")

    def test_non_youtube_is_none(self):
        self.assertIsNone(vdl.youtube_id("https://www.bilibili.com/video/BV1xx411c7mD"))
        self.assertIsNone(vdl.youtube_id("https://www.youtube.com/watch?v=tooshort"))
        self.assertIsNone(vdl.youtube_id("not a url"))

    def test_archive_key(self):
        self.assertEqual(vdl.archive_key("https://youtu.be/_h0ZHgeujpM?t=9"), "_h0ZHgeujpM")
        # 非 YouTube：去 utm/裸 t 等参数后仍稳定
        a = vdl.archive_key("https://example.com/v/abc?utm_source=x")
        b = vdl.archive_key("https://example.com/v/abc?utm_source=y")
        self.assertEqual(a, b)


class TestVdlNoLoginAudioOnly(unittest.TestCase):
    """「默认先不登录、只下音频」的行为契约。"""

    def test_first_attempt_is_cookie_free(self):
        tries = vdl._attempts([])
        self.assertEqual(len(tries), 2)
        # 第一枪：默认客户端、不带 cookies（公开 IP 上就能下）
        label, extra = tries[0]
        self.assertEqual(extra, [])
        # 第二枪：android_vr 免登录客户端（被墙 IP 的等效方案）
        label, extra = tries[1]
        self.assertIn("player_client=android_vr", " ".join(extra))
        self.assertNotIn("--cookies", extra)
        self.assertNotIn("--cookies-from-browser", extra)

    def test_cookies_are_only_a_fallback(self):
        tries = vdl._attempts(["--cookies", "/tmp/c.txt"])
        self.assertEqual(len(tries), 3)
        # 前两枪都免登录：不给 cookies 留位置
        for _label, extra in tries[:2]:
            self.assertNotIn("--cookies", extra)
        third_label, third = tries[2]
        self.assertIn("--cookies", third)
        self.assertEqual(third, ["--cookies", "/tmp/c.txt"])  # 默认客户端 + cookies

    def test_download_cmd_audio_only(self):
        base = ["--no-warnings", "--newline", "-x", "--audio-format", "m4a", *vdl._AUDIO_FMT]
        self.assertIn("-x", base)
        self.assertEqual(base[base.index("--audio-format") + 1], "m4a")
        # 音频流优先；免登录降级时退到低清合一流，抽完只留 audio.m4a
        self.assertEqual(base[base.index("-f") + 1], "ba/b")
        # 重编码不超 160K（人声够听，不上默认 ~350k VBR）
        self.assertEqual(base[base.index("--audio-quality") + 1], "160K")

    def test_global_cmd_has_no_playlist(self):
        cmd = vdl._cmd([])
        self.assertIn("--no-playlist", cmd)
        self.assertIn("--ignore-config", cmd)

    def test_failure_hint_points_to_cookies_not_silence(self):
        hint = vdl.failure_hint("Sign in to confirm you're not a bot")
        self.assertIn("cookies", hint)
        self.assertIn("android_vr", hint)       # 说明免登录客户端已经试过
        self.assertNotIn("不会换播放器客户端", hint)

    def test_failure_hint_on_degraded_formats(self):
        hint = vdl.failure_hint("ERROR: Requested format is not available")
        self.assertIn("storyboard", hint)


if __name__ == "__main__":
    unittest.main(verbosity=2)
