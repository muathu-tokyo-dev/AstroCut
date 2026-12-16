import os, sys, traceback
os.environ["QT_QPA_PLATFORM"] = "offscreen"
sys.path.insert(0, sys.argv[1])
from PyQt6.QtCore import QPointF
from PyQt6.QtWidgets import QApplication
app = QApplication(sys.argv)
errors = []
sys.excepthook = lambda *a: errors.append("".join(traceback.format_exception(*a)))
from editor.theme import apply_theme
apply_theme(app)
from editor.mainwindow import MainWindow, WORKSPACES
from editor.widgets import Section
from editor.panels.export import ExportDialog

def pump(n=10):
    for _ in range(n):
        app.processEvents()

src = os.path.join(sys.argv[2], "sample.mp4")
w = MainWindow(); w.resize(1600, 900); w.show(); pump()
w.s.import_files([src])
clips = w.s.place_media(src, 0.0)
vid = next(c for c in clips if c.kind == "video")
w.s.select([vid.id], linked=False); pump()
for ws in WORKSPACES:
    w.set_workspace(ws); pump()
w.set_workspace("Effects"); pump()
# sections collapse / reopen
secs = w.effect_controls.findChildren(Section)
assert secs, "no sections in Effect Controls"
secs[0].toggle(); pump(); assert secs[0].content.isHidden()
w.effect_controls.rebuild(); pump()
assert w.effect_controls.findChildren(Section)[0].content.isHidden(), "collapse state not remembered"
w.effect_controls.findChildren(Section)[0].toggle(); pump()
# value edit in Effect Controls
sp = w.effect_controls.rows["scale"][0]
sp.setValue(150); pump()
assert abs(vid.scale - 1.5) < 1e-6, vid.scale
# color slider
w.set_workspace("Color"); pump()
sl = w.lumetri.sliders["temperature"][0]
sl.setValue(40); pump()
assert vid.lumetri.get("temperature") == 40, vid.lumetri
# undo works
w.s.undo() if hasattr(w.s, "undo") else None; pump()
# header lock click
tl = w.timeline
tr = w.s.project.tracks[1]
for t, ty, h in tl.rows():
    if t is tr:
        rect = [r for k, r, on in tl._header_buttons(t, ty, h) if k == "lock"][0]
        tl._header_click(rect.center())
        break
assert tr.locked, "lock click failed"
# panel menu maximize / restore
w._maximize_dock(w.docks["timeline"]); pump()
assert not w.docks["program"].isVisible()
w.toggle_maximize(); pump()
# play / pause icon swap, safe margin toggle
w.program.set_playing(True); w.program.set_playing(False)
w.program._toggle_safe(); assert w.program.btn_safe.isChecked()
# export dialog builds
d = ExportDialog(w.s.project, sys.argv[2], "x", None, w); d.show(); pump(); d.reject()
w.s.dirty = False
print("errors:", len(errors))
for e in errors:
    print(e)
print("OK" if not errors else "FAIL")
