"""P-81 behavior checks. Synthetic projects, isolated settings, offscreen widgets."""
import os
import sys
from pathlib import Path

sys.path.insert(0, sys.argv[1])
root = Path(sys.argv[2]) / "out" / "p81"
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


import json
import cv2
from editor.color import apply_lumetri, region_grade, match_curves
from editor.session import Session
from editor.panels.region_match import MatchDialog, FULL
from editor.render import image_view, Renderer
from editor import ffmpeg_utils as fu, export_previews
from editor.panels.export import FramePlan, ExportJob

seed = 8104
rng = np.random.default_rng(seed)
scores = []
# Left 3/4 are calibration patches. Right 1/4 are independent, unseen test colours.
box = (0, .1, .75, .9)
for i in range(12):
    table = rng.integers(32, 216, size=(8, 16, 3))
    table[0, :, :] = np.arange(16)[:, None]*11 + 32
    ref = np.zeros((200, 320, 4), np.uint8)
    ref[:, :, 3] = 255
    ref[20:180, :, :3] = np.repeat(np.repeat(table, 20, axis=0), 20, axis=1)
    gain = .78 + .06*(i%5) + np.array([.03, -.04, .02])*(-1)**i
    offset = np.array([10, -3, 9]) * (-1)**i
    cur = ref.copy()
    cur[20:180, :, :3] = np.clip(np.rint(ref[20:180, :, :3]*gain + offset), 0, 255)
    cur[:10+i%8, :, :3] = 255
    cur[20:40, :20, :] = (235, 90, 25, 0)
    ref[20:40, :20, 3] = 0
    grade = region_grade(cur, ref, box, box, {}, 100)
    legacy = match_curves(cur[:, :, :3], ref[:, :, :3], {})
    regional_legacy = region_grade(cur, ref, box, box, {}, 100, legacy=True)
    fixed = apply_lumetri(cur, grade)
    def error(pic):
        test = np.s_[20:180, 240:, :3]
        return float(np.mean(np.abs(pic[test].astype(float)-ref[test])))
    def clipped(pic):
        rgb = pic[20:180, 240:, :3]
        return int(np.any((rgb == 0) | (rgb == 255), axis=2).sum())
    row = dict(pair=i+1, before=error(cur), after=error(fixed), legacy=error(apply_lumetri(cur, legacy)),
               same_region_legacy=error(apply_lumetri(cur, regional_legacy)),
               clipped_before=clipped(cur), clipped_after=clipped(fixed))
    scores.append(row)
    print(row)
(root/"charts.json").write_text(json.dumps(dict(seed=seed, scores=scores), indent=2))
assert sum(r["after"] <= .8*r["before"] for r in scores) >= 9
for bad in (np.zeros_like(cur), np.full_like(cur, [90, 80, 70, 255])):
    try:
        region_grade(cur, bad, box, FULL, {}, 100)
        raise AssertionError("invalid sample accepted")
    except ValueError:
        pass
p = Project(width=320, height=200)
track = p.tracks_of("video")[-1]
for i, data in enumerate((ref, cur)):
    path = str(root/f"chart{i}.png")
    cv2.imencode(".png", data[:, :, :3])[1].tofile(path)
    p.media[path] = fu.probe(path)
    c = Clip("image", track.id, i, 1, path=path)
    p.clips.append(c)
c.lumetri = {"curve_red": [[0, 0], [.5, .51], [1, 1]]}
s = Session()
s.reset(p, None)
s.set_playhead(1.2)
original = p.to_dict()
stamp = export_previews.signature(p)
d = MatchDialog(s, c, .4)
d.amount.setValue(0)
assert d.clip.lumetri == c.lumetri and np.array_equal(image_view(d.cur.image), image_view(d.before))
d.reset()
d.cur.box = d.ref.box = box
d.refresh()
capture(d)
d.reject()
assert not s.dirty and original == p.to_dict()
d = MatchDialog(s, c, .4)
d.cur.box = d.ref.box = box
d.refresh()
expected = image_view(d.cur.image).copy()
d.accept()
assert s.dirty and export_previews.signature(p) != stamp
rend = Renderer(export=True)
st = dict(out=str(root/"grade.mp4"), size=(320, 200), format="mp4_h264", captions="none", audio=False,
          range=(1.2, 1.4), fps=30, crf=12, preset="veryfast", hw="")
plan = FramePlan(p, st, 320, 200)
assert np.array_equal(expected, plan.picture(rend, 1.2))
job = ExportJob(p.to_dict(), st)
result = []
job.done.connect(lambda ok, msg: result.append((ok, msg)))
job.run()
assert result[0][0], result
cap = cv2.VideoCapture(st["out"])
ok, decoded = cap.read()
cap.release()
mae = np.abs(decoded.astype(float)-expected[:, :, :3]).mean()
print("PASS full preview, cache invalidated, export MAE", mae)
assert ok and mae < 8
s.undo()
assert original == s.project.to_dict()
s.redo()
assert s.project.clip(c.id).lumetri == c.lumetri and s.project.to_dict() != original
print("PASS amount zero, flat and alpha masks, cancel and undo")
print("FAILS: 0")
