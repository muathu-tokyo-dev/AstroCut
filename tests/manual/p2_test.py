"""Phase 2: source patching, track targeting, sync lock, lift/extract. argv: app_dir scratch_dir"""
import os, sys
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = r"C:\Windows\Fonts"
app_dir, scratch = sys.argv[1], sys.argv[2]
out = os.path.join(scratch, "out")
os.environ["ASTROCUT_SETTINGS"] = os.path.join(out, "p2_settings.ini")
sys.path.insert(0, app_dir)
from PyQt6.QtCore import QPointF, Qt, QEvent
from PyQt6.QtGui import QMouseEvent
from PyQt6.QtWidgets import QApplication
app = QApplication(sys.argv)
from editor.theme import apply_theme
apply_theme(app)
from editor.mainwindow import MainWindow
from editor.model import Project, Clip
from editor import timeline as tl

fails = []
def check(c, m):
    print(("PASS " if c else "FAIL ") + m)
    if not c:
        fails.append(m)
def pump(n=20):
    for _ in range(n):
        app.processEvents()

src = os.path.join(scratch, "sample.mp4")   # 8 s, video + audio
w = MainWindow()
w.resize(1600, 900)
w.show()
s = w.s
pr = s.project
s.add_track("video")        # the checks below use three video and three audio tracks
s.add_track("audio")
s.commit()
V = {t.name: t for t in pr.tracks}
check(pr.patched("video") is V["V1"] and pr.patched("audio") is V["A1"], "default patch V1 / A1")
check(all(t.targeted and t.sync_lock for t in pr.tracks), "tracks targeted + sync-locked by default")

# --- source patching -> V2, audio off
w.open_in_source(src, 1.0, 3.0)
pump()
pr.patch_video = V["V2"].id
pr.patch_audio = "off"
w.source.send("overwrite")
pump()
check([(c.kind, c.track_id) for c in pr.clips] == [("video", V["V2"].id)], "source goes to patched V2, audio disconnected")
pr.clips.clear()
pr.patch_video, pr.patch_audio = "", V["A2"].id
w.source.send("overwrite")
kinds = sorted((c.kind, pr.track(c.track_id).name) for c in pr.clips)
check(kinds == [("audio", "A2"), ("video", "V1")], f"patch A2 honoured: {kinds}")
pr.clips.clear()
pr.patch_video = pr.patch_audio = "off"
w.source.send("overwrite")
check(not pr.clips, "nothing placed when no track is patched")
pr.patch_video = pr.patch_audio = ""

# --- layout: V1+A1 clip 0-8, V2 title clip 4-6 (not edited by source insert)
def reset_layout():
    pr.clips.clear()
    s.place_media(src, 0.0)   # V1 + A1, 0-8
    pr.clips.append(Clip("text", V["V2"].id, 4.0, 2.0))
    s.structure()
def v2():
    return next(c for c in pr.clips if c.track_id == V["V2"].id)

reset_layout()
s.set_playhead(2.0)
w.open_in_source(src, 0.0, 1.0)
w.source.send("insert")   # 1 s into V1/A1 at 2 s
check(abs(v2().start - 5.0) < 1e-6, "insert: sync-locked V2 shifts (4 -> 5)")
reset_layout()
V["V2"].sync_lock = False
s.set_playhead(2.0)
w.source.send("insert")
check(abs(v2().start - 4.0) < 1e-6, "insert: V2 with sync lock off stays put")
V["V2"].sync_lock = True

# --- lift: only targeted tracks
reset_layout()
pr.in_point, pr.out_point = 1.0, 3.0
V["A1"].targeted = False
w.lift()
v1 = sorted((round(c.start, 3), round(c.end, 3)) for c in pr.clips if c.track_id == V["V1"].id)
a1 = sorted((round(c.start, 3), round(c.end, 3)) for c in pr.clips if c.track_id == V["A1"].id)
check(v1 == [(0.0, 1.0), (3.0, 8.0)], f"lift leaves a gap on targeted V1: {v1}")
check(a1 == [(0.0, 8.0)], "lift skips untargeted A1")
check(pr.in_point == 1.0, "lift keeps In/Out")
s.undo()
pr = s.project
V = {t.name: t for t in pr.tracks}
check(len([c for c in pr.clips if c.track_id == V["V1"].id]) == 1, "lift is undoable")

# --- extract: closes gap, sync-locked tracks follow
for t in pr.tracks:
    t.targeted = True
reset_layout()
pr.in_point, pr.out_point = 1.0, 3.0
V["V2"].targeted = False
w.extract()
v1 = sorted((round(c.start, 3), round(c.end, 3)) for c in pr.clips if c.track_id == V["V1"].id)
check(v1 == [(0.0, 1.0), (1.0, 6.0)], f"extract closes the gap: {v1}")
check(abs(v2().start - 2.0) < 1e-6, "extract: sync-locked untargeted V2 follows (4 -> 2)")
check(pr.in_point < 0 and abs(s.playhead - 1.0) < 1e-6, "extract clears In/Out, playhead to In")

reset_layout()
V["V2"].sync_lock = False
pr.in_point, pr.out_point = 1.0, 3.0
w.extract()
check(abs(v2().start - 4.0) < 1e-6, "extract: V2 with sync lock off stays")
V["V2"].sync_lock = True
V["V2"].targeted = True

pr.in_point = pr.out_point = -1
check(not s.lift(), "lift without In/Out is refused")

# --- ripple delete respects sync lock
reset_layout()
V["V2"].sync_lock = False
pr.clips.append(Clip("text", V["V3"].id, 9.0, 1.0))
s.place_media(src, 8.0)   # V1/A1 8-16
first = [c.id for c in pr.clips if c.start == 0.0]
s.delete(first, ripple=True)
check(abs(v2().start - 4.0) < 1e-6, "ripple delete: sync-off V2 stays")
v3 = next(c for c in pr.clips if c.track_id == V["V3"].id)
check(abs(v3.start - 1.0) < 1e-6, "ripple delete: sync-locked V3 shifts")
V["V2"].sync_lock = True

# --- add edit + edit points use targeted tracks
reset_layout()
s.select([])
for t in pr.tracks:
    t.targeted = t.name == "V2"
s.razor(5.0)
check(len([c for c in pr.clips if c.track_id == V["V1"].id]) == 1 and
      len([c for c in pr.clips if c.track_id == V["V2"].id]) == 2, "Add Edit cuts targeted tracks only")
s.set_playhead(0.0)
w.jump_edit(1)
check(abs(s.playhead - 4.0) < 1e-6, f"next edit point from targeted V2 only ({s.playhead})")
for t in pr.tracks:
    t.targeted = True

# --- header clicks
cv = w.timeline
pump()
def click_header(track, key):
    for tr, ty, h in cv.rows():
        if tr is track:
            for k, rect, on in cv._header_buttons(tr, ty, h):
                if k == key:
                    p = rect.center()
                    cv.mousePressEvent(QMouseEvent(QEvent.Type.MouseButtonPress, p, cv.mapToGlobal(p),
                                                   Qt.MouseButton.LeftButton, Qt.MouseButton.LeftButton,
                                                   Qt.KeyboardModifier.NoModifier))
                    return True
    return False
click_header(V["V3"], "patch")
check(pr.patched("video") is V["V3"], "click source column patches V3")
click_header(V["V3"], "patch")
check(pr.patched("video") is None, "click again disconnects")
click_header(V["V1"], "patch")
click_header(V["A2"], "target")
check(not V["A2"].targeted, "click target box toggles targeting")
click_header(V["A2"], "sync")
check(not V["A2"].sync_lock, "click sync icon toggles sync lock")

# --- save / load
path = os.path.join(out, "p2_roundtrip.hcproj")
pr.patch_audio = V["A3"].id
pr.save(path)
p2 = Project.load(path)
T = {t.name: t for t in p2.tracks}
check(p2.patched("audio").name == "A3" and not T["A2"].targeted and not T["A2"].sync_lock, "fields survive save/load")
old = {"width": 1920, "height": 1080, "fps": 30, "tracks": [{"kind": "video", "name": "V1"}, {"kind": "audio", "name": "A1"}]}
po = Project.from_dict(old)
check(po.tracks[0].targeted and po.tracks[0].sync_lock and po.patched("video").name == "V1", "old project defaults")

# screenshot
s.set_playhead(3.0)
pr.in_point, pr.out_point = 2.0, 5.0
s.commit()
pump(30)
w.docks["timeline"].grab().save(os.path.join(out, "p2_timeline.png"))
w.docks["program"].grab().save(os.path.join(out, "p2_program.png"))
s.dirty = False
print("FAILS:", len(fails))
