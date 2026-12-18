"""AstroCut offscreen workflow. argv: app_dir scratch_dir."""
import os
import sys
from pathlib import Path

out = Path(sys.argv[2]) / "out"
out.mkdir(parents=True, exist_ok=True)
os.environ.update(QT_QPA_PLATFORM="offscreen", QT_QPA_FONTDIR=r"C:\Windows\Fonts",
                  ASTROCUT_SETTINGS=str(out / f"test-{os.getpid()}.ini"))
sys.path.insert(0, sys.argv[1])
from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import QApplication
from PyQt6.QtTest import QTest
from editor.mainwindow import MainWindow
from editor.theme import apply_theme
from editor.model import Project, Clip

app = QApplication(sys.argv)
apply_theme(app)
w = MainWindow()
w.resize(1560, 920)
w.show()
def pump():
    for _ in range(10):
        app.processEvents()
pump()
s = w.s
p = s.project
src = str(Path(sys.argv[2]) / "sample.mp4")
import numpy as np
from editor import clip_tools as ct, multicam as mc, livemix, ffmpeg_utils as fu
from editor.render import Renderer

from dataclasses import asdict
from editor.model import Track

import shutil
offline = str(out / "offline40.mp4")
shutil.copyfile(src, offline)
s.ensure_media(offline)
s.ensure_media(src)
grid = w.program.cameras
for n in (2, 4, 9):
    p.clips.clear()
    tracks = [Track("video", f"V{i+1}") for i in range(n)]
    audio = Track("audio", "A1")
    items = [Clip("color", tr.id, 0., 4., fill=f"#{(i + 1)*21:02x}3080")
             for i, tr in enumerate(tracks)]
    items[-1] = Clip("video", tracks[-1].id, 0., 4., path=offline)
    items.append(Clip("audio", audio.id, 0., 4., path=src))
    sid = p.add_sequence(f"Camera {n}", dict(width=320, height=180, fps=30.,
                         tracks=list(map(asdict, tracks[::-1]+[audio])), clips=list(map(asdict, items))))
    p.seq_meta(sid)["multicam"] = True
    c = s.place_sequence(sid, 0.)
    s.structure()
    s.set_playhead(.5)
    grid.resize(320, 540)
    tiles = grid.tiles(n)
    if n == 2:
        assert tiles[0].width() == 320, "two horizontal thumbnails should stack in a tall monitor"
    assert len(tiles) == n
    assert all(not a.intersects(b) for i, a in enumerate(tiles) for b in tiles[:i])
    print("PASS", n, "angles")
p.media[offline].offline = True
s.structure()
w.activateWindow()
w.show_panel("program")
w.program.mc.click()
for _ in range(150):
    QTest.qWait(30)
    if len(grid.frames) == 9:
        break
assert mc.current(s) is c
assert len(grid.frames) == 9
grid.grab().save(str(out / "grid40_before.png"))
r = Renderer()
def frame(renderer, project, t):
    image, pixels = renderer.render(project, t, 320, 180)
    return pixels.copy()

original = frame(r, p, .5)
legacy = p.to_dict()
for seq in legacy["sequences"]:
    for item in seq["clips"]:
        item.pop("camera_id", None)
assert np.array_equal(original, frame(Renderer(), Project.from_dict(legacy), .5))
first = c.camera_id
ids = mc.cameras(p, c)
assert ids[0] == first
h = s.history.index
dialog = mc.EditCameras(grid, s, c)
dialog.move_row(1)
dialog.listing.item(0).setText("Wide")
dialog.accept()
assert s.history.index == h + 1
assert mc.display_order(p, c)[:2] == ids[1::-1]
assert np.array_equal(original, frame(r, p, .5))
assert mc.camera_name(p, c, ids[1], 2) == "Wide"
grid.refresh()
QTest.qWait(500)
grid.grab().save(str(out / "grid40_after.png"))
grid.setFocus()
QTest.keyClick(grid, Qt.Key.Key_1)
assert c.camera_id == ids[1] and not np.array_equal(original, frame(r, p, .5))
assert len([v for v in p.clips if v.camera]) == 1
print("PASS custom order, name, offline angle and switch when paused")
version = s.audio_version
for i in range(1, 4):
    s.set_playhead(float(i))
    assert mc.switch(s, mc.current(s), i+2, cut=True)
assert version == s.audio_version and len(fu.audible_clips(p)) == 1
assert len([v for v in p.clips if v.camera]) == 4
s.undo()
assert len([v for v in s.project.clips if v.camera]) == 3
s.redo()
p = s.project
c = p.clip(c.id)
assert len([v for v in p.clips if v.camera]) == 4
save = str(out / "angles.hcproj")
p.save(save)
loaded = Project.load(save)
assert mc.display_order(loaded, loaded.clip(c.id))[:2] == ids[1::-1]
loaded.packed[sid]["tracks"].reverse()
export = Renderer(export=True)
for i in range(120):
    assert np.array_equal(frame(r, p, i/30), frame(export, loaded, i/30)), i
print("PASS cuts, audio master, undo/redo, save/load and source track reorder")
s.set_playhead(.5)
grid.timer.stop()
if grid.pending:
    grid.pending.result(timeout=10)
grid.pending = None
grid.invalidate()
grid.refresh()
grid.pending.result(timeout=10)
s.set_playhead(.8)
grid.refresh()
assert not grid.frames
grid.pending.result(timeout=10)
grid.refresh()
assert len(grid.frames) == 9
print("PASS stale frame discarded")
w.program.mc.click()
s.dirty = False
w.close()
print("FAILS: 0")
