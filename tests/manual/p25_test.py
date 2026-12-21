"""Video preview cache and Sequence render commands. argv: app_dir scratch_dir"""
import os
import sys
import time
from pathlib import Path
from statistics import median

out = Path(sys.argv[2]) / "out"
out.mkdir(parents=True, exist_ok=True)
os.environ.update(QT_QPA_PLATFORM="offscreen", QT_QPA_FONTDIR=r"C:\Windows\Fonts",
                  ASTROCUT_SETTINGS=str(out / f"previews-{os.getpid()}.ini"))
sys.path.insert(0, sys.argv[1])
import numpy as np
from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import QApplication, QMessageBox
from PyQt6.QtTest import QTest
from editor.mainwindow import MainWindow
from editor.theme import apply_theme
from editor.model import Clip, Project
from editor.panels.render_preview import render_range, delete_previews, RenderDialog
from editor.preview import PreviewJob, playback_frame
from editor.effects import new_effect
from editor.ffmpeg_utils import probe
from editor.render import Renderer

app = QApplication(sys.argv)
apply_theme(app)
w = MainWindow()
w.resize(1500, 900)
w.show()
app.processEvents()
w.play_after_render.setChecked(False)
s, cache = w.s, w.previews
p = s.project
p.width, p.height = 960, 540
track = p.tracks_of("video")[-1].id
path = str(Path(sys.argv[2]) / "sample.mp4")
p.media[path] = probe(path)
# An export must retire past cuts without closing the visible pair
# of decoders on stacked frames or restarting a continuous layer.
probe_project = Project.from_dict(p.to_dict())
probe_project.clips = [Clip("video", track, float(i), 1., path=path) for i in range(8)]
top = probe_project.tracks_of("video")[0].id
overlay = Clip("video", top, 0., 5., path=path, scale=.31)
probe_project.clips.append(overlay)
rend = Renderer(export=True)
try:
    for i in range(8):
        rend.render(probe_project, float(i), 960, 540)
        active = {probe_project.clips[i].id}
        if i < 5:
            active.add(overlay.id)
            if not i:
                upper = rend.readers[overlay.id]
            assert rend.readers[overlay.id] is upper
        assert set(rend.readers)==active
        if i:
            assert previous.proc is None
        previous = rend.readers[probe_project.clips[i].id]
    rend.render(probe_project, 8.5, 960, 540)
    assert not rend.readers and previous.proc is None
finally:
    rend.clear()
fx = new_effect("radial_blur", "radial")
fx["params"].update(amount=32, quality="high")
a = Clip("video", track, 0., 1., path=path)
b = Clip("video", track, 1., 1., path=path, in_point=1., effects=[fx])
c = Clip("video", track, 2., 1., path=path, in_point=2., effects=[new_effect("horizontal_flip", "flip")])
p.clips.extend([a, b, c])
p.in_point, p.out_point = .5, 1.5
s.commit()
w.timeline.zoom_fit()
app.processEvents()
assert w.timeline.render_bars() == [(0., 1., 1), (1., 3., 2)]
history = s.history.index
def capture():
    dlg = app.activeModalWidget()
    if isinstance(dlg, RenderDialog):
        dlg.expand.click()
        dlg.grab().save(str(out / "render25.png"))
QTimer.singleShot(350, capture)
w.timeline.setFocus()
QTest.keyClick(w.timeline, Qt.Key.Key_Return)
assert set(cache.valid) == set(range(30, 45)), cache.bars
assert cache.plan(effects=True)[0] == []
w.seek(1.2)
app.processEvents()
w.grab().save(str(out / "timeline25.png"))
render_range(w)
assert set(cache.valid) == set(range(15, 45))
assert cache.bars == [(0., .5, 1), (.5, 1.5, 0), (1.5, 3., 2)], cache.bars
assert history == s.history.index
assert cache.read(14.99 / 30, 960, 540) is None
assert cache.read(44.99 / 30, 960, 540) is not None
assert cache.read(45 / 30, 960, 540) is None
print("PASS Enter renders red only, In to Out fills yellow, exact range and no undo entry")

renderer = Renderer()
def live(n):
    img, data = renderer.render(p, n / 30, 960, 540)
    return data.copy()
def cached(n):
    img, data = cache.read(n / 30, 960, 540)
    return data.copy()
assert np.array_equal(live(35), cached(35))
times = {live: [], cached: []}
for i in range(4):
    for fn in ((live, cached) if i % 2 == 0 else (cached, live)):
        start = time.perf_counter()
        for n in range(32, 36):
            fn(n)
        times[fn].append((time.perf_counter() - start) * 250)
print(f"960x540 radial blur median ms/frame: live {median(times[live]):.2f}, cache {median(times[cached]):.2f}")
renderer.clear()
w.play_after_render.setChecked(True)
hits = cache.hits
render_range(w)
assert w.playing and w.preview_end == 1.5
w.render_program()
assert cache.hits > hits
w._now = lambda: 1.55
w._tick()
assert not w.playing and s.playhead == 1.5
w.play_after_render.setChecked(False)
print("PASS lossless pixels, cached playback and Play After Rendering")

b.effects[0]["params"]["amount"] = 10
s.commit()
cache.refresh()
assert set(cache.valid) == set(range(15, 30))
s.undo()
p = s.project
a, b, c = p.clips
cache.refresh()
assert len(cache.valid) == 30
p.track(track).hidden = True
cache.refresh(True)
assert not cache.valid
p.track(track).hidden = False
b.trans_in = {"type": "cross", "dur": .4}
cache.refresh(True)
assert set(cache.valid) == set(range(15, 45)) - set(range(24, 36))
b.trans_in = None
p.settings["start_frame"] = 300
p.markers.append({"t": .8})
cache.refresh(True)
assert len(cache.valid) == 30
lut = out / "preview-test.cube"
lut.write_text("# test")
a.lumetri["lut"] = str(lut)
cache.refresh(True)
assert set(cache.valid) == set(range(30, 45))
lut.write_text("# changed on disk")
assert cache.changed_files()
a.lumetri.clear()
p.settings["rate"] = 29.97
cache.refresh(True)
assert not cache.valid
assert playback_frame(p, 1799.999 / p.clock.fps) == 1799
assert playback_frame(p, 1800 / p.clock.fps) == 1800
p.settings.clear()
cache.refresh(True)
assert len(cache.valid) == 30
print("PASS scoped invalidation, transitions, track visibility, LUT replacement, NTSC, Undo")

target = out / f"preview-{p.seq_id}.hcproj"
p.save(str(target))
cache.saved_as(str(target))
cache.refresh()
assert len(cache.valid) == 30
cache.close()
cache.refresh()
assert len(cache.valid) == 30
p.in_point, p.out_point = .8, 1.2
ask = QMessageBox.question
QMessageBox.question = lambda *args: QMessageBox.StandardButton.Cancel
delete_previews(w, True)
assert len(cache.valid) == 30
QMessageBox.question = lambda *args: QMessageBox.StandardButton.Ok
delete_previews(w, True)
assert set(cache.valid) == set(range(15, 45)) - set(range(24, 36))
delete_previews(w)
assert not cache.valid
QMessageBox.question = ask
print("PASS save, reopen cache, Delete In to Out Render Files, Delete Render Files")

p.in_point, p.out_point = -1., -1.
s.select([a.id, c.id])
assert [(i, j) for i, j, _ in cache.plan(selection=True)[0]] == [(0, 30), (60, 90)]
s.select([b.id])
runs, start, end = cache.plan(selection=True)
assert (start, end) == (30, 60)
job = PreviewJob(p, cache.path, runs)
dialog = RenderDialog(w, job)
job.progress.connect(lambda *_: dialog.reject())
job.start()
dialog.exec()
job.wait()
assert job.cancelled and 0 < job.count < 30
cache.refresh(True)
assert len(cache.valid) == job.count
with cache.db:
    cache.db.execute("UPDATE frames SET image=? WHERE n=30", (b"invalid",))
assert cache.read(1., 960, 540) is None
cache.refresh()
assert 30 not in cache.valid
print("PASS selection, partial cancel and corrupted frame recovery")

sub = Project()
sub.clips.append(Clip("color", sub.tracks_of("video")[-1].id, 0., .2, fill="#251345"))
sid = p.add_sequence("Child", sub._pack_active())
p.clips = [Clip("nest", track, 0., .2, seq_ref=sid)]
s.commit()
render_range(w)
assert len(cache.valid) == 6
p.packed[sid]["clips"][0]["fill"] = "#2776ff"
cache.refresh(True)
assert not cache.valid
cache.delete(False)
broken = cache.path
cache.close()
broken.write_bytes(b"damaged preview database")
cache.refresh(True)
assert not cache.error and not cache.valid and not broken.exists(), cache.error
w.activateWindow()
app.processEvents()
w.program.view.setFocus()
assert app.focusWidget() is w.program.view, app.focusWidget()
QTest.keyClick(w.program.view, Qt.Key.Key_Return)
assert len(cache.valid) == 6, (cache.bars, cache.error, w.statusBar().currentMessage())
parent = p.seq_id
s.switch_sequence(sid)
cache.refresh()
assert not cache.valid and cache.path != broken
s.switch_sequence(parent)
cache.refresh()
assert len(cache.valid) == 6
cache.delete(False)
print("PASS corrupt database, Program Return and sequence isolation")
s.dirty = False
w.close()
print("PASS nested sequence invalidation")
print("FAILS: 0")
