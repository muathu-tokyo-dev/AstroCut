"""Playback measurements for P-36 (not part of run_all: it plays a minute). argv: app_dir scratch_dir [seconds]
Plays a 1920x1080 30 fps sample with sound in the Program monitor and prints: dropped frames (the indicator's
count), the seek latency (playhead moved, frame rendered) median / p95 over 60 seeks, both paused at Full and at
1/2, and the A/V offset (audio player position vs. the playhead) near the start and the end, when an audio device
plays. Same safeguards as the tests (temp settings, offscreen)."""
import json
import os
import random
import statistics
import sys
import time
from pathlib import Path

out = Path(sys.argv[2]) / "out"
out.mkdir(parents=True, exist_ok=True)
os.environ.update(QT_QPA_PLATFORM="offscreen", QT_QPA_FONTDIR=r"C:\Windows\Fonts",
                  ASTROCUT_SETTINGS=str(out / f"bench-{os.getpid()}.ini"))
sys.path.insert(0, sys.argv[1])
from PyQt6.QtMultimedia import QMediaPlayer
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication
from editor.mainwindow import MainWindow
from editor.model import Clip
from editor.theme import apply_theme
from editor import ffmpeg_utils as fu

secs = float(sys.argv[3]) if len(sys.argv) > 3 else 60.0
app = QApplication(sys.argv)
apply_theme(app)
src = str(Path(sys.argv[2]) / "bench_1080p.mp4")
if not os.path.exists(src):
    fu.run([fu.FFMPEG, "-y", "-v", "error", "-f", "lavfi", "-i", f"testsrc2=size=1920x1080:rate=30:duration={secs + 5}",
            "-f", "lavfi", "-i", f"sine=frequency=440:duration={secs + 5}", "-c:v", "libx264", "-preset", "veryfast",
            "-pix_fmt", "yuv420p", "-c:a", "aac", "-shortest", src], check=True)
w = MainWindow()
w.resize(1600, 940)
w.show()
QTest.qWait(200)
s = w.s
pr = s.project
pr.width, pr.height = 1920, 1080
pr.media[src] = m = fu.probe(src)
v1, a1 = pr.tracks_of("video")[-1], pr.tracks_of("audio")[0]
pr.clips += [Clip("video", v1.id, 0.0, secs + 4, path=src, link_id="L"),
             Clip("audio", a1.id, 0.0, secs + 4, path=src, link_id="L")]
s.commit()
s.structure()
QTest.qWait(500)
res = {"seconds": secs}


def seeks(n=60):
    random.seed(7)
    times = []
    for _ in range(n):
        t = random.uniform(0, secs)
        t0 = time.perf_counter()
        s.set_playhead(t)
        w.render_program()
        times.append((time.perf_counter() - t0) * 1000)
        QTest.qWait(5)
    times.sort()
    return {"median_ms": round(statistics.median(times), 1), "p95_ms": round(times[int(len(times) * 0.95) - 1], 1)}


w.program.paused_quality.setCurrentIndex(0)
res["seek_full"] = seeks()
w.program.paused_quality.setCurrentIndex(1)
res["seek_half"] = seeks()
w.program.paused_quality.setCurrentIndex(0)

s.set_playhead(0.0)
w.program.dropped.set_enabled(True)
w.shuttle = 1.0
w.play()
av = []


def sample():
    if w._use_audio and w.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
        av.append(round((w.player.position() / 1000 - w._now()) * 1000, 1))
    else:
        av.append(None)


t0 = time.perf_counter()
QTest.qWait(3000)
sample()
QTest.qWait(int((secs - 6) * 1000))
sample()
QTest.qWait(3000)
elapsed = time.perf_counter() - t0
played = s.playhead
w.stop()
res["played_s"] = round(played, 2)
res["wall_s"] = round(elapsed, 2)
res["dropped_frames"] = w.program.dropped.count
res["frames"] = int(played * pr.clock.fps)
res["av_offset_ms_start_end"] = av
res["audio_mode"] = "live mix" if w._live_on else ("player" if w._use_audio else "none")
print(json.dumps(res))
s.dirty = False
w.close()
