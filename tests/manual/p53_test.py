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



import copy
import numpy as np
from editor.effects import new_effect
from editor.panels.delivery import preflight
from editor.preview import PreviewJob, size, clip_key
from editor.render import Renderer
from editor.packaging import sources, remap
from editor.lut_refs import references

cache = w.previews
p.width, p.height = 160, 90
def cube(file, value):
    file.parent.mkdir(exist_ok=True)
    file.write_text("LUT_3D_SIZE 2\n"+(f"{value} {value} {value}\n"*8), encoding="ascii")
one, two = out/"one"/"test.cube", out/"two"/"test.cube"
cube(one, "0.2")
cube(two, "0.7")
fx = new_effect("curve_lut","lookup")
fx["params"]["lut"] = str(one)
track = p.tracks_of("video")[0].id
a = Clip("color", track, 0., .2, effects=[fx])
b = Clip("color", track, .2, .2, lumetri={"lut":str(two)})
p.clips.extend([a,b])
s.commit()
def build():
    runs, _, _ = cache.plan()
    task = PreviewJob(p, cache.location(), runs)
    task.run()
    assert not task.error, task.error
    cache.refresh(True)
    assert 0 in cache.valid and 7 in cache.valid, cache.bars
    im, px = cache.read(0, *size(p))
    r = Renderer()
    frame, live = r.render(p,0,*size(p))
    np.testing.assert_array_equal(px, live)
    r.clear()
    return px.copy()

def cycle():
    original = build()
    before = one.stat()
    cube(one,"0.8")
    os.utime(one,ns=(before.st_atime_ns,before.st_mtime_ns))
    w.refresh_media()
    assert 0 not in cache.valid and 7 in cache.valid
    assert not np.array_equal(original,build())
    one.unlink()
    w.poll_offline()
    cache.refresh()
    assert 0 not in cache.valid and 7 in cache.valid
    assert any("Missing LUT" in x and "Effect 1" in x and str(one) in x for x in preflight(p)), preflight(p)
    one.write_text("invalid",encoding="ascii")
    assert any("Invalid LUT" in x for x in preflight(p))
    cube(one,"0.2")
    w.refresh_media()
    np.testing.assert_array_equal(original, build())

cycle()
fx["on"] = False
s.commit()
key = clip_key(p,a,{},set())
one.unlink()
assert key == clip_key(p,a,{},set()) and not any("LUT" in x for x in preflight(p))
data = copy.deepcopy(p.to_dict())
assert {str(one),str(two)} <= set(sources(data))
remap(data,{str(one):"other.cube"})
assert "other.cube" in set(sources(data)) and str(two) in set(sources(data))
s.undo()
assert any("Missing LUT" in x for x in preflight(s.project))
s.redo()
assert not any("LUT" in x for x in preflight(s.project))
s.undo()
p = s.project
cube(one,"0.2")
s.select([a.id])
child = s.nest_selected("Inner")
s.select([child.id])
assert s.nest_selected("Outer")
cycle()

s.dirty=False
w.close()
print("FAILS: 0")
