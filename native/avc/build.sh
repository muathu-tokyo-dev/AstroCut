#!/usr/bin/env bash
# UCRT64. Pass the FFmpeg archive and an unused scratch directory.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
src=$(realpath "${1:?pass ffmpeg-8.1.4.tar.xz}")
scratch=${2:?pass a fresh directory}
prefix=$(cd "$(dirname "$(command -v gcc)")/.." && pwd)
printf '%s  %s\n' 8155bdaf6640bfcec206d543a152832d1737a225eb64edf7d9e4f912f0f04bac "$src" | sha256sum -c -
mkdir "$scratch"
cd "$scratch"
tar xf "$src"
(cd ffmpeg-8.1.4 && git apply --unidiff-zero "$here/ffmpeg.patch")
mkdir build
cd build
bash ../ffmpeg-8.1.4/configure --target-os=mingw32 --arch=x86_64 --cc=gcc \
  --disable-pthreads --enable-w32threads --disable-everything --disable-autodetect \
  --disable-doc --disable-programs --disable-avdevice --disable-avfilter --disable-avformat \
  --disable-swscale --disable-swresample --enable-decoder=h264 --disable-debug \
  --disable-network --enable-static \
  --extra-cflags='-march=x86-64-v3 -mtune=tigerlake -O3 -fno-semantic-interposition -fno-math-errno'
make -j6 libavcodec/libavcodec.a libavutil/libavutil.a
# Recompile the hot objects with Clang and link-time optimization.
for obj in h264_slice h264_cabac h264_mb h264_loopfilter h264dec h264_direct h264_picture \
           h264_refs h264_cavlc pthread_frame h264_ps h264_parse h2645_parse h264dsp \
           h264chroma h264pred h264qpel pthread decode packet get_buffer h264idct cabac
do
    touch "../ffmpeg-8.1.4/libavcodec/$obj.c"
done
cp "$here/decoder.profdata" ../profile.profdata
make -j6 AR=llvm-ar CC=clang \
  'CFLAGS=-march=x86-64-v3 -mtune=tigerlake -O3 -fno-math-errno -fno-signed-zeros -std=c17 -U__STRICT_ANSI__ -fomit-frame-pointer -mprefer-vector-width=256 -flto=full -fprofile-use=../profile.profdata' \
  libavcodec/libavcodec.a
clang -flto=full -fuse-ld=lld -I. -I../ffmpeg-8.1.4 -march=x86-64-v3 -O3 \
  -shared -static -s -Wl,--lto-O3 -o ../astro_avc.dll "$here/seek.c" \
  libavcodec/libavcodec.a libavutil/libavutil.a "$prefix/lib/libmimalloc.a" \
  -lpsapi -lbcrypt -lole32 -luuid -luser32 -ladvapi32
sha256sum ../astro_avc.dll
