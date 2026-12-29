#!/usr/bin/env bash
# Run every manual test script and check the real registry is untouched.
# Git Bash, from the repo root:  bash tests/manual/run_all.sh <scratch dir> [script names...]
set -u
SCR="$1"; shift
mkdir -p "$SCR/out"
SCRW=$(cd "$SCR" && pwd -W)
export QT_QPA_PLATFORM=offscreen ASTROCUT_HW_DECODE=0 OPENCV_OPENCL_RUNTIME=disabled
export PYTHONIOENCODING=utf-8 QT_QPA_FONTDIR='C:\Windows\Fonts' ASTROCUT_SETTINGS="$SCRW/out/t.ini"
export ASTROCUT_SEEK_PROXY=0     # no background proxy jobs in the other tests (t7_test switches them on)
PY=.venv/Scripts/python.exe
if [ ! -f "$SCR/sample.mp4" ]; then
  # ffmpeg may not be on Git Bash's PATH: ffmpeg_utils finds it
  $PY -c "import sys; sys.path.insert(0, '.'); from editor import ffmpeg_utils as fu; fu.run([fu.FFMPEG, '-y', '-v', 'error',
'-f', 'lavfi', '-i', 'testsrc2=size=1280x720:rate=30:duration=8', '-f', 'lavfi', '-i', 'sine=frequency=330:duration=8',
'-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-shortest', sys.argv[1]], check=True)" "$SCRW/sample.mp4" \
    || { echo "cannot make sample.mp4"; exit 2; }
fi
ALL="e2e interact home_test h1_test h2_test h3_test h4_test m1_test m2_test m3_test m4_test m5_test m6_test
     l1_test l2_test l3_test l4_test l5_test p2_test p3_test p4_test ui2_test ui3_test ui4_test ui5_test s1_test s2_test k1_test k2_test k3_test k4_test k5_test k6_test k7_test k8_test u1_test k9_test k10_test k11_test k12_test k13_test k14_test k15_test o1_test o2_test o3_test o4_test o5_test q1_test q2_test q3_test q4_test r1_test r2_test r3_test r4_test r5_test n1_test n2_test n3_test n4_test n5_test n6_test n7_test t1_test t2_test t3_test t4_test t5_test t6_test t7_test c1_test d1_test d2_test e1_test f1_test g1_test g2_test p04_test p16_test p17_test p19_test p20_test keynav_test graph_test p23a_test p23b_test p24_test p25_test p26_test p27_test p28_test p29_test p30_test p31_test p32_test p33_test p34_test p35_test p36_test p37_test p38_test p39_test p40_test p41_test p42_test p43_test p44_test p45_test p46_test p47_test p48_test p50_test p49_test p51_test p52_test p53_test p54_test p55_test p56_test p57_test p58_test p59_test p60_test p61_test p62_test p63_test p64_test p65_test p66_test p67_test p68_test p69_test p70_test p71_test p72_test p73_test p74_test p75_test p76_test p77_test p78_test p79_test p80_test p81_test p82_test p83_test p84_test p85_test p86_test p87_test p88_test p89_test p90_test p91_test p92_test p93_test p94_test p95_test p96_test p97_test p98_test p99_test p100_test p101_test p106_test p110_test p117_test p123_test p126_test p130_test p133_test p141_test p142_test p143_test p150_test p151_test p154_test p161_test p162_test p176_test tone_stack_test gpu_preview_test frame_seek_test vo_cleanup_test"
LIST="${*:-$ALL}"
# Git Bash otherwise converts /s to a Windows path. Never compare two errors.
registry_snapshot() {
  MSYS2_ARG_CONV_EXCL=/s reg.exe query 'HKCU\Software\AstroCut' /s > "$1" 2>&1 &&
    grep -q '^HKEY_CURRENT_USER' "$1" || { echo REG_QUERY_FAILED; exit 2; }
}
registry_snapshot "$SCR/reg_before.txt"
bad=0
for f in $LIST; do
  arg2="$SCRW"
  [ "$f" = home_test ] && arg2="$SCRW/out"
  $PY -u tests/cpu_runner.py "tests/manual/$f.py" "$(pwd -W)" "$arg2" > "$SCR/out/run_$f.log" 2>&1
  rc=$?
  last=$(grep -E 'FAILS|^OK' "$SCR/out/run_$f.log" | tail -1)
  echo "$f rc=$rc $last"
  if [ "$f" != e2e ] && [ "$last" != "FAILS: 0" ] && [ "$last" != "OK" ]; then
    bad=$((bad + 1))
  elif [ $rc -ne 0 ] || ! grep -q '^CPU_RUNNER ' "$SCR/out/run_$f.log" || grep -q '^DEVICE_BLOCKED' "$SCR/out/run_$f.log"; then
    bad=$((bad + 1))
  fi
done
registry_snapshot "$SCR/reg_after.txt"
if diff -q "$SCR/reg_before.txt" "$SCR/reg_after.txt" > /dev/null; then echo REG_SAME; else echo REG_CHANGED; bad=$((bad + 1)); fi
echo "FAILED SCRIPTS: $bad"
exit $bad
