"""P-79 behavior checks. Synthetic projects, isolated settings, offscreen widgets."""
import os
import sys
from pathlib import Path

sys.path.insert(0, sys.argv[1])
root = Path(sys.argv[2]) / "out" / "p79"
root.mkdir(exist_ok=True)
os.environ.update(ASTROCUT_SETTINGS=str(root / "test.ini"), QT_QPA_PLATFORM="offscreen",
                  QT_QPA_FONTDIR=r"C:\Windows\Fonts")
import numpy as np
from PyQt6.QtWidgets import QApplication
from editor.model import Clip, Project, Track

app = QApplication.instance() or QApplication([])
from editor.theme import apply_theme
apply_theme(app)


def capture(widget):
    widget.show()
    for width, height in ((1366, 768), (1920, 1080)):
        widget.resize(width, height)
        app.processEvents()
        image = widget.grab()
        assert image.width() == width and image.height() == height, image.size()
        assert image.save(str(root / f"ui-{width}.png"))
        print("UI", width, height, widget.logicalDpiX(), widget.devicePixelRatioF())


from unittest.mock import patch
from PyQt6.QtWidgets import QMessageBox
from editor import transcript
from editor.session import Session
from editor.panels.caption_check import CaptionCheck, inspect, clusters

p = Project()
vi, en = Track("caption", "VI"), Track("caption", "EN")
p.tracks[:0] = [vi, en]
assert [clusters(x) for x in ("ấ", "ấ", "日", "👩‍💻", "🇻🇳")] == [1]*5
expected = {}
for tr in (vi, en):
    for i in range(30):
        body = ("Việt" if tr is vi else "Hello") + " 日本 👩‍💻"
        start, dur = i*10., 2.
        flags = []
        if i == 1:
            body, flags = "   ", ["Empty"]
        if i == 2:
            body, flags = "一\r\n二\n三", ["Too many lines"]
        if i == 3:
            body, flags = "ấ"*43, ["Long line", "Reading speed"]
        if i == 4:
            body, dur, flags = "👩‍💻", .1, ["Too short"]
        if i == 5:
            dur, flags = 8, ["Too long"]
        if i == 7:
            start, flags = 61.8, ["Overlap"]
        if i == 9:
            start, flags = 82.05, ["Short gap"]
        if i == 10:
            body = "  Hello \r\n World  "
        if i in (0, 29):
            body, flags = "日", ["Too short"]
        c = Clip("text", tr.id, start, dur, text=body, font_size=63, caption_overrides=["font_size"])
        p.clips.append(c)
        if flags:
            expected[c.id] = flags
p.in_point, p.out_point = 1.5, 290.5
p.transcript = transcript.from_captions(p.clips)
p.mark_transcribed(True)
p.transcript[0]["words"][0][2] = "Manual"
s = Session()
s.reset(p, None)
original = p.to_dict()
ids = [vi.id, en.id]
span = (p.in_point, p.out_point)
issues, changes = inspect(p, ids, span)
actual = {}
for key, t, label, detail in issues:
    actual.setdefault(key, []).append(label)
assert actual == expected, (actual, expected)
assert all(p.clip(key).track_id == vi.id for key, *_ in inspect(p, [vi.id], span)[0])
print("PASS 60 cues", len(issues), "issues with independent expected labels, clipped edges")
d = CaptionCheck(s, selection=ids, span=span)
capture(d)
d.goto(d.list.topLevelItem(0), 0)
assert s.playhead == 1.5 and not s.dirty and original == p.to_dict()
with patch.object(QMessageBox, "exec", return_value=QMessageBox.StandardButton.Cancel):
    d.review()
assert not s.dirty and original == p.to_dict()
with patch.object(QMessageBox, "exec", return_value=QMessageBox.StandardButton.Apply):
    d.review()
assert p.clips[10].text == "Hello\nWorld" and abs(p.clips[6].end-61.72) < 1e-6
assert p.transcript[0]["words"][0][2] == "Manual" and p.clips[10].font_size == 63
s.undo()
assert original == s.project.to_dict()
s.redo()
assert s.project.clips[10].text == "Hello\nWorld"
d.close()
d = CaptionCheck(s)
d.fields["Characters / s"].setValue(18)
d.save()
path = str(root/"limits.hcproj")
s.project.save(path)
loaded = Project.load(path)
assert loaded.caption_limits["Characters / s"] == 18
assert not Project.from_dict(original).caption_limits
loaded.track(vi.id).locked = True
assert not inspect(loaded, [vi.id], span)[1]
print("PASS jump, clean scan, reviewed fixes, transcript, undo/redo, project limits and locks")
print("FAILS: 0")
