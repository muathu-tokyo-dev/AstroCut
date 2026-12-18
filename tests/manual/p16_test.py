"""P-16: Match Frame and Replace With Clip. argv: app_dir scratch_dir"""
import os, sys
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = r"C:\Windows\Fonts"
app_dir, scratch = sys.argv[1], sys.argv[2]
out = os.path.join(scratch, "out")
os.makedirs(out, exist_ok=True)
os.environ["ASTROCUT_SETTINGS"] = os.path.join(out, "p16_settings.ini")
sys.path.insert(0, app_dir)
sys.stdout.reconfigure(encoding="utf-8")
from PyQt6.QtCore import QPoint, Qt
from PyQt6.QtWidgets import QApplication
app = QApplication(sys.argv)
from editor.theme import apply_theme
apply_theme(app)
from editor.mainwindow import MainWindow
from editor.model import Project, new_id

fails = []
def check(c, m):
    print(("PASS " if c else "FAIL ") + m)
    if not c:
        fails.append(m)
def pump(n=20):
    for _ in range(n):
        app.processEvents()
w = MainWindow()
w.resize(1600, 900)
w.show()
pump(40)
s = w.s
pr = lambda: s.project
sample = os.path.join(scratch, "sample.mp4")
from PyQt6.QtTest import QTest
from PyQt6.QtCore import QMimeData
from PyQt6.QtGui import QDropEvent, QDragMoveEvent
from PyQt6.QtWidgets import QMenu
from editor import ffmpeg_utils as fu
from editor.timeline import MEDIA_MIME
from editor.effects import new_effect
import copy

alt = os.path.join(out, "p16 replacement.mp4")
fu.run([fu.FFMPEG, "-v", "error", "-y", "-f", "lavfi", "-i", "color=red:s=320x180:r=24:d=6",
        "-f", "lavfi", "-i", "sine=frequency=660:duration=6", "-c:v", "libx264", "-pix_fmt", "yuv420p",
        "-c:a", "aac", alt], check=True)
s.import_files([sample, alt])
src, alt = s.canon(sample), s.canon(alt)
cv = w.timeline
s.set_linked_selection(True)
v2, v1 = pr().tracks_of("video")[:2]
pair = s.place_media(src, 1., v1.id, 1., 4.)
v, a = pair
upper = s.place_media(alt, 1., v2.id, 2., 4., audio=False)[0]
other = s.place_media(src, 4., v1.id, 0., 2., audio=False)[0]
v.scale = .75
v.keyframes["rotation"] = [[0., 15., "linear"], [2., 25., "hold"]]
v.trans_in = dict(type="cross", dur=.5)
v.effects.append(new_effect("gaussian_blur", new_id()))
a.audio_fade_in = .4
s.structure()
s.select([v.id])
s.set_playhead(2.)
pump()
def press_f():
    cv.setFocus()
    QTest.keyClick(cv, Qt.Key.Key_F)
    pump()

press_f()
check(w.source.media and w.source.media.path == alt and w.source.t == 3. and w._source_has_focus(),
      "F opens highest targeted clip even when lower clip is selected")
v2.targeted = False
press_f()
check(w.source.media.path == src and w.source.t == 2. and (w.source.in_pt, w.source.out_pt) == (1., 4.),
      "V1 frame + timeline clip bounds in Source")
v.speed = 1.5
v.remap = .5
press_f()
check(abs(w.source.t - 52/30) < 1e-5, "source frame index at 1.5x speed with remap")
v.reverse = True
press_f()
check(abs(w.source.t - 142/30) < 1e-5, "reverse uses the frame rendered in Program")
v.hold = 2.5
press_f()
check(w.source.t == 2.5 and s.playhead == 2., "frame hold, no sequence seek")
v.hold, v.speed, v.remap, v.reverse = -1., 1., 1., False
s.set_playhead(4.)
press_f()
check(w.source.t == 0., "incoming clip owns the cut")
s.set_playhead(7.)
check(not w.match_frame() and w.source.t == 0., "gap leaves Source alone")
s.set_playhead(2.)
v1.targeted = False
check(s.match_target() is a, "target audio only")
v1.targeted = True
s.commit()
w.open_in_source(alt, .5, 1., 3.)
pump()
old = copy.deepcopy(v)
menu = QMenu(w)
w.replace_menu(menu)
sub = menu.actions()[0].menu()
check(len(sub.actions()) == 3, "three Replace With Clip choices")
sub.actions()[0].trigger()
pump()
check(v.path == a.path == alt and v.in_point == a.in_point == .5 and v.duration == 3., "replace from In, ignore Out")
old.path, old.in_point = alt, .5
check(old == v and a.audio_fade_in == .4 and a.link_id == v.link_id, "preserve clip identity, effects, keys and fades")
check(other.path == src and s.playhead == 2. and other.start == 4., "independent instance, no ripple")
s.undo()
pump()
check(pr().clip(v.id).path == src and pr().clip(a.id).path == src, "one undo restores both")
s.redo()
pump()
v, a = pr().clip(v.id), pr().clip(a.id)
check(v.path == a.path == alt, "one redo restores both")
s.select([v.id])
w.open_in_source(src, .5, 1., 3.5)
check(w.replace_edit("match") and v.src_time(2.) == 3.5 and a.in_point == v.in_point, "match source to playhead")
pr().track(a.track_id).locked = True
before = copy.deepcopy(pr().clips)
check(not w.replace_edit("source") and before == pr().clips, "locked partner blocks all")
pr().track(a.track_id).locked = False
w.source.seek(.1)
check(not w.replace_edit("match") and before == pr().clips, "not enough head")
w.source.set_marks(6., 7.)
check(not w.replace_edit("source") and before == pr().clips, "not enough tail")
s.offline.add(alt)
check(not s.replace_edit([v], alt) and before == pr().clips, "offline")
s.offline.discard(alt)
w.project_panel.set_view(1)
w.project_panel.select_key(alt)
check(w.replace_edit("bin") and v.path == a.path == alt and v.in_point == 0., "Project item replaces linked pair")
cv.set_zoom(70)
cv.offset = 0.
pump()
def drop(md, mods):
    r = cv.clip_rect(v, *next((y, h) for tr, y, h in cv.rows() if tr.id == v.track_id))
    pt = r.center()
    args = (Qt.DropAction.CopyAction, md, Qt.MouseButton.LeftButton, mods)
    ev = QDragMoveEvent(pt.toPoint(), *args)
    cv.dragMoveEvent(ev)
    check(cv._drop_hint[:3] == (v.track_id, v.start, v.duration), "hint covers entire target")
    ev = QDropEvent(pt, *args)
    cv.dropEvent(ev)
    return ev.isAccepted()

A = Qt.KeyboardModifier.AltModifier
w.source.set_marks(1., 1.5)
w.source.seek(4.)
check(drop(w.source.drag_mime(), A | Qt.KeyboardModifier.ShiftModifier) and v.in_point == 3. and a.in_point == 3.,
      "Alt+Shift drop aligns playheads")
check(drop(w.source.drag_mime("v"), A) and v.in_point == 1. and a.in_point == 3., "Alt drop video only")
md = QMimeData()
md.setData(MEDIA_MIME, f"{alt}|1|2".encode())
check(not drop(md, A) and v.path == src, "too short subclip rejected without overwrite")
md.setData(MEDIA_MIME, alt.encode())
check(drop(md, A) and v.path == a.path == alt and v.in_point == 0., "Alt drop from Project")
restored = Project.from_dict(pr().to_dict())
check(restored.clip(v.id).path == alt and restored.clip(other.id).path == src, "round trip")
img, arr = w.renderer.render(pr(), 3.5, 320, 180)
check(arr[75:105, 140:180, 2].mean() > 220 and arr[75:105, 140:180, 1].mean() < 15, "replacement visible in render")
a.start, a.duration = 1.5, 2.5
s.set_playhead(1.25)
check(s.replace_edit([a, v], src, 1.) and a.in_point == 1.5 and v.in_point == 1.,
      "J/L edit retains delayed audio offset")
check(s.replace_edit([a, v], alt, match=2.) and a.in_point == 2.25 and v.in_point == 1.75,
      "linked audio stays in sync even if playhead only crosses picture")
v.reverse = True
v.speed = 1.5
check(s.replace_edit([v], src, match=5.) and abs(v.src_time(1.25) - 5.) < 1e-6,
      "reverse replacement lines up the source frame")
s.dirty = False
w.close()
print("FAILS:", len(fails))
for f in fails:
    print("  -", f)
sys.exit(1 if fails else 0)
