"""Project panel feedback 18/12: columns Name, Frame Rate ("30 fps"), Media Start, Media End…; Icon View type
badges and multi-line tooltips; white Properties box with Premiere's facts; Delete in the Project panel (sequences
ask first, the last sequence too -> "(no sequences)", Undo brings things back, Shift+Delete does not).
argv: app_dir scratch_dir"""
import os, sys, time
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = r"C:\Windows\Fonts"
app_dir, scratch = sys.argv[1], sys.argv[2]
out = os.path.join(scratch, "out")
os.makedirs(out, exist_ok=True)
os.environ["ASTROCUT_SETTINGS"] = os.path.join(out, "t3_settings.ini")
sys.path.insert(0, app_dir)
sys.stdout.reconfigure(encoding="utf-8")
from PyQt6.QtCore import QEvent, QMimeData, QPointF, Qt
from PyQt6.QtGui import QDropEvent, QImage, QKeyEvent
from PyQt6.QtWidgets import QApplication
app = QApplication(sys.argv)
from editor.theme import apply_theme
apply_theme(app)
from editor.mainwindow import MainWindow
from editor import timeline as tlm
from editor.model import Project
from editor.panels import project_panel as ppm

fails = []
def check(c, m):
    print(("PASS " if c else "FAIL ") + m)
    if not c:
        fails.append(m)
def pump(n=20):
    for _ in range(n):
        app.processEvents()
def wait(cond, sec=20):
    t0 = time.time()
    while time.time() - t0 < sec and not cond():
        app.processEvents()
        time.sleep(0.03)
    return cond()
def key(widget, k, mods=Qt.KeyboardModifier.NoModifier):
    QApplication.sendEvent(widget, QKeyEvent(QEvent.Type.KeyPress, k, mods))
    pump()

src = os.path.join(scratch, "sample.mp4")
w = MainWindow()
w.resize(1600, 900)
w.show()
pump(40)
s = w.s
pp = w.project_panel
pr = lambda: s.project
s.import_files([src])
check(wait(lambda: src.replace("\\", "/") in {p.replace("\\", "/") for p in pr().media} or len(pr().media) == 1),
      "sample imported")
mkey = next(iter(pr().media))
m = pr().media[mkey]
check(m.sample_rate > 0 and m.channels >= 1 and m.vcodec == "h264" and m.acodec == "aac",
      f"probe reads audio format and codecs ({m.sample_rate} Hz, {m.channels} ch, {m.vcodec}/{m.acodec})")
pp.rebuild()
pump()

# --- columns: Name, Frame Rate, Media Start, Media End, then Type…
hdr = pp.tree.header()
shown = [ppm.COLUMNS[hdr.logicalIndex(v)] for v in range(hdr.count())]
check(shown[:5] == ["Name", "Frame Rate", "Media Start", "Media End", "Type"], f"column order ({shown[:6]})")
def tree_item(k):
    stack = [pp.tree.invisibleRootItem()]
    while stack:
        n = stack.pop()
        for i in range(n.childCount()):
            ch = n.child(i)
            if ch.data(0, ppm.ROLE_PATH) == k:
                return ch
            stack.append(ch)
it = tree_item(mkey)
fr, ms, me = (it.text(ppm.COLUMNS.index(c)) for c in ("Frame Rate", "Media Start", "Media End"))
check(fr == "30 fps", f"Frame Rate shows '30 fps' ({fr!r})")
check(ms == "00:00:00:00" and me == tlm.fmt_tc(m.duration - 1 / pr().fps, pr().fps),
      f"Media Start / Media End ({ms} – {me})")
check(ppm.fps_text(29.97) == "29.97 fps" and ppm.fps_text(23.976) == "23.976 fps", "fractional rates keep digits")

# --- Icon View: badges and the multi-line tooltip
pp.set_view(ppm.VIEW_ICON)
pump()
g = next(pp.grid.item(i) for i in range(pp.grid.count()) if pp.grid.item(i).data(ppm.ROLE_PATH) == mkey)
check(g.data(ppm.ROLE_BADGE) == "av", f"video with sound: video+audio badge ({g.data(ppm.ROLE_BADGE)})")
tip = g.toolTip().split("\n")
check(tip[0] == m.display and tip[1] == "Movie, 1280 x 720 (1.0)" and tip[2].endswith(", 30 fps")
      and tip[3] == f"{m.sample_rate} Hz - Stereo" if m.channels == 2 else tip[3].startswith(f"{m.sample_rate} Hz"),
      f"tooltip lines ({tip})")
sq = next(pp.grid.item(i) for i in range(pp.grid.count()) if pp.grid.item(i).data(ppm.ROLE_PATH).startswith("seq:"))
check(sq.data(ppm.ROLE_BADGE) == "sequence" and sq.toolTip().split("\n")[1].startswith("Sequence, "),
      "sequence badge and tooltip")
pp.grid.resize(600, 400)
pump()
img = pp.grid.viewport().grab().toImage()
r = pp.grid.visualItemRect(g)
dark = sum(1 for x in range(r.left(), r.left() + 48) for y in range(r.top(), r.bottom())   # badge: bottom left
           if 0 <= x < img.width() and 0 <= y < img.height() and QImage.pixel(img, x, y) & 0xFFFFFF == 0xE8E8E8)
pp.grid.viewport().grab().save(os.path.join(out, "t3_icons.png"))
check(dark > 3, f"the badge is painted on the thumbnail ({dark} glyph pixels)")
pp.set_view(ppm.VIEW_LIST)
pump()

# --- Properties: white box, "Key: value" lines
dialogs = []
w._dialog_hook = dialogs.append
w.show_properties(mkey)
d = dialogs[-1]
rows = dict(d.rows)
check(rows.get("Image Size") == "1280 x 720" and rows.get("Frame Rate") == "30.00"
      and rows.get("Source Audio Format", "").startswith(f"{m.sample_rate} Hz - Compressed - ")
      and rows.get("Video Codec Type") == "H.264" and "Total Duration" in rows and "Pixel Aspect Ratio" in rows,
      f"Premiere-style facts ({sorted(rows)})")
check("File Path: " + mkey in d.text() and "Type: Movie" in d.text(), "plain 'Key: value' lines")
d.show()
pump()
img = d.box.viewport().grab().toImage()
c = img.pixelColor(img.width() - 8, img.height() - 8)
check(c.red() > 240 and c.green() > 240 and c.blue() > 240, f"white background ({c.name()})")
d.grab().save(os.path.join(out, "t3_properties.png"))
d.close()

# --- Delete in the Project panel
asked = []
pp._confirm_hook = lambda title, text: (asked.append((title, text)), True)[1]
s.place_media(mkey, 0.0, None)
s.structure()
seq0 = pr().seq_id
n_clips = len(pr().clips)
check(n_clips >= 1, "a clip in the sequence")
pp.select_key("seq:" + seq0)
pump()
key(pp.tree, Qt.Key.Key_Delete)
check(len(asked) == 1 and "Everything in a deleted sequence" in asked[0][1], "deleting a sequence asks first")
check(pr().no_seq and not pr().clips and pr().visible_seqs() == [], "the last sequence can be deleted")
check(not any(i.data(0, ppm.ROLE_PATH) and i.data(0, ppm.ROLE_PATH).startswith("seq:")
              for i in [pp.tree.topLevelItem(k) for k in range(pp.tree.topLevelItemCount())]),
      "the Project panel lists no sequence")
check(w.docks["timeline"].windowTitle() == "Timeline: (no sequences)", f"title ({w.docks['timeline'].windowTitle()})")
check(w.timeline_panel.seq_tabs.count() == 0, "no Timeline tab")
check(s.history.labels[s.history.index] == "Delete Sequence", f"History step ({s.history.labels[s.history.index]})")
w.timeline.grab().save(os.path.join(out, "t3_no_seq.png"))
# saved and opened again: still none
p2 = Project.from_dict(pr().to_dict())
check(p2.no_seq and p2.visible_seqs() == [], "the state survives saving")
s.undo()
pump()
check(not pr().no_seq and len(pr().clips) == n_clips and pr().seq_id == seq0, "Undo brings the sequence back")
check(w.timeline_panel.seq_tabs.count() == 1 and w.docks["timeline"].windowTitle().startswith("Timeline: ")
      and "(no sequences)" not in w.docks["timeline"].windowTitle(), "tab and title come back")
s.redo()
pump()
check(pr().no_seq, "Redo deletes it again")
# File > New > Sequence makes a sequence again
sid = s.new_sequence("Fresh")
check(not pr().no_seq and pr().seq_name == "Fresh" and pr().visible_seqs()[0]["name"] == "Fresh",
      "New Sequence after none")
s.undo()
pump()
check(pr().no_seq, "undo the new sequence: none again")
# media dropped into the empty Timeline makes the sequence
cv = w.timeline
md = QMimeData()
md.setData(tlm.MEDIA_MIME, f"{mkey}|0|-1|".encode("utf-8"))
y = tlm.RULER_H + 60
ev = QDropEvent(QPointF(tlm.HEADER_W + 40, y), Qt.DropAction.CopyAction, md, Qt.MouseButton.LeftButton,
                Qt.KeyboardModifier.NoModifier)
cv.dropEvent(ev)
pump()
check(not pr().no_seq and pr().clips and pr().seq_name == os.path.splitext(os.path.basename(mkey))[0],
      f"a drop into the empty Timeline makes a sequence ({pr().seq_name}, {len(pr().clips)} clips)")
check(w.timeline_panel.seq_tabs.count() == 1, "its tab shows")

# --- media: Delete is undoable; Shift+Delete is not
s.import_files([os.path.join(scratch, "sample.mp4")])
other = os.path.join(out, "t3_other.mp4")
import shutil
shutil.copy(src, other)
s.import_files([other])
check(wait(lambda: any(os.path.basename(p) == "t3_other.mp4" for p in pr().media)), "second file imported")
okey = next(p for p in pr().media if os.path.basename(p) == "t3_other.mp4")
pp.rebuild()
pp.select_key(okey)
pump()
asked.clear()
key(pp.tree, Qt.Key.Key_Delete)
check(okey not in pr().media and not asked, "Delete removes an unused file (no question)")
s.undo()
pump()
check(okey in pr().media, "Undo brings the file back")
pp.rebuild()
pp.select_key(okey)
pump()
n_before = len(pr().clips)
key(pp.tree, Qt.Key.Key_Delete, Qt.KeyboardModifier.ShiftModifier)
check(okey not in pr().media and asked and "cannot be undone" in asked[-1][1], "Shift+Delete asks and removes")
s.undo()
pump()
check(okey not in pr().media and len(pr().clips) == n_before, "after Shift+Delete Undo does not bring it back")
# a refused confirmation deletes nothing
pp._confirm_hook = lambda title, text: False
pp.select_key("seq:" + pr().seq_id)
pump()
key(pp.tree, Qt.Key.Key_Delete)
check(not pr().no_seq and pr().clips, "No keeps the sequence")
# Delete in the Project panel does not clear Timeline clips
check(len(pr().clips) == n_before, "the Timeline clips stay")

s.dirty = False
w.close()
print("FAILS:", len(fails))
for f in fails:
    print("  -", f)
sys.exit(1 if fails else 0)
