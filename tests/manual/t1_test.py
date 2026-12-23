"""Timeline feedback 18/12: V1 V2 / A1 A2 by default; a clip dragged or dropped past the last track adds one
(only if dropped there); the Video/Audio line keeps its place (workspace switch, resize); the playhead moves only
on the ruler, empty space = rectangle selection, a clicked gap + Delete closes it; + / - zoom; fade handles;
fx badge at the right; tools under the timecode; panels squeeze to nothing; the Tools grip pushes the
Project panel. argv: app_dir scratch_dir"""
import os, sys
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = r"C:\Windows\Fonts"
app_dir, scratch = sys.argv[1], sys.argv[2]
out = os.path.join(scratch, "out")
os.makedirs(out, exist_ok=True)
os.environ["ASTROCUT_SETTINGS"] = os.path.join(out, "t1_settings.ini")
sys.path.insert(0, app_dir)
sys.stdout.reconfigure(encoding="utf-8")
from PyQt6.QtCore import QEvent, QMimeData, QPointF, Qt
from PyQt6.QtGui import QDragLeaveEvent, QDragMoveEvent, QDropEvent, QImage, QKeyEvent, QKeySequence, QMouseEvent
from PyQt6.QtWidgets import QApplication
app = QApplication(sys.argv)
from editor.theme import apply_theme
apply_theme(app)
from editor.mainwindow import MainWindow
from editor import timeline as tlm
from editor.model import Clip

fails = []
def check(c, m):
    print(("PASS " if c else "FAIL ") + m)
    if not c:
        fails.append(m)
def pump(n=20):
    for _ in range(n):
        app.processEvents()
NM = Qt.KeyboardModifier.NoModifier
def mouse(widget, typ, x, y, mods=NM):
    btn = Qt.MouseButton.LeftButton
    held = Qt.MouseButton.NoButton if typ == QEvent.Type.MouseButtonRelease else btn
    QApplication.sendEvent(widget, QMouseEvent(typ, QPointF(x, y), QPointF(x, y), btn, held, mods))
def click(widget, x, y, mods=NM):
    mouse(widget, QEvent.Type.MouseButtonPress, x, y, mods)
    mouse(widget, QEvent.Type.MouseButtonRelease, x, y, mods)
    pump()
def drag(widget, pts, mods=NM, release=True):
    x0, y0 = pts[0]
    mouse(widget, QEvent.Type.MouseButtonPress, x0, y0, mods)
    for (xa, ya), (xb, yb) in zip(pts, pts[1:]):
        for i in range(1, 5):
            mouse(widget, QEvent.Type.MouseMove, xa + (xb - xa) * i / 4, ya + (yb - ya) * i / 4, mods)
    if release:
        mouse(widget, QEvent.Type.MouseButtonRelease, *pts[-1], mods)
    pump()

from editor.timecode import FrameClock
tip_clip = Clip("video", "v1", 1., 2 / 60)
tip_clip.label = "<Sample>"
tip = tlm._clip_tooltip(tip_clip, FrameClock(60, start=60))
check("&lt;Sample&gt;" in tip and "Start: 00:00:02:00" in tip and "End: 00:00:02:01" in tip
      and "Duration: 00:00:00:02" in tip, "clip tooltip uses inclusive end and unshifted duration")

sample = os.path.join(scratch, "sample.mp4")
w = MainWindow()
w.show()
w.resize(1366, 768)
pump(60)
s = w.s
cv = w.timeline
tp = w.timeline_panel
pr = lambda: s.project
names = lambda: [t.name for t in pr().tracks]
row = lambda name: next((ty, h) for t, ty, h in cv.rows() if t.name == name)

# --- 1. default tracks
check(names() == ["V2", "V1", "A1", "A2"], f"new sequence has V2 V1 A1 A2 only ({names()})")
s.new_sequence()
pump()
check(names() == ["V2", "V1", "A1", "A2"], f"another new sequence too ({names()})")
bar = tp.track_sa.verticalScrollBar()
vh = tp.track_sa.viewport().height()
div = tp._divider_y() - bar.value()
check(abs(div - (tlm.RULER_H + (vh - tlm.RULER_H) / 2)) < 3, f"V1/A1 line mid-way down the panel ({div:.0f} of {vh})")

# --- 2. drop media past the last track
s.import_files([sample])
pump(30)
key = next(iter(pr().media))
cv.zoom_fit()
cv.set_zoom(40)
cv.offset = 0
def md_for(k):
    md = QMimeData()
    md.setData(tlm.MEDIA_MIME, k.encode("utf-8"))
    return md
def drag_move(md, x, y):
    ev = QDragMoveEvent(QPointF(x, y).toPoint(), Qt.DropAction.CopyAction, md, Qt.MouseButton.LeftButton, NM)
    cv.dragMoveEvent(ev)
    pump()
def drop_at(md, x, y):
    ev = QDropEvent(QPointF(x, y), Qt.DropAction.CopyAction, md, Qt.MouseButton.LeftButton, NM)
    cv.dropEvent(ev)
    pump()
bar.setValue(0)   # a small panel: scroll up to the space above the video tracks
pump()
ty_v2, _ = row("V2")
pad_y = ty_v2 - 10
check(cv.pad_at(pad_y) == "video", "space above V2 is the new-video-track zone")
drag_move(md_for(key), cv.x_of(1.0), pad_y)
check(names()[:3] == ["V3", "V2", "V1"], f"dragging above V2 shows a V3 track ({names()})")
check(cv._drop_hint is not None and pr().track(cv._drop_hint[0]).name == "V3", "drop hint on V3")
cv.dragLeaveEvent(QDragLeaveEvent())
pump()
check(names() == ["V2", "V1", "A1", "A2"], f"leaving without dropping: no V3 ({names()})")
drag_move(md_for(key), cv.x_of(1.0), pad_y)
ty_v2b, _ = row("V2")
drop_at(md_for(key), cv.x_of(1.0), ty_v2b - 10)
v3 = next(t for t in pr().tracks if t.name == "V3")
a3 = next((t for t in pr().tracks if t.name == "A3"), None)
vc = [c for c in pr().clips if c.track_id == v3.id]
check(len(vc) == 1 and vc[0].kind == "video", "dropped above V2: the clip is on the new V3")
check(a3 is not None and any(c.track_id == a3.id for c in pr().clips), "its sound goes on the matching A3")
n_before = len(pr().tracks)
s.undo()
pump()
check(names() == ["V2", "V1", "A1", "A2"] and not pr().clips, f"undo removes the clip and its tracks ({names()})")
s.redo()
pump()
check(len(pr().tracks) == n_before, "redo brings them back")
s.undo()
pump()
# audio pad: drop a clip under the last audio track (picture goes on V1, sound on a new audio track? no:
# only the sound part is dragged)
bar.setValue(bar.maximum())
pump()
ty_a2, h_a2 = row("A2")
check(abs(cv.mix_y() - (ty_a2 + h_a2)) < 1e-6, "the Mix row stays right under the last audio track")
ya = cv.mix_y() + tlm.MIX_H + 10
check(ya < cv.height() - 4, "there is empty space under the Mix row")
check(cv.pad_at(ya) == "audio", "space under the Mix row is the new-audio-track zone")
drag_move(md_for(key + "|0|-1|a"), cv.x_of(2.0), ya)
check(names()[-1] == "A3", f"dragging the sound under A2 shows A3 ({names()})")
check(abs(row("A3")[0] - (ty_a2 + h_a2)) < 1e-6, "A3 appears right under A2 (A2 does not move)")
drag_move(md_for(key + "|0|-1|a"), cv.x_of(2.0), ya)
check(names()[-1] == "A3" and cv._drop_hint and pr().track(cv._drop_hint[0]).name == "A3",
      "still on A3 while the mouse stays there")
drop_at(md_for(key + "|0|-1|a"), cv.x_of(2.0), ya)
a3 = next((t for t in pr().tracks if t.name == "A3"), None)
check(a3 is not None and [c.kind for c in pr().clips if c.track_id == a3.id] == ["audio"], "audio clip on new A3")
s.undo()
pump()

# --- 3. moving a clip past the last track
made = s.place_media(sample, 0.0, next(t.id for t in pr().tracks if t.name == "V1"), video=True, audio=False)
s.structure()
pump()
c = made[0]
bar.setValue(0)
pump()
ty_v1, h_v1 = row("V1")
x = cv.x_of(c.start + 1.5)
drag(cv, [(x, ty_v1 + h_v1 - 6), (x, row("V2")[0] + 20), (x, row("V2")[0] - 12), (x, ty_v1 + h_v1 - 6)])
check(names() == ["V2", "V1", "A1", "A2"], f"dragged above V2 then back: no new track ({names()})")
bar.setValue(0)
pump()
ty_v1, h_v1 = row("V1")
drag(cv, [(x, ty_v1 + h_v1 - 6), (x, row("V2")[0] + 20), (x, row("V2")[0] - 12)], release=False)
check(names()[0] == "V3" and cv._temp_track, f"V3 shows while dragging above V2 ({names()})")
mouse(cv, QEvent.Type.MouseButtonRelease, x, row("V3")[0] + 10)
pump()
check(names()[0] == "V3" and pr().track(c.track_id).name == "V3", "released there: the clip is on V3")
s.undo()
pump()
check(names() == ["V2", "V1", "A1", "A2"] and pr().track(pr().clips[0].track_id).name == "V1",
      "undo puts it back on V1 and removes V3")
cv.update()
pump()

# --- 4. playhead only on the ruler; empty space = rectangle selection; gaps
pr().clips.clear()
v1 = next(t for t in pr().tracks if t.name == "V1")
a1 = next(t for t in pr().tracks if t.name == "A1")
c1 = Clip("color", v1.id, 0.0, 2.0)
c2 = Clip("color", v1.id, 4.0, 2.0)
c3 = Clip("color", v1.id, 7.0, 1.0)
pr().clips += [c1, c2, c3]
s.structure()
pump()
s.set_playhead(0.5)
ty_v1, h_v1 = row("V1")
click(cv, cv.x_of(3.0), ty_v1 + h_v1 / 2)
check(abs(s.playhead - 0.5) < 1e-6, f"click on an empty part of a track does not move the playhead ({s.playhead})")
check(cv.gap_sel is not None and abs(cv.gap_sel[1] - 2.0) < 1e-6 and abs(cv.gap_sel[2] - 4.0) < 1e-6,
      f"the gap 2–4 s is selected ({cv.gap_sel})")
img = cv.grab().toImage()
px = img.pixelColor(int(cv.x_of(3.0)), int(ty_v1 + h_v1 / 2))
check(px.blue() > px.red() + 15, "the selected gap is drawn highlighted")
click(cv, cv.x_of(3.0), cv.ruler_y() + 10)
check(abs(s.playhead - 3.0) < 0.05, f"click on the ruler moves the playhead ({s.playhead:.2f})")
check(cv.gap_sel is None, "clicking elsewhere drops the gap selection")
click(cv, cv.x_of(3.0), ty_v1 + h_v1 / 2)
cv.setFocus()
ev = QKeyEvent(QEvent.Type.ShortcutOverride, Qt.Key.Key_Delete, NM)
QApplication.sendEvent(cv, ev)
check(ev.isAccepted(), "Delete goes to the timeline (not the Clear menu command) when a gap is selected")
QApplication.sendEvent(cv, QKeyEvent(QEvent.Type.KeyPress, Qt.Key.Key_Delete, NM))
pump()
check(abs(c2.start - 2.0) < 1e-6 and abs(c3.start - 5.0) < 1e-6 and len(pr().clips) == 3,
      f"Delete on the gap: the clips after it move back ({c2.start}, {c3.start})")
s.undo()
pump()
c2s = next(c for c in pr().clips if abs(c.duration - 2.0) < 1e-6 and c.start > 1)
check(abs(c2s.start - 4.0) < 1e-6, "undo brings the gap back")
# rectangle
s.select([])
drag(cv, [(cv.x_of(1.0), ty_v1 - 8), (cv.x_of(4.5), ty_v1 + h_v1 - 4)])
sel = sorted(pr().clip(i).start for i in s.selected)
check(sel == [0.0, 4.0], f"dragging a rectangle over empty space selects the clips it touches ({sel})")
check(abs(s.playhead - 3.0) < 0.05, "…and does not move the playhead")

# --- 5. zoom keys
za = next(a for a in w.findChildren(type(w.menuBar().actions()[0])) if a.text() == "Zoom In")
keys = [k.toString() for k in za.shortcuts()]
check("=" in keys and "+" in keys, f"Zoom In on = and + ({keys})")
zo = next(a for a in w.findChildren(type(za)) if a.text() == "Zoom Out")
check([k.toString() for k in zo.shortcuts()] == ["-"], "Zoom Out on -")
p0 = cv.pps
za.trigger()
check(cv.pps > p0, "Zoom In zooms in")

# --- 6. fade handles
pr().clips.clear()
cv.pps, cv.offset = 60.0, 0.0
made = s.place_media(sample, 0.0, v1.id)
s.structure()
pump()
vc = next(c for c in made if c.kind == "video")
ac = next(c for c in made if c.kind == "audio")
for clip, name in ((vc, "video"), (ac, "audio")):
    tr = pr().track(clip.track_id)
    ty, h = next((ty, h) for t, ty, h in cv.rows() if t.id == tr.id)
    r = cv.clip_rect(clip, ty, h)
    hs = cv.fade_handles(clip, r, min(16.0, r.height() / 2))
    check(set(hs) == {"in", "out"}, f"{name} clip has fade handles at both ends")
    hi = hs["in"].center()
    check(cv.fade_handle_at(hi) == (clip, "in"), f"{name}: mouse on the left handle")
    drag(cv, [(hi.x(), hi.y()), (hi.x() + 60, hi.y())])
    v = cv.fade_len(clip, "in")
    check(abs(v - 1.0) < 0.05, f"{name}: dragging the handle 1 s right makes a 1 s fade in ({v:.2f})")
    ho = cv.fade_handles(clip, r, min(16.0, r.height() / 2))["out"].center()
    drag(cv, [(ho.x(), ho.y()), (ho.x() - 30, ho.y())])
    check(abs(cv.fade_len(clip, "out") - 0.5) < 0.05, f"{name}: 0.5 s fade out")
check(vc.trans_in and vc.trans_in["type"] == "cross", "video fade = a dissolve from nothing at the clip start")
check(ac.audio_fade_in > 0.9 and ac.audio_fade_out > 0.4, "audio fade = the clip's audio fades")
s.undo()
pump()
check(ac.audio_fade_out == 0 or pr().clip(ac.id).audio_fade_out == 0, "undo removes the last fade")

# --- 7. fx badge on the right end of the name bar
vc = pr().clip(vc.id)
vc.effects = [{"id": "e1", "type": "blur", "on": True}] if not vc.effects else vc.effects
cv.update()
pump()
img = cv.grab().toImage()
tr = pr().track(vc.track_id)
ty, h = next((ty, h) for t, ty, h in cv.rows() if t.id == tr.id)
r = cv.clip_rect(vc, ty, h)
def fx_pixels(image, end, rect):
    scale = image.devicePixelRatio()
    return [image.pixelColor(x, y) for x in range(round((end-16)*scale), round(end*scale))
            for y in range(round((rect.top()+2)*scale), round((rect.top()+11)*scale))]

def white(pixels):
    return sum(min(q.red(), q.green(), q.blue()) > 230 for q in pixels)

colors = fx_pixels(img, r.right()-2, r)
check(white(colors) > 0, "active fx is white at the right of the video")
check(not any(q.red()>200 and q.green()>170 and q.blue()<90 for q in colors), "no yellow fx background")
# Scroll past both ends of the linked pair. The clip name and handles are off screen.
old_view = cv.offset, cv.pps
cv.offset, cv.pps = 2., cv.width()
ac = pr().clip(ac.id)
audio_row = next((y,h) for t,y,h in cv.rows() if t.id == ac.track_id)
ar = cv.clip_rect(ac, *audio_row)
cv.update()
pump()
img = cv.grab().toImage()
right = cv.width()-2
check(white(fx_pixels(img, right, r)) > 0, "video fx follows the visible right edge")
idle = fx_pixels(img, right, ar)
check(white(idle) == 0 and len({q.rgb() for q in idle}) > 1, "audio fx is faint before adding an effect")
from editor.sound import new_track_fx
ac.audio_fx.append(new_track_fx("delay","test_delay"))
cv.update()
pump()
check(white(fx_pixels(cv.grab().toImage(), right, ar)) > 0, "audio insert makes fx white")
ac.audio_fx.pop()
cv.offset, cv.pps = old_view
cv.update()
pump()

# --- 8. tool buttons under the timecode
snap = tp.btn_snap
y_tc = tp.tc.mapTo(tp, tp.tc.rect().center()).y()
y_snap = snap.mapTo(tp, snap.rect().center()).y()
x_snap = snap.mapTo(tp, snap.rect().topLeft()).x()
x_tc = tp.tc.mapTo(tp, tp.tc.rect().topLeft()).x()
check(y_snap > y_tc + 10 and abs(x_snap - x_tc) < 30, f"tool buttons under the timecode (tc y {y_tc}, buttons y {y_snap})")
tdock = w.docks["timeline"]
check(tp.seq_tabs.parent() is tdock._title_widget and tp.seq_tabs.isVisible() and not tdock._label.isVisible()
      and tp.seq_tabs.height() >= tp.seq_tabs.sizeHint().height(),
      "the sequence tabs are the Timeline panel's title (no second tab row)")
check(not tp.zoom.isVisible(), "no zoom slider row")
y_tracks = tp.track_sa.mapTo(tp, tp.track_sa.rect().topLeft()).y()
corner = tp.corner.geometry()
check(y_tracks <= 2 and corner.top() == 0 and corner.width() == tlm.HEADER_W and corner.height() < tlm.RULER_H
      and y_snap - tp.track_sa.mapTo(tp, tp.track_sa.rect().topLeft()).y() < tlm.RULER_H,
      f"timecode + buttons sit at the left end of the ruler band; ruler and tracks start at the top ({y_tracks})")

# --- 9. the Video/Audio line keeps its place across workspaces
bar.setValue(bar.maximum())
tp._remember_view()
anchor = tp._anchor
for ws in ("Color", "Effects", "Editing"):
    w.set_workspace(ws)
    pump(40)
pump(20)
tp_anchor = tp._anchor
tp._remember_view()
check(abs(tp._anchor - anchor) < 0.03 or bar.value() in (bar.minimum(), bar.maximum()),
      f"after switching workspaces the tracks stay where they were ({anchor:.2f} → {tp._anchor:.2f})")
check(tp_anchor == anchor, "workspace switches do not change the remembered place")
w.set_workspace("Editing")
pump(40)
tp.center_tracks()
pump()

# --- 9b. the bottom row (Project | Timeline) stays put when switching workspaces; Reset brings the preset back
Dk = w.docks
w.resizeDocks([Dk["program"], Dk["timeline"]], [w.height() - 330, 330], Qt.Orientation.Vertical)
w.resizeDocks([Dk["project"], Dk["timeline"]], [w.width() - 900, 900], Qt.Orientation.Horizontal)
pump(30)
geo = lambda: (Dk["timeline"].geometry().getRect(), Dk["project"].geometry().getRect()[0::2])
g0 = geo()
moved = []
for ws in ("Effects", "Audio", "Graphics", "Effects", "Editing"):
    w.set_workspace(ws)
    pump(30)
    g = geo()
    if any(abs(a - b) > 6 for r0, r1 in zip(g0, g) for a, b in zip(r0, r1)):     # a panel border at most
        moved.append((ws, g))
check(not moved, f"Project and Timeline keep their place across Editing / Effects / Audio / Graphics ({g0} → {moved})")
w.set_workspace("Color")
pump(30)
th = Dk["timeline"].height()
w.set_workspace("Editing")
pump(30)
check(abs(th - g0[0][3]) <= 3 and abs(Dk["timeline"].height() - g0[0][3]) <= 3,
      f"…and through Color the Timeline keeps its height ({g0[0][3]} → {th})")
w.set_workspace("Editing", reset=True)
pump(30)
check(abs(Dk["timeline"].height() - g0[0][3]) > 10, "Reset to Saved Layout brings the preset sizes back")

# --- 10. panels squeeze to their title strip; Tools grip pushes the Project panel
D = w.docks
V, H = Qt.Orientation.Vertical, Qt.Orientation.Horizontal
w.resizeDocks([D["program"], D["timeline"]], [10, 5000], V)
pump(30)
check(D["program"].height() <= 40, f"monitors can be dragged all the way up ({D['program'].height()} px left)")
w.resizeDocks([D["program"], D["timeline"]], [5000, 10], V)
pump(30)
check(D["timeline"].height() <= 40, f"timeline can be dragged all the way down ({D['timeline'].height()} px left)")
w.set_workspace("Editing", reset=True)
pump(40)
tp.set_tools_width(tlm.TOOLS_W[0])
pump()
grip = D["tools"].findChild(tlm._ToolsGrip)
pw0 = D["project"].width()
g = grip.mapToGlobal(grip.rect().center())
def gmouse(typ, gx):
    p = QPointF(grip.mapFromGlobal(g).x() + gx - g.x(), 5)
    QApplication.sendEvent(grip, QMouseEvent(typ, p, QPointF(gx, g.y()), Qt.MouseButton.LeftButton,
                                             Qt.MouseButton.LeftButton, NM))
gmouse(QEvent.Type.MouseButtonPress, g.x())
for i in range(1, 6):
    gmouse(QEvent.Type.MouseMove, g.x() - 30 * i)
    pump(5)
gmouse(QEvent.Type.MouseButtonRelease, g.x() - 150)
pump(20)
check(D["project"].width() < pw0 - 100, f"dragging the Tools edge past its minimum narrows the Project panel "
                                        f"({pw0} → {D['project'].width()})")
check(tp.tools_width == tlm.TOOLS_W[0], "Tools column stays at one icon")

# --- 11. an Adjustment Layer changes nothing by itself
pr().clips.clear()
s.structure()
adj = w.new_item("adjust")
check(adj.kind == "adjust" and not adj.lumetri and not adj.effects,
      f"new Adjustment Layer is empty (no color change) ({adj.lumetri})")

# --- 12. Direct transition edits on the timeline. Keep both clips anchored.
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QInputDialog
from editor.model import Project
from editor.render import transition_mods, visible_span
from editor.transition_editor import CutDiagram
from unittest.mock import patch

s.new_sequence()
s.import_files([sample])
first = s.place_media(sample, 0, None, 1, 4)
second = s.place_media(sample, 3, None, 2, 5)
a_id, b_id = [next(x.id for x in group if x.kind == "video") for group in (first, second)]
aud_id = next(x.id for x in second if x.kind == "audio")
vA, vB = pr().clip(a_id), pr().clip(b_id)
vB.trans_in = {"type": "cross", "dur": 1.0}
pr().clip(aud_id).audio_fade_in = 1.0
s.structure()
s.set_tool("select")
cv.pps, cv.offset = 90, 0
pump()
ed = cv.transitions
def block(cid):
    c = pr().clip(cid)
    ty, h = next((y, h) for tr, y, h in cv.rows() if tr.id == c.track_id)
    return ed.block(c, "in", ty, h)
def gesture(cid, edge, dx, release=True):
    r = block(cid)
    x = {"left": r.left()+1, "body": r.center().x(), "right": r.right()-1}[edge]
    y = r.center().y()
    drag(cv, [(x, y), (x + dx, y)], release=release)

check(visible_span(pr(), vA)[1] == 3.5 and visible_span(pr(), vB)[0] == 2.5,
      "old projects centre dissolves")
for scale in (3., 90.):
    cv.pps = scale
    cv.update()
    r = block(b_id)
    shot = cv.grab(r.toAlignedRect()).toImage()
    pixels = [shot.pixelColor(x, y) for x in range(shot.width()) for y in range(shot.height())]
    check(sum(px.red() > 220 and px.green() > 175 and px.blue() < 170 for px in pixels)
          > len(pixels) * .30, f"bright transition across the cut at {scale} pps")
cv.grab(r.toAlignedRect().adjusted(-120, -24, 120, 42)).save(os.path.join(out, "transition.png"))
click(cv, r.left()+10, r.center().y())
check(ed.current() is vB and not s.selected and w.effect_controls.head.text() == "Cross Dissolve",
      "click outgoing half selects incoming transition, not clips")
view = next(x for x in w.effect_controls.findChildren(CutDiagram) if x.isVisible())
QTest.mouseClick(view, Qt.MouseButton.LeftButton, pos=view.rect().center())
check(abs(s.playhead-3) <= 1/pr().fps, "A/B diagram seeks to edit point")
gesture(b_id, "body", 45)
check(visible_span(pr(), vB)[0] == 3 and visible_span(pr(), vA)[1] == 4
      and abs(transition_mods(pr(), vB, 3.25)[1].opacity - 0.25) < 1e-5,
      "Start at Cut changes actual render timing")
gesture(b_id, "left", -45)
check(abs(vB.trans_in["dur"] - 1.5) < 1e-6 and visible_span(pr(), vA)[1] == 4, "resize left keeps end")
gesture(b_id, "right", -45)
check(vB.trans_in["dur"] == 1 and visible_span(pr(), vB)[0] == 2.5, "resize right keeps start")
gesture(b_id, "body", -45)
check(visible_span(pr(), vA)[1] == 3 and visible_span(pr(), vB)[0] == 2, "End at Cut")
check((vA.start, vA.end, vB.start, vB.end) == (0, 3, 3, 6), "clip boundaries unchanged")
file = os.path.join(out, "aligned.hcproj")
pr().save(file)
saved = Project.load(file)
check(visible_span(saved, saved.clip(b_id))[0] == 2, "custom timing survives save/load")
gesture(b_id, "body", 24, release=False)
QTest.keyClick(cv, Qt.Key.Key_Escape)
check(visible_span(pr(), vB)[0] == 2, "Escape cancels transition drag")
with patch.object(QInputDialog, "getInt", return_value=(12, True)):
    r = block(b_id)
    mouse(cv, QEvent.Type.MouseButtonDblClick, r.center().x(), r.center().y())
check(abs(vB.trans_in["dur"] * pr().fps - 12) < 0.001, "double-click enters exact frame count")
QTest.keyClick(cv, Qt.Key.Key_Delete)
pump()
check(pr().clip(b_id) and not pr().clip(b_id).trans_in and pr().clip(a_id), "Delete removes transition alone")
s.undo()
pump()
check(abs(pr().clip(b_id).trans_in["dur"] * pr().fps - 12) < 0.001, "Undo restores transition")
gesture(aud_id, "right", -45)
check(pr().clip(aud_id).audio_fade_in == 0.5, "audio block edits actual fade")
ty, h = row("V1")
button = next(r for k, r, _ in cv._header_buttons(pr().track(pr().clip(b_id).track_id), ty, h) if k == "lock")
click(cv, button.center().x(), button.center().y(), Qt.KeyboardModifier.ShiftModifier)
check(all(t.locked for t in pr().tracks_of("video")) and not any(t.locked for t in pr().tracks_of("audio"))
      and not ed.hit(block(b_id).center()), "Shift+lock protects all video transitions only")


# Move a linked A/V pair into another clip, leaving the old position empty.
s.new_sequence()
s.import_files([sample])
left = s.place_media(sample, 0, None, 0, 4)
right = s.place_media(sample, 6, None, 0, 2)
s.structure()
s.select([])
cv.pps, cv.offset = 60, 0
pump()
ty, h = row("V1")
x, y = cv.x_of(7), ty+10
click(cv, x, y)
check(set(s.selected) == {c.id for c in right}, "click selects a linked pair")
click(cv, x, y, Qt.KeyboardModifier.ShiftModifier)
check(not s.selected, "Shift-click removes the pair from selection")
click(cv, x, y, Qt.KeyboardModifier.AltModifier)
check(len(s.selected) == 1 and s.primary().kind == "video", "Alt-click isolates video")
s.select([])
drag(cv, [(x,y),(cv.x_of(3),y)], release=False)
QTest.keyClick(cv, Qt.Key.Key_Escape)
check(all(c.start == 6 for c in right), "Escape restores both clips")
drag(cv, [(x,y),(cv.x_of(3),y)], Qt.KeyboardModifier.ControlModifier)
ends = [c for c in pr().clips if abs(c.start-4)<1e-6]
check(len(ends) == 2 and ends[0].link_id and ends[0].link_id == ends[1].link_id
      and all(c.start == 2 for c in right) and all(c.duration == 2 for c in left),
      "Ctrl-drag inserts the pair and keeps split media linked")
s.undo()
pump()
check(len(pr().clips) == 4 and all(pr().clip(c.id).start == 6 for c in right), "one undo restores the insert")

s.dirty = False
w.close()
print("FAILS:", len(fails))
for f in fails:
    print("  -", f)
sys.exit(1 if fails else 0)
