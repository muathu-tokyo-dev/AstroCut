"""P-78 behavior checks. Synthetic projects, isolated settings, offscreen widgets."""
import os
import sys
from pathlib import Path

sys.path.insert(0, sys.argv[1])
root = Path(sys.argv[2]) / "out" / "p78"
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
from types import SimpleNamespace
import cv2
from editor import export_settings as es, export_previews, queue_store
from editor.model import parse_srt
from editor.panels.export import ExportDialog, ExportJob, FramePlan
from editor.mainwindow import MainWindow
from editor.render import Renderer

p = Project(width=320, height=180)
vi, en = Track("caption", "Title"), Track("caption", "Title")
p.tracks[:0] = [vi, en]
p.clips = [Clip("text", vi.id, 0, 1, text="Tiếng Việt"),
           Clip("text", en.id, 0, 1, text="I"),
           Clip("text", vi.id, 0, .2, text="Before"),
           Clip("text", en.id, .8, .2, text="After")]
assert len(es.caption_cues(p, .2, .8)) == 2
en.hidden = True
p.tracks[:2] = [en, vi]
d = ExportDialog(p, str(root), "Tracks", None, playhead=.5)
d.tabs.setCurrentIndex(4)
assert d.caption_track.currentData() == vi.id
d.split_srt.setChecked(True)
for tr, suffix in ((vi, "vi"), (en, "en")):
    check, text = d.caption_rows[tr.id]
    check.setChecked(True)
    text.setText(suffix)
d._render_preview()
capture(d)
st = dict(d.collect(), out=str(root/"review.mp4"), range=(.2, .8), audio=False,
          size=(320, 180), fps=30, format="mp4_h264", hw="")
d.close()
assert len(st["caption_files"]) == 2
assert len(queue_store.sidecar(st)) == 2


def run(settings, expected=True):
    job = ExportJob(p.to_dict(), settings)
    done = []
    job.done.connect(lambda ok, msg: done.append((ok, msg)))
    job.run()
    print(done)
    assert done and done[0][0] == expected
    return done[0][1]


def decoded(path):
    cap = cv2.VideoCapture(path)
    ok, frame = cap.read()
    cap.release()
    assert ok
    return frame


video = run(st)
assert decoded(video).max() < 10
for suffix, word in (("vi", "Tiếng Việt"), ("en", "I")):
    assert parse_srt((root/f"review.{suffix}.srt").read_text(encoding="utf8")) == [(0., .6, word)]
assert es.next_free(str(root/"alt.mp4"), ["vi", "en"], [str(root/"alt.en.srt")]).endswith("alt_2.mp4")
assert run(st).endswith("review_2.mp4") and (root/"review_2.en.srt").exists()
print("PASS isolated SRT clipped and rebased, legacy merge, reserved paths")
fake = SimpleNamespace(s=SimpleNamespace(project=p), statusBar=lambda: SimpleNamespace(showMessage=lambda *a: None))
MainWindow.export_srt(fake, str(root/"direct.srt"), en.id)
assert "After" in (root/"direct.srt").read_text() and "Before" not in (root/"direct.srt").read_text()
pictures = []
rend = Renderer()
for tr in (vi, en):
    burn = dict(st, captions="burn", caption_track=tr.id, caption_files=[], out=str(root/f"{tr.id}.mp4"))
    assert export_previews.reason(p, burn, (320, 180))
    plan = FramePlan(p, burn, 320, 180)
    picture = plan.picture(rend, .4)[:, :, :3].copy()
    expected = Project.from_dict(p.to_dict())
    for t in expected.tracks_of("caption"):
        t.hidden = t.id != tr.id
    img, reference = rend.render(expected, .4, 320, 180)
    assert np.array_equal(reference[:, :, :3], picture)
    actual = decoded(run(burn))
    region = picture.max(2) > 50
    assert region.sum() > 5 and np.abs(actual.astype(float)-picture)[region].mean() < 18
    pictures.append(picture)
assert not np.array_equal(*pictures) and en.hidden and not vi.hidden
print("PASS selected burn vs single-track reference, decoded text and cache")
paths = [Path(video), root/"review.en.srt", root/"review.vi.srt"]
originals = [path.read_bytes() for path in paths]
replace = os.replace


def locked(src, dst):
    if Path(dst) == paths[-1] and ".part.srt" in str(src):
        raise PermissionError("simulated lock")
    replace(src, dst)


with patch.object(os, "replace", locked):
    assert "simulated lock" in run(dict(st, replace=True), False)
assert originals == [path.read_bytes() for path in paths] and not list(root.glob(".*.astrocut-*"))
assert "different suffix" in run(dict(st, caption_files=[[vi.id, "x"], [en.id, "X"]]), False)
p.tracks.remove(en)
assert "missing" in run(st, False) and "missing" in run(burn, False)
print("PASS second SRT rollback, duplicate suffix and missing track")
print("FAILS: 0")
