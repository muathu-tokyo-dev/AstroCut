"""Replace Footage: Project panel right-click / Clip menu / timeline clip menu -> another file; every clip in
every sequence (open and closed) and every subclip of that media uses the new file, in / out points clamped
to the new duration; kind mismatch refused; undo / redo; save / reopen.
argv: app_dir scratch_dir"""
import os, shutil, sys
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = r"C:\Windows\Fonts"
app_dir, scratch = sys.argv[1], sys.argv[2]
out = os.path.join(scratch, "out")
os.makedirs(out, exist_ok=True)
os.environ["ASTROCUT_SETTINGS"] = os.path.join(out, "q1_settings.ini")
sys.path.insert(0, app_dir)
sys.stdout.reconfigure(encoding="utf-8")
import cv2
import numpy as np
from PyQt6.QtCore import QPoint
from PyQt6.QtGui import QContextMenuEvent
from PyQt6.QtWidgets import QApplication, QMenu
app = QApplication(sys.argv)
from editor.theme import apply_theme
apply_theme(app)
from editor import ffmpeg_utils as fu
from editor.mainwindow import MainWindow
from editor.model import MIN_CLIP

fails = []
def check(c, m):
    print(("PASS " if c else "FAIL ") + m, flush=True)
    if not c:
        fails.append(m)
def pump(n=10):
    for _ in range(n):
        app.processEvents()
shown = []
QMenu.exec = lambda self, *a: shown.append(self)

root = os.path.normpath(os.path.join(scratch, "q1 thư mục"))
shutil.rmtree(root, ignore_errors=True)
os.makedirs(root)
A = os.path.join(root, "long_a.mp4")
B = os.path.join(root, "short_b.mp4")
P = os.path.join(root, "still.png")
shutil.copy(os.path.join(scratch, "sample.mp4"), A)                    # 8 s
fu.run([fu.FFMPEG, "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=640x360:rate=30:duration=3",
        "-f", "lavfi", "-i", "sine=frequency=500:duration=3", "-c:v", "libx264", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-shortest", B], check=True)
cv2.imencode(".png", np.full((90, 160, 3), (40, 200, 40), np.uint8))[1].tofile(P)
A, B, P = map(os.path.normpath, (A, B, P))

w = MainWindow()
w.resize(1600, 900)
w.show()
pump()
s = w.s
pr = lambda: s.project
asked = []
w._replace_hook = lambda old: (asked.append(old), B)[1]

check(s.import_files([A]) == 1, "imported")
A = next(iter(pr().media))
pr().media[A].label = ""
s.place_media(A, 0.0, in_point=1.0, out_point=2.5)        # in 1, 1.5 s long: fits in the new 3 s file
s.place_media(A, 5.0, in_point=4.0, out_point=7.5)        # in 4: past the new end
s.structure()
sc = s.make_subclip(A, 5.0, 7.0, "late part")
sc2 = s.make_subclip(A, 0.5, 6.0, "long part")
seq1 = pr().seq_id
seq2 = s.new_sequence("Second")
s.place_media(A, 0.0, in_point=2.0, out_point=6.0)
s.structure()
s.switch_sequence(seq1)
pump()
check(sum(1 for c in pr().all_clips() if (c.path if hasattr(c, "path") else c["path"]) == A) == 6,
      "6 clips (video + audio, 2 sequences) use the old file")
before = s.project_to_dict() if hasattr(s, "project_to_dict") else None

# ---- Project panel right-click
pp = w.project_panel
pp.set_view(1)
pp.rebuild()
pp.select_key(A)
pp.sender = lambda: pp.tree
pp._menu(QPoint(5, 5))
names = [a.text() for a in pp._last_menu.actions() if a.text()]
check("Replace Footage…" in names, f"Project panel menu has Replace Footage ({names})")
pp.select_key("sub:" + sc["id"])
pp._menu(QPoint(5, 5))
check("Replace Footage…" in [a.text() for a in pp._last_menu.actions()], "subclip item: Replace Footage too")
pp.select_key(A)
pp._menu(QPoint(5, 5))
n_hist = len(s.history.labels)
next(a for a in pp._last_menu.actions() if a.text() == "Replace Footage…").trigger()
pump()
check(asked == [A], "hook asked with the item's path")
check(B in pr().media and A not in pr().media, "Project item now points at the new file")
check(abs(pr().media[B].duration - 3.0) < 0.1, f"item duration read from the new file ({pr().media[B].duration:.2f})")
all_paths = [(c.path if hasattr(c, "path") else c["path"]) for c in pr().all_clips()]
check(all_paths.count(B) == 6 and A not in all_paths, "every clip in every sequence uses the new file")
D = pr().media[B].duration
cl = sorted((c for c in pr().clips if c.kind == "video"), key=lambda c: c.start)
check(abs(cl[0].in_point - 1.0) < 1e-6 and abs(cl[0].duration - 1.5) < 1e-6, "clip inside the new duration unchanged")
check(cl[1].in_point <= D - MIN_CLIP + 1e-6 and cl[1].in_point + cl[1].source_duration <= D + 1e-6
      and cl[1].duration >= MIN_CLIP, f"clip past the end clamped (in {cl[1].in_point:.3f}, dur {cl[1].duration:.3f})")
pk = pr().packed[seq2]["clips"]
check(all(c["in_point"] == 2.0 and c["in_point"] + c["duration"] * c.get("speed", 1.0) <= D + 1e-6 for c in pk),
      "clips of the closed sequence clamped")
s1_ = pr().subclip("sub:" + sc["id"])
s2_ = pr().subclip("sub:" + sc2["id"])
check(s1_["path"] == B and s2_["path"] == B, "subclips use the new file")
check(s1_["in"] < s1_["out"] <= D + 1e-6 and s2_["in"] == 0.5 and abs(s2_["out"] - min(6.0, D)) < 1e-3,
      f"subclip in / out clamped ({s1_['in']}-{s1_['out']}, {s2_['in']}-{s2_['out']})")
check(len(s.history.labels) == n_hist + 1, "one undo step")
w.render_program() if hasattr(w, "render_program") else None
pump()

# ---- undo / redo
s.undo()
pump()
all_paths = [(c.path if hasattr(c, "path") else c["path"]) for c in pr().all_clips()]
check(A in pr().media and B not in pr().media, "undo: old item back, new one gone")
check(all_paths.count(A) == 6, "undo: clips use the old file")
cl = sorted((c for c in pr().clips if c.kind == "video"), key=lambda c: c.start)
check(abs(cl[1].in_point - 4.0) < 1e-6 and abs(cl[1].duration - 3.5) < 1e-6, "undo: original in / out")
check(pr().subclip("sub:" + sc["id"])["in"] == 5.0, "undo: subclip range back")
s.redo()
pump()
check(B in pr().media and A not in pr().media, "redo: new item")
check([(c.path if hasattr(c, "path") else c["path"]) for c in pr().all_clips()].count(B) == 6, "redo: clips use new file")
s.undo()
pump()

# ---- kind mismatch: a still for a video
w._replace_hook = lambda old: P
check(not w.replace_footage(A), "a still cannot replace a video")
check(A in pr().media, "nothing changed")

# ---- timeline clip menu + Clip menu (selected clip)
w._replace_hook = lambda old: B
cv = w.timeline
vid = sorted((c for c in pr().clips if c.kind == "video"), key=lambda c: c.start)[0]
tr, ty, h = next(r for r in cv.rows() if r[0].id == vid.track_id)
x = cv.x_of(vid.start + 0.5)
shown.clear()
cv.contextMenuEvent(QContextMenuEvent(QContextMenuEvent.Reason.Mouse, QPoint(int(x), int(ty + h / 2)),
                                      cv.mapToGlobal(QPoint(int(x), int(ty + h / 2)))))
menu = shown[-1] if shown else None
ent = [a for a in menu.actions() if a.text().startswith("Replace Footage")] if menu else []
check(len(ent) == 1, "timeline clip menu has Replace Footage")
clip_menu = next(a.menu() for a in w.menuBar().actions() if a.text() == "C&lip")
act = next((a for a in clip_menu.actions() if a.text() == "Replace Footage…"), None)
check(act is not None, "Clip menu has Replace Footage…")
s.select([vid.id])
act.trigger()
pump()
check(B in pr().media and all(c.path == B for c in pr().clips), "Clip menu replaces the selected clip's media")

# ---- save / reopen
proj = os.path.join(root, "q1.hcproj")
s.path = proj
w.save_project()
s.dirty = False
check(w.open_project(proj, confirm=False), "reopens")
pump()
check(B in pr().media and all(c.path == B for c in pr().clips), "saved with the new file")
w.grab()

s.dirty = False
w.close()
pump()
print("FAILS:", len(fails))
for f in fails:
    print("  -", f)
sys.exit(1 if fails else 0)
