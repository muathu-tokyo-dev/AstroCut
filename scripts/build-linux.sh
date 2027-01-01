#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "$0")/.."
test "$(uname -sm)" = "Linux x86_64"
scratch="$(mktemp -d)"
version="$(python3 -c 'from editor import __version__; print(__version__)')"
name="AstroCut-$version-Linux-x86_64"
root="$scratch/$name"
mkdir -p "$root" dist
export UV_PYTHON_INSTALL_DIR="$scratch/interpreters"
uv python install 3.12 --no-bin
exe="$(uv python find --managed-python 3.12)"
runtime="$(dirname "$(dirname "$(readlink -f "$exe")")")"
test "$runtime" != /usr
test -d "$runtime/lib/python3.12"
cp -a "$runtime/." "$root/python"
py="$root/python/bin/python3.12"
site="$root/python/lib/python3.12/site-packages"
sed 's/^opencv-python>/opencv-python-headless>/' requirements.txt > "$scratch/requirements.txt"
uv pip install --python "$py" --target "$site" --link-mode copy --only-binary :all: -r "$scratch/requirements.txt" "moderngl>=5.12,<6"
cp -R assets editor main.py "$root/"
fonts="$root/assets/fonts"
mkdir -p "$fonts"
cp /usr/share/fonts/truetype/dejavu/DejaVu{Sans,SansMono,Serif}{,-Bold}.ttf "$fonts/"
cp /usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc "$fonts/"
for pkg in fonts-dejavu-core fonts-dejavu-mono fonts-noto-cjk; do
    cp "/usr/share/doc/$pkg/copyright" "$fonts/$pkg-LICENSE.txt"
done
find "$root/editor" -type f \( -iname '*.dll' -o -name '*.pyc' \) -delete
install -m 755 scripts/astrocut-linux.sh "$root/AstroCut"
cp docs/linux.md "$root/README.md"
"$py" -E -s -B -c 'from importlib.metadata import distributions; print("\n".join(sorted(f"{d.name}=={d.version}" for d in distributions())))' > "$root/packages.txt"
tar -C "$scratch" -cf - "$name" | gzip -1 > "dist/$name.tar.gz"
(cd dist && sha256sum "$name.tar.gz" > "$name.tar.gz.sha256")
testdir="$scratch/Linux smoke"
mkdir -p "$testdir/out"
tar -xzf "dist/$name.tar.gz" -C "$testdir"
app="$testdir/$name"
du -sh "$app" dist/*.tar.gz
python3 - "$app" <<'PY'
import sys
from pathlib import Path
root = Path(sys.argv[1]).resolve()
for path in root.rglob("*"):
    if path.is_symlink() and (path.readlink().is_absolute() or not path.resolve().is_relative_to(root)):
        raise RuntimeError(f"External link in archive: {path} -> {path.readlink()}")
PY
py="$app/python/bin/python3.12"
export ASTROCUT_SETTINGS="$testdir/out/test.ini" ASTROCUT_HW_DECODE=0 ASTROCUT_SEEK_PROXY=0
export QT_QPA_PLATFORM=offscreen QT_QPA_FONTDIR=/usr/share/fonts
export XDG_CACHE_HOME="$testdir/cache" XDG_DATA_HOME="$testdir/data"
export TMPDIR="$testdir/temp" LOCALAPPDATA="$XDG_DATA_HOME"
mkdir -p "$TMPDIR"
"$py" -E -s -B tests/linux_fonts.py "$app"
TMPDIR="$scratch" QT_QPA_PLATFORM=xcb xvfb-run -a "$py" -E -s -B tests/linux_fonts.py "$app"
"$py" -E -s -B tests/cpu_runner.py tests/manual/vo_cleanup_test.py "$app" "$testdir"
"$py" -E -s -B tests/cpu_runner.py tests/manual/e2e.py "$app" "$testdir"
video="$testdir/Thư mục thử tiếng Việt/xuất thử.mp4"
ffmpeg -v error -xerror -i "$video" -f null -
test "$(ffprobe -v error -select_streams v:0 -count_frames -show_entries stream=nb_read_frames -of csv=p=0 "$video")" = 90
test "$(ffprobe -v error -select_streams a:0 -show_entries stream=codec_name -of csv=p=0 "$video")" = aac
"$py" -E -s -B tests/linux_gpu.py "$app" "$testdir"
MESA_DEBUG=1 LIBGL_ALWAYS_SOFTWARE=1 ASTROCUT_TEST_SOFTWARE_GL=1 "$py" -E -s -B tests/linux_composite.py "$app" "$testdir"
espeak-ng -v vi -w "$testdir/voice.wav" "Hôm nay chúng ta cùng đi khám phá một hòn đảo."
"$py" -E -s -B tests/linux_desktop.py "$app" "$testdir"
TMPDIR="$scratch" QT_QPA_PLATFORM=xcb xvfb-run -a -e /dev/stderr "$py" -E -s -B tests/linux_desktop.py "$app" "$testdir"
timeout 12s "$app/AstroCut" "$testdir/out/VO.hcproj" || test "$?" = 124
echo 'Linux archive verified'
