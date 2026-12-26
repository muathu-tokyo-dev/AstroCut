#!/usr/bin/env bash
# MSYS2 UCRT64 x64. Run from the repository root.
set -euo pipefail
g++ -std=c++20 -O3 -ffp-contract=off -fno-math-errno -Wall -Wextra -Werror -shared -static -s \
    -Wl,--no-insert-timestamp native/core/core.cpp -o editor/astro_core.dll
g++ -std=c++20 -O3 -ffp-contract=off -Wall -Wextra -Werror -shared -static -s \
    -Wl,--no-insert-timestamp native/core/color.cpp -o editor/astro_color.dll
py=$(.venv/Scripts/python.exe -I -c 'import sys;print(sys.base_prefix.replace(chr(92),"/"))' | tr -d '\r')
g++ -std=c++20 -O3 -Wall -Wextra -Werror -shared -static -s -Wl,--no-insert-timestamp \
    -isystem "$py/include" native/core/reverse.cpp "$py/libs/python3.lib" -o editor/_ac_reverse.pyd
g++ -std=c++20 -O3 -Wall -Wextra -Werror -shared -static -s -Wl,--no-insert-timestamp \
    native/core/matte_gpu.cpp -ld3d11 -ld3dcompiler_47 -o editor/astro_matte.dll
g++ -std=c++20 -O3 -ffp-contract=off -Wall -Wextra -Werror -shared -static -s -Wl,--no-insert-timestamp \
    -isystem "$py/include" native/core/play.cpp "$py/libs/python3.lib" -o editor/_ac_play.pyd
