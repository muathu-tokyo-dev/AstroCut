"""Timeline "Mix" row (the sequence's master volume, like Premiere) and the audio meter's S buttons.
Mix: stored per sequence (saved, undo), heard live and in the export / preview mix, not baked into live-mix
stems; the row's value drags / types / Alt+click resets / wheel / right-click menu; the Audio Track Mixer's
Master fader shows the same value. S: solo the left or right channel (monitoring only). Also the Project
panel's single folder button (click = Import, right-click = menu).
argv: app_dir scratch_dir"""
import os, sys, wave
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = r"C:\Windows\Fonts"
app_dir, scratch = sys.argv[1], sys.argv[2]
out = os.path.join(scratch, "out")
os.makedirs(out, exist_ok=True)
os.environ["ASTROCUT_SETTINGS"] = os.path.join(out, "o4_settings.ini")
sys.path.insert(0, app_dir)
sys.stdout.reconfigure(encoding="utf-8")
import numpy as np
from PyQt6.QtCore import QPoint, QPointF, Qt
from PyQt6.QtGui import QWheelEvent
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QMenu, QToolButton
app = QApplication(sys.argv)
from editor.theme import apply_theme
apply_theme(app)
from editor import ffmpeg_utils as fu, livemix
from editor.mainwindow import MainWindow
from editor.model import Project, db_gain, fmt_db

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

check(db_gain(0) == 1.0 and abs(db_gain(-6) - 0.501) < 1e-3 and db_gain(-60) == 0.0, "dB -> gain, -60 = silent")
check(fmt_db(0) == "0.0" and fmt_db(-6) == "-6.0" and fmt_db(3.5) == "+3.5" and fmt_db(-60) == "-\u221e", "dB text")
check(fu.monitor_gains((False, False)) == (1, 1) and fu.monitor_gains((True, True)) == (1, 1)
      and fu.monitor_gains((True, False)) == (1, 0) and fu.monitor_gains((False, True)) == (0, 1), "S gains")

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

# ---------------------------------------------------------------- the row
last = list(cv.rows())[-1]
check(abs(cv.mix_y() - (last[1] + last[2])) < 1e-6, "Mix row right under the last track")
check(cv.height() >= cv.mix_y() + 30, "the canvas makes room for it")
check(cv.track_at(cv.mix_y() + 10)[0] is None, "it is not a track (no clips go there)")
r = cv.mix_value_rect()
p0 = r.center().toPoint()
QTest.mousePress(cv, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, p0)
for k in range(1, 6):
    QTest.mouseMove(cv, p0 + QPoint(-6 * k, 0))
check(abs(pr().master_volume - (-3.0)) < 0.051, f"drag left = quieter, live ({pr().master_volume})")
QTest.mouseRelease(cv, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, p0 + QPoint(-30, 0))
v = pr().master_volume
s.undo()
check(pr().master_volume == 0.0, "one undo step for the drag")
s.redo()
check(pr().master_volume == v, "redo")
QTest.mouseClick(cv, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.AltModifier, p0)
check(pr().master_volume == 0.0, "Alt+click resets to 0 dB")
QTest.mouseClick(cv, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, p0)
pump()
ed = cv._mix_edit
check(ed is not None and ed.isVisible() and ed.text() == "0.0", "a click types the value")
ed.setText("-7.5")
QTest.keyClick(ed, Qt.Key.Key_Return)
pump()
check(pr().master_volume == -7.5 and cv._mix_edit is None, "Enter applies")
QTest.mouseClick(cv, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, p0)
pump()
cv._mix_edit.setText("99")
QTest.keyClick(cv._mix_edit, Qt.Key.Key_Escape)
pump()
check(pr().master_volume == -7.5 and cv._mix_edit is None, "Esc cancels")
QTest.mouseClick(cv, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, p0)
pump()
cv._mix_edit.setText("40")
QTest.keyClick(cv._mix_edit, Qt.Key.Key_Return)
check(pr().master_volume == 15.0, "kept within -inf … +15 dB")
s.set_master_volume(0.0)
ev = QWheelEvent(QPointF(p0), QPointF(cv.mapToGlobal(p0)), QPoint(0, 0), QPoint(0, 120), Qt.MouseButton.NoButton,
                 Qt.KeyboardModifier.NoModifier, Qt.ScrollPhase.NoScrollPhase, False)
off = cv.offset
app.sendEvent(cv, ev)
check(pr().master_volume == 0.5 and cv.offset == off, "wheel over it: +0.5 dB (the timeline does not scroll)")
cv.contextMenuEvent(type("E", (), {"pos": lambda self: QPoint(60, int(cv.mix_y() + 10)),
                                  "globalPos": lambda self: QPoint(0, 0)})())
names = [a.text() for a in cv._last_menu.actions() if a.text()]
check(names[:2] == ["Set Mix Volume…", "Reset Mix Volume (0.0 dB)"], f"right-click menu ({names})")
next(a for a in cv._last_menu.actions() if a.text().startswith("Reset")).trigger()
check(pr().master_volume == 0.0, "Reset")
# the last track can still be resized from its bottom border
y_edge = int(cv.mix_y())
check(cv._track_edge(QPointF(60, y_edge + 1)) is not None, "the last track's border still resizes it")

# ---------------------------------------------------------------- mixer Master fader
mx = w.mixer
s.set_master_volume(-4.0)
pump()
check(mx.master_fader.value() == -40 and mx.master_db.text() == "-4.0 dB", "Mixer Master shows the Mix value")
mx.master_fader.setValue(-120)
check(pr().master_volume == -12.0, "Mixer Master fader sets it")
s.undo()
check(pr().master_volume == -4.0 and mx.master_fader.value() == -40, "undo follows in the mixer")

# ---------------------------------------------------------------- per sequence, saved
A = pr().seq_id
B = s.new_sequence("Second") if hasattr(s, "new_sequence") else None
pump()
check(pr().master_volume == 0.0, "a new sequence starts at 0 dB")
s.switch_sequence(A)
pump()
check(pr().master_volume == -4.0, "each sequence keeps its own Mix")
path = os.path.join(out, "o4.hcproj")
pr().save(path)
check(Project.load(path).master_volume == -4.0, "saved / opened")

# ---------------------------------------------------------------- the sound
sp = livemix.stem_project(pr(), pr().tracks_of("audio")[0].id)
check(sp.master_volume == 0.0, "live-mix stems are rendered without it (applied live)")
k1 = livemix.keys(pr())
s.set_master_volume(-10.0)
check(livemix.keys(pr()) == k1, "changing it does not rebuild stems (no stop while playing)")
lm = livemix.LiveMix(out)
tid = pr().tracks_of("audio")[0].id
lm.stems = {tid: np.full((4800, 2), 0.5, np.float32)}
for db_ in (0.0, -6.0, -60.0):
    s.set_master_volume(db_)
    blk = lm.mix(pr(), 0, 100)
    check(abs(float(blk[0, 0]) - 0.5 * db_gain(db_)) < 1e-4, f"live mix at {db_} dB ({blk[0, 0]:.4f})")
lm.channel_solo = (True, False)
s.set_master_volume(0.0)
check(float(lm.mix(pr(), 0, 10)[0, 1]) == 0.5, "the meters still see both channels")

def mix_rms(**kw):
    f = os.path.join(out, "o4_mix.wav")
    args = fu.build_audio_mix_command(pr(), f, out, **kw)
    rc = fu.run(args).returncode
    with wave.open(f, "rb") as wv:
        d = np.frombuffer(wv.readframes(wv.getnframes()), np.int16).reshape(-1, 2).astype(np.float64)
    return rc, np.sqrt((d ** 2).mean(axis=0))
s.set_master_volume(0.0)
rc0, r0 = mix_rms()
s.set_master_volume(-6.0)
rc1, r1 = mix_rms()
check(rc0 == 0 and rc1 == 0 and abs(r1[0] / r0[0] - 0.501) < 0.01, f"export mix follows it ({r1[0] / r0[0]:.3f})")
rc2, r2 = mix_rms(monitor_solo=(True, False))
check(rc2 == 0 and r2[1] < 1 and abs(r2[0] - r1[0]) < 1, f"preview mix with S Left: right silent ({r2})")
s.set_master_volume(0.0)

# ---------------------------------------------------------------- S buttons
m = w.meter
check(m.solo_buttons and not mx.master.solo_buttons, "S buttons on the Timeline's meter")
got = []
m.soloChanged.connect(lambda l, r_: got.append((l, r_)))
w.mixed_version = 123
QTest.mouseClick(m, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, m.solo_rect(0).center().toPoint())
check(m.solo == [True, False] and got[-1] == (True, False), "S under the left channel solos it")
check(w.live.channel_solo == (True, False) and w.mixed_version == -1, "playback hears only it (pre-mix redone)")
check(m.heard(0) and not m.heard(1), "the other channel is dimmed")
QTest.mouseClick(m, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, m.solo_rect(1).center().toPoint())
check(m.solo == [True, True] and fu.monitor_gains(w.live.channel_solo) == (1, 1), "both soloed = both heard")
m.set_solo(False, False)
check(w.live.channel_solo == (False, False), "off again")

# ---------------------------------------------------------------- one folder button
pp = w.project_panel
b = pp.browse
check(isinstance(b, QToolButton) and b.menu() is None and b.popupMode() != QToolButton.ToolButtonPopupMode.MenuButtonPopup,
      "folder button: one button, no arrow next to it")
asked = []
pp.importRequested.disconnect()        # not the real file dialog
pp.importRequested.connect(lambda: asked.append(1))
b.click()
check(asked == [1], "click = Import at the last folder")
names = [a.text() for a in pp.browse_menu().actions()]
check(names == ["Import Media… (Ctrl+I)", "Open Last Folder in File Explorer"], f"right-click menu ({names})")
w.grab().save(os.path.join(out, "o4_window.png"))

s.dirty = False
w.close()
pump()
print("FAILS:", len(fails))
for f in fails:
    print("  -", f)
sys.exit(1 if fails else 0)
