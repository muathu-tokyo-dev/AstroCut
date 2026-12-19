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

w.set_workspace("Captions")
cp = w.captions
srt = out / "Tiếng Việt.srt"
srt.write_text("1\n00:00:01,000 --> 00:00:03,000\nXin chào\nthế giới\n\n"
               "2\n00:00:04,000 --> 00:00:06,000\nHẹn gặp lại\n", encoding="utf8")
w.import_srt(str(srt))
a,b = cp.captions()
w._add_captions([(7.,9.,"Other track")])
other = cp.captions()[-1]
s.select([a.id])
s.set_playhead(2.)
pump()
w.grab().save(str(out / "captions44.png"))
old = other.font_size
cp.size.setValue(66)
cp.apply_style()
assert other.font_size == old and a.font_size == b.font_size == 66
cp.scope.setCurrentIndex(1)
cp.size.setValue(44)
cp.apply_style()
assert a.caption_overrides == ["font_size"]
cp.scope.setCurrentIndex(0)
cp._color = "#ffcc00"
cp.size.setValue(70)
cp.apply_style()
assert a.font_size == 44 and b.font_size == 70 and a.color == b.color == "#ffcc00"
assert other.color == "#ffffff"
print("PASS per-track inheritance and per-field override")
h = s.history.index
cp.split()
pump()
left, right = cp.captions()[:2]
assert left.text == "Xin chào" and right.text == "thế giới"
assert left.end == right.start == 2. and right.caption_overrides == ["font_size"]
assert s.history.index == h+1 and s.primary() is right and cp.current() is right
s.select([left.id])
cp.merge()
pump()
assert a.text == "Xin chào\nthế giới" and a.end == 3. and s.history.index == h+2
s.undo()
pump()
assert len(cp.captions()) == 4
s.redo()
pump()
p = s.project
a, b, other = cp.captions()
s.set_playhead(4.5)
assert cp.current() is b
cp.table.setCurrentCell(0,2)
assert s.primary() is a and s.playhead == a.start
print("PASS split, merge, undo/redo and playhead")
w.text_panel.from_captions()
assert not p.transcript_stale()
s.set_playhead(2.)
p.in_point, p.out_point = 1., 3.
assert s.extract()
pump()
assert p.transcript_stale() and not w.text_panel.warning.isHidden()
assert abs(p.clip(b.id).start - 2.) < 1e-6
s.undo()
pump()
p = s.project
assert not p.transcript_stale()
a,b,other=cp.captions()
print("PASS ripple, stale transcript and undo")
from editor.export_settings import caption_cues
b.enabled = False
p.track(other.track_id).hidden = True
assert caption_cues(p, 0.,10.) == [(1.,3.,a.text)]
side = out / "check44.srt"
w.export_srt(str(side))
assert a.text in side.read_text(encoding="utf8") and b.text not in side.read_text(encoding="utf8")
path = str(out / "caption44.hcproj")
p.save(path)
loaded=Project.load(path)
assert loaded.clip(a.id).caption_overrides == ["font_size"]
assert loaded.track(a.track_id).caption_style["font_size"] == 70
s.select([a.id])
cp.reset_cue()
assert a.font_size == 70 and not a.caption_overrides
print("PASS disabled/hidden, SRT, round trip and reset")
s.dirty = False
w.close()
print("FAILS: 0")
