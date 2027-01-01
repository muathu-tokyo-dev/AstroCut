#!/usr/bin/env bash
set -eu
root="$(dirname "$(readlink -f -- "$0")")"
for tool in ffmpeg ffprobe; do
  if ! command -v "$tool" >/dev/null; then
    echo "AstroCut needs $tool. Install the ffmpeg package first." >&2
    exit 1
  fi
done
export QT_QPA_FONTDIR="$root/assets/fonts"
export LOCALAPPDATA="${XDG_DATA_HOME:-$HOME/.local/share}"
export TMPDIR="${XDG_CACHE_HOME:-$HOME/.cache}/AstroCut/tmp"
mkdir -p -m 700 "$TMPDIR" "$LOCALAPPDATA/AstroCut"
exec "$root/python/bin/python3.12" -E -s -B "$root/main.py" "$@"
