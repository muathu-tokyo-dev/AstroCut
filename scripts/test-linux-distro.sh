#!/usr/bin/env bash
set -euo pipefail
source /etc/os-release
echo "Testing $PRETTY_NAME"
case "$ID" in
  debian)
    apt-get update -qq
    DEBIAN_FRONTEND=noninteractive apt-get install -y --no-install-recommends ffmpeg libxcb-cursor0 libxkbcommon-x11-0 libxcb-icccm4 libxcb-keysyms1 libxcb-shape0 libxcb-xinerama0 libxcb-render-util0 libgl1 libegl1 libopengl0 libpulse0 libasound2t64 libglib2.0-0t64 libpipewire-0.3-0t64 xvfb xauth x11-xkb-utils
    ;;
  fedora)
    dnf install -y --setopt=install_weak_deps=False ffmpeg-free xcb-util-cursor libxkbcommon-x11 xcb-util-wm xcb-util-keysyms xcb-util-renderutil libglvnd-glx libglvnd-egl libglvnd-opengl pulseaudio-libs alsa-lib glib2 pipewire-libs xorg-x11-server-Xvfb xorg-x11-xauth xkbcomp xkeyboard-config fontconfig tar gzip
    ;;
esac
mkdir -p "/tmp/App test"
tar -xzf /dist/*.tar.gz -C "/tmp/App test"
app="$(echo "/tmp/App test"/AstroCut-*)"
export ASTROCUT_SETTINGS=/tmp/test.ini QT_QPA_PLATFORM=xcb TMPDIR=/tmp LOCALAPPDATA=/tmp
ffmpeg -version >/dev/null
ffprobe -version >/dev/null
Xvfb :99 -screen 0 1280x800x24 -nolisten tcp &
export DISPLAY=:99
sleep 1
"$app/python/bin/python3.12" -E -s -B /tests/linux_fonts.py "$app"
