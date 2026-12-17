"""Volume keyframes on the timeline's Mix row (rubber band, dB): Pen click / Ctrl+click adds a point, drag
moves (one undo step), Ctrl+click toggles selection, Delete / Alt+click removes; per sequence, saved; not in
the live-mix stems; applied in LiveMix.mix and the export / preview mix (measured levels).
argv: app_dir scratch_dir"""
import os, sys, wave
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = r"C:\Windows\Fonts"
app_dir, scratch = sys.argv[1], sys.argv[2]
out = os.path.join(scratch, "out")
os.makedirs(out, exist_ok=True)
os.environ["ASTROCUT_SETTINGS"] = os.path.join(out, "q2_settings.ini")
sys.path.insert(0, app_dir)
sys.stdout.reconfigure(encoding="utf-8")
import numpy as np
from PyQt6.QtCore import QPoint, Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QMenu
app = QApplication(sys.argv)
from editor.theme import apply_theme
apply_theme(app)
from editor import ffmpeg_utils as fu, livemix
from editor.mainwindow import MainWindow
from editor.model import Project, db_gain, mix_curve_gain

fails = []
def check(c, m):
    print(("PASS " if c else "FAIL ") + m, flush=True)
    if not c:
        fails.append(m)
def pump(n=10):
    for _ in range(n):
        app.processEvents()
QMenu.exec = lambda self, *a: None
src = os.path.join(scratch, "sample.mp4")
NO, CTRL, ALT = Qt.KeyboardModifier.NoModifier, Qt.KeyboardModifier.ControlModifier, Qt.KeyboardModifier.AltModifier
L = Qt.MouseButton.LeftButton

g = mix_curve_gain([[1, 0], [2, -20]], np.array([0.0, 1.0, 1.5, 2.0, 5.0]))
check(np.allclose(g, [1, 1, 10 ** (-10 / 20), 0.1, 0.1]), f"curve gain: linear in dB, held at the ends ({g})")
check(mix_curve_gain([[0, -60]], np.array([1.0]))[0] == 0.0, "-60 dB = silent")

w = MainWindow()
w.resize(1600, 900)
w.show()
pump()
s = w.s
pr = lambda: s.project
cv = w.timeline
s.import_files([src])
s.place_media(src, 0.0)
s.structure()
cv.zoom_fit()
pump()
P = lambda t, db: QPoint(int(round(cv.x_of(t))), int(round(cv.mix_band_y(db))))

# ---------------------------------------------------------------- editing
check(pr().mix_keys == [] and cv.mix_hit(P(1, 0)) == -1, "no keys: a flat band at 0 dB")
n = len(s.history.labels)
QTest.mouseClick(cv, L, NO, P(2, 0))
check(pr().mix_keys == [], "a plain click on the band adds nothing")
QTest.mouseClick(cv, L, CTRL, P(2, 0))
check(len(pr().mix_keys) == 1 and abs(pr().mix_keys[0][0] - 2) < 0.05 and pr().mix_keys[0][1] == 0.0,
      f"Ctrl+click adds a point at 0 dB ({pr().mix_keys})")
s.set_tool("pen") if hasattr(s, "set_tool") else setattr(s, "tool", "pen")
QTest.mouseClick(cv, L, NO, P(4, 0))
check(len(pr().mix_keys) == 2, "Pen click adds a point")
s.set_tool("select") if hasattr(s, "set_tool") else setattr(s, "tool", "select")
check(len(s.history.labels) == n + 2, "one undo step per point")
# drag the second point down
k = pr().mix_keys[1]
a, b = P(k[0], 0), P(k[0], -12)
QTest.mousePress(cv, L, NO, a)
for j in range(1, 6):
    QTest.mouseMove(cv, QPoint(a.x(), a.y() + (b.y() - a.y()) * j // 5))
QTest.mouseRelease(cv, L, NO, b)
v = pr().mix_keys[1][1]
check(-16 < v < -8 and abs(pr().mix_keys[1][0] - k[0]) < 1e-6, f"drag moves the point down ({v} dB)")
check(len(s.history.labels) == n + 3, "the drag is one undo step")
s.undo()
check(pr().mix_keys[1][1] == 0.0, "undo the drag")
s.redo()
check(pr().mix_keys[1][1] == v, "redo")
mid = cv.mix_curve_db((pr().mix_keys[0][0] + pr().mix_keys[1][0]) / 2)
check(abs(mid - v / 2) < 0.05, "the band is linear in dB between points")
# Ctrl+click toggles, Delete removes the selection
cv._auto_sel = None
QTest.mouseClick(cv, L, CTRL, P(*pr().mix_keys[0]))
QTest.mouseClick(cv, L, CTRL, P(*pr().mix_keys[1]))
check(cv._auto_sel and cv._auto_sel[1] == {0, 1}, "Ctrl+click selects several points")
nclips = len(pr().clips)
cv.setFocus()
QTest.keyClick(cv, Qt.Key.Key_Delete)
check(pr().mix_keys == [] and len(pr().clips) == nclips, "Delete removes the points, not the clips")
s.undo()
check(len(pr().mix_keys) == 2, "undo the delete")
QTest.mouseClick(cv, L, ALT, P(*pr().mix_keys[0]))
check(len(pr().mix_keys) == 1, "Alt+click deletes a point")
s.undo()
check(len(pr().mix_keys) == 2, "undo")
QTest.mouseClick(cv, L, NO, P(*pr().mix_keys[0]))
cv._drag = None
_tr, _ty, _h = list(cv.rows())[-1]
QTest.mouseClick(cv, L, NO, QPoint(int(cv.x_of(1)), int(_ty + _h // 2)))
check(not cv._auto_sel, "a click elsewhere deselects the Mix points")
w.grab().save(os.path.join(out, "q2_window.png"))
cv.grab().save(os.path.join(out, "q2_timeline.png"))

# ---------------------------------------------------------------- per sequence, saved, not in stems
keys_a = [list(x) for x in pr().mix_keys]
A = pr().seq_id
s.new_sequence("Second")
pump()
check(pr().mix_keys == [], "a new sequence has no Mix keyframes")
s.switch_sequence(A)
pump()
check(pr().mix_keys == keys_a, "each sequence keeps its own")
path = os.path.join(out, "q2.hcproj")
pr().save(path)
check(Project.load(path).mix_keys == keys_a, "saved / opened")
check(livemix.stem_project(pr(), pr().tracks_of("audio")[0].id).mix_keys == [], "stems are rendered without them")
k1 = livemix.keys(pr())
pr().mix_keys = [[2.0, 0.0], [3.0, -12.0]]
check(livemix.keys(pr()) == k1, "changing them does not rebuild stems")

# ---------------------------------------------------------------- the sound
lm = livemix.LiveMix(out)
tid = pr().tracks_of("audio")[0].id
lm.stems = {tid: np.full((48000 * 5, 2), 0.5, np.float32)}
for t, db_ in ((1.0, 0.0), (2.5, -6.0), (4.0, -12.0)):
    blk = lm.mix(pr(), int(t * 48000), 10)
    check(abs(float(blk[0, 0]) - 0.5 * db_gain(db_)) < 1e-3, f"live mix at {t} s = {db_} dB ({blk[0, 0]:.4f})")
s.set_master_volume(-6.0)
blk = lm.mix(pr(), 4 * 48000, 10)
check(abs(float(blk[0, 0]) - 0.5 * db_gain(-18.0)) < 1e-3, "keyframes add to the Mix volume (-6 + -12)")
s.set_master_volume(0.0)

def mix_win(**kw):
    f = os.path.join(out, "q2_mix.wav")
    args = fu.build_audio_mix_command(pr(), f, out, **kw)
    rc = fu.run(args).returncode
    with wave.open(f, "rb") as wv:
        d = np.frombuffer(wv.readframes(wv.getnframes()), np.int16).reshape(-1, 2).astype(np.float64)
    rms = lambda a, b: float(np.sqrt((d[int(a * 48000):int(b * 48000), 0] ** 2).mean()))
    return rc, rms
pr().mix_keys = []
rc0, r0 = mix_win()
pr().mix_keys = [[2.0, 0.0], [3.0, -12.0]]
rc1, r1 = mix_win()
check(rc0 == 0 and rc1 == 0, "mix commands run")
ra = r1(0.5, 1.5) / r0(0.5, 1.5)
rb = r1(4.0, 7.0) / r0(4.0, 7.0)
rm = r1(2.45, 2.55) / r0(2.45, 2.55)
check(abs(ra - 1) < 0.01, f"export before the first key: unchanged ({ra:.3f})")
check(abs(rb - db_gain(-12)) < 0.01, f"export after the last key: -12 dB ({rb:.3f} vs {db_gain(-12):.3f})")
check(abs(rm - db_gain(-6)) < 0.03, f"export between the keys: about -6 dB ({rm:.3f})")
rc2, r2 = mix_win(start=1.0, end=6.0)
check(rc2 == 0 and abs(r2(3.0, 5.0) / r0(4.0, 6.0) - db_gain(-12)) < 0.01, "a range export keeps sequence time")
pr().mix_keys = [[0.0, -60.0]]
rc3, r3 = mix_win()
check(rc3 == 0 and r3(0.5, 7.0) < 1, "-inf key: silent")

s.dirty = False
w.close()
pump()
print("FAILS:", len(fails))
for f in fails:
    print("  -", f)
sys.exit(1 if fails else 0)
