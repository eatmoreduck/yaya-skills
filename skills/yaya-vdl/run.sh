#!/usr/bin/env bash
# yaya-vdl —— 视频链接 → 本地 audio.m4a（下载即归档）
# 用法: ./run.sh "<YouTube 等视频链接>" [-o 输出目录] [--captions]
set -euo pipefail
cd "$(dirname "$0")"

if [ $# -lt 1 ]; then
  echo "用法: $0 \"<YouTube 等视频链接>\" [-o 输出目录] [--captions] [--cookies-from-browser 浏览器]" >&2
  exit 1
fi

# 纯标准库实现，系统 python3 即可（3.9+）
exec python3 vdl.py "$@"
