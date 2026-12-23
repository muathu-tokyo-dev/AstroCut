"""New Item (synthetic Project items) and timeline item editing.
- File > New / Project panel > New Item: Adjustment Layer, Bars and Tone, Black Video, Color Matte, Transparent
  Video, Universal Counting Leader — each asks for its settings (Video Settings; Color Matte: a color; leader:
  its setup) and lands in the Project panel, NOT the timeline; dragged / inserted into a sequence later.
- Rendering (bars, matte, black, transparent, leader count), generated sound (1 kHz tone at -20 dBFS, cue
  blips), editing an item updates every instance (all sequences), rename, remove rules, save / reopen.
- Timeline: trim a clip too narrow on screen for the old handles, stretch a synthetic clip past its default
  length, hover bracket, right-click menu (Edit Color…, Enable, Reveal in Project, Properties…), Properties.
argv: app_dir scratch_dir"""
import os, sys, wave
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = r"C:\Windows\Fonts"
app_dir, scratch = sys.argv[1], sys.argv[2]
out = os.path.join(scratch, "out")
os.makedirs(out, exist_ok=True)
os.environ["ASTROCUT_SETTINGS"] = os.path.join(out, "o2_settings.ini")
sys.path.insert(0, app_dir)
sys.stdout.reconfigure(encoding="utf-8")
import numpy as np
from PyQt6.QtCore import QMimeData, QPoint, QPointF, Qt
from PyQt6.QtGui import QAction, QContextMenuEvent, QDropEvent, QMouseEvent
from PyQt6.QtCore import QEvent
from PyQt6.QtWidgets import QApplication, QDialog, QMenu, QMessageBox
app = QApplication(sys.argv)
from editor.theme import apply_theme
apply_theme(app)
from editor import ffmpeg_utils as fu
from editor import synthetic as sy
from editor.mainwindow import MainWindow
from editor.model import Project
from editor.panels import new_item as ni
from editor.panels.project_panel import MEDIA_MIME, ROLE_PATH

fails = []
def check(c, m):
    print(("PASS " if c else "FAIL ") + m, flush=True)
    if not c:
        fails.append(m)
def pump(n=10):
    for _ in range(n):
        app.processEvents()
menus = []
QMenu.exec = lambda self, *a: menus.append(self)
def acts(menu, prefix=""):
    out_ = {}
    for a in menu.actions():
        if a.menu() is not None:
            out_.update(acts(a.menu(), prefix + a.text() + "/"))
        elif a.text():
            out_[prefix + a.text()] = a
    return out_

w = MainWindow()
w.resize(1600, 900)
w.show()
pump()
s = w.s
pr = lambda: s.project
pp = w.project_panel
dialogs = []
w._dialog_hook = lambda d: dialogs.append(d)

# ---------------------------------------------------------------- menus
fm = acts(w.menuBar().actions()[0].menu())
for t in sy.ORDER:
    check(f"New/{sy.type_name(t)}…" in fm, f"File > New > {sy.type_name(t)}…")
gm = acts(next(a.menu() for a in w.menuBar().actions() if a.text() == "&Graphics"))
check("Color Matte" not in gm and "Adjustment Layer" not in gm, "Graphics menu no longer drops them on the timeline")

# ---------------------------------------------------------------- dialogs (drawn on screen)
d = ni.SyntheticDialog(w, "adjust", "Adjustment Layer", 1920, 1080, 30)
d.show()
pump()
d.grab().save(os.path.join(out, "o2_adjust_dialog.png"))
check(d.windowTitle() == "Adjustment Layer" and d.values() == {"name": "Adjustment Layer", "width": 1920,
      "height": 1080, "fps": 30, "duration": 5.0}, f"Adjustment Layer dialog defaults ({d.values()})")
d.w.setValue(1281)
check(d.values()["width"] == 1280, "even frame size")
d.close()
d = ni.SyntheticDialog(w, "leader", "Universal Counting Leader", 1920, 1080, 25)
check(not d.dur.isEnabled() and d.values()["duration"] == 11.0, "leader: fixed 11 s")
L = ni.LeaderSetupDialog(w, None, 25)
L.show()
pump()
pm0 = L.preview.pixmap().toImage()
L.set_value("background", "#204080")
check(L.preview.pixmap().toImage() != pm0, "leader preview follows the colors")
L.checks["cue_all"].setChecked(True)
check(L.values()["cue_all"] and L.values()["background"] == "#204080", "leader setup values")
check([k for k, _ in sy.LEADER_FIELDS] == ["wipe", "background", "line", "target", "numeral"] and
      [x.text() for x in L.checks.values()] == ["Cue Blip on Out", "Cue Blip on 2", "Cue Blip at all Second Starts"],
      "leader setup fields")
L.grab().save(os.path.join(out, "o2_leader_setup.png"))
L.close()

# the full flow through the dialogs: settings -> color picker -> Project panel
orig_exec = ni.SyntheticDialog.exec
def fake_exec(self):
    self.name.setText("Sky Blue")
    self.dur.setValue(4.0)
    return 1
ni.SyntheticDialog.exec = fake_exec
orig_pick = ni.pick_color
ni.pick_color = lambda parent, start, title: "#3399ff"
n_clips = len(pr().clips)
fm["New/Color Matte…"].trigger()
pump()
ni.SyntheticDialog.exec = orig_exec
ni.pick_color = orig_pick
cm = next((x for x in pr().synthetics if x["name"] == "Sky Blue"), None)
check(cm is not None and cm["color"] == "#3399ff" and cm["duration"] == 4.0, f"Color Matte item made ({cm})")
check(len(pr().clips) == n_clips, "nothing added to the timeline")
items = {it.data(0, ROLE_PATH): it for it in pp._all_tree_items() if it.data(0, ROLE_PATH)}
key_cm = "syn:" + cm["id"]
check(key_cm in items and items[key_cm].text(1) == "Color Matte" and items[key_cm].text(2) == "00:00:04:00",
      "listed in the Project panel with type and duration")
check(items[key_cm].isSelected(), "the new item is selected")
# cancelled dialogs make nothing
ni.SyntheticDialog.exec = lambda self: 0
n_syn = len(pr().synthetics)
w.new_synthetic("black")
ni.SyntheticDialog.exec = orig_exec
check(len(pr().synthetics) == n_syn, "Cancel makes nothing")

# the rest without dialogs
it = {t: w.new_synthetic(t, values={}, color="#ff8800", leader={"cue_all": False, "cue_2": True}) for t in sy.ORDER}
check(len(pr().synthetics) == n_syn + 6, "every type made")
check(it["color"]["name"] == "Color Matte" and it["adjust"]["name"] == "Adjustment Layer", "default names")
c2 = w.new_synthetic("color", values={}, color="#00ff00")
check(c2["name"] == "Color Matte 2", "names stay unique")

# ---------------------------------------------------------------- into the timeline
cv = w.timeline
def drop(key, x_t, track_name, mods=Qt.KeyboardModifier.NoModifier):
    tr = next(t for t in pr().tracks if t.name == track_name)
    y = next(ty + h / 2 for t_, ty, h in cv.rows() if t_.id == tr.id)
    md = QMimeData()
    md.setData(MEDIA_MIME, key.encode("utf-8"))
    ev = QDropEvent(QPointF(cv.x_of(x_t), y), Qt.DropAction.CopyAction, md, Qt.MouseButton.LeftButton, mods)
    cv.dropEvent(ev)
    pump()
    return [pr().clip(i) for i in s.selected]
cv.zoom_fit()
made = drop("syn:" + it["bars"]["id"], 0.0, "V1")
kinds = sorted(c.kind for c in made)
check(kinds == ["audio", "bars"], f"Bars and Tone: picture + linked tone ({kinds})")
bars, tone = (next(c for c in made if c.kind == k) for k in ("bars", "audio"))
check(bars.link_id and bars.link_id == tone.link_id and tone.path == "syn:tone:1000:-20", "tone linked")
check(bars.syn_ref == it["bars"]["id"] and bars.name == "Bars and Tone" and abs(bars.duration - 5) < 1e-6,
      "clip refers to its item, named after it")
made = drop("syn:" + it["leader"]["id"], 5.0, "V1")
leader = next(c for c in made if c.kind == "leader")
lead_a = next(c for c in made if c.kind == "audio")
check(abs(leader.duration - 11) < 1e-6 and lead_a.path.startswith("syn:beeps:"), "leader 11 s with its blips")
made = drop(key_cm, 16.0, "V1")
cmc = made[0]
check(cmc.kind == "color" and cmc.fill == "#3399ff" and cmc.name == "Sky Blue", "Color Matte clip")
made = drop("syn:" + it["black"]["id"], 22.0, "V1")
blk = made[0]
made = drop("syn:" + it["transparent"]["id"], 0.0, "V2")
trn = made[0]
s.add_track("video")
s.structure()
pump()
made = drop("syn:" + it["adjust"]["id"], 16.0, "V3")
adj = made[0]
check(trn.kind == "color" and trn.fill == sy.TRANSPARENT and adj.kind == "adjust", "transparent / adjustment clips")

# rendering
def px(t, x=0.5, y=0.3):
    _, arr = w.renderer.render(pr(), t, 320, 180)
    return arr[int(y * 179), int(x * 319)][:3].astype(int)       # BGR
p = px(1.0, 0.07, 0.3)
check(abs(p[2] - 191) < 6 and abs(p[1] - 191) < 6 and abs(p[0] - 191) < 6, f"bars: 75 % gray first bar ({p})")
p = px(1.0, 0.93, 0.3)
check(p[0] > 170 and p[1] < 20 and p[2] < 20, f"bars: blue last bar ({p})")
p = px(1.0, 0.07, 0.3)       # transparent clip on V2 above the bars changes nothing
check(abs(p[2] - 191) < 6, "transparent video shows what is below")
p = px(17.0, 0.5, 0.5)
check(p[0] > 200 and 130 < p[1] < 175 and p[2] < 70, f"Color Matte color ({p})")
p = px(23.0)
check(p.max() < 5, f"Black Video is black ({p})")
bg = np.array([0x30, 0x30, 0x30])
p = px(5.0 + 1.0, 0.1, 0.1)
check(np.abs(p - bg).max() < 6, f"leader before the count: background ({p})")
_, a1 = w.renderer.render(pr(), 5.0 + 4.2, 320, 180)
_, a2 = w.renderer.render(pr(), 5.0 + 5.2, 320, 180)
check(not np.array_equal(a1, a2), "leader: the numeral changes every second")
p = px(5.0 + 10.0)
check(p.max() < 5, f"leader: black after the 2-pop ({p})")

# generated sound: a 1 kHz tone at -20 dBFS, blips at 2 (9 s into the leader)
wav = os.path.join(out, "o2_mix.wav")
r = fu.run(fu.build_audio_mix_command(pr(), wav, out))
check(r.returncode == 0, "audio mix renders " + (r.stderr[-200:] if r.returncode else ""))
with wave.open(wav) as f:
    sr = f.getframerate()
    raw = f.readframes(f.getnframes())
    width = f.getsampwidth()
a = np.frombuffer(raw, np.int16 if width == 2 else np.int32).astype(np.float64).reshape(-1, 2)[:, 0]
a /= 32768.0 if width == 2 else 2 ** 31
seg = a[int(1.0 * sr):int(3.0 * sr)]
peak_db = 20 * np.log10(np.abs(seg).max() + 1e-12)
spec = np.abs(np.fft.rfft(seg * np.hanning(len(seg))))
f0 = np.argmax(spec) * sr / len(seg)
check(abs(peak_db + 20) < 0.5 and abs(f0 - 1000) < 3, f"tone: {f0:.0f} Hz at {peak_db:.2f} dBFS")
ls = pr().clip(leader.id).start
env = np.abs(a[int(ls * sr):int((ls + 11.0) * sr)])
hot = np.nonzero(env > 0.02)[0] / sr
check(len(hot) and abs(hot[0] - 9.0) < 0.01 and hot[-1] - hot[0] < 0.05, f"leader: one 2-pop at 9 s ({hot[:1]})")

# ---------------------------------------------------------------- editing an item updates every instance
orig_seq = pr().seq_id
sid2 = s.new_sequence("Second")
pump()
drop(key_cm, 0.0, "V1")
other = s.project.clips[0]
s.switch_sequence(orig_seq)
pump()
check(w.edit_synthetic(cm["id"], color="#ff0000"), "Edit Color")
check(pr().clip(cmc.id).fill == "#ff0000", "instance in the open sequence follows")
closed = [c for c in pr().packed[sid2]["clips"] if c.get("syn_ref") == cm["id"]]
check(closed and closed[0]["fill"] == "#ff0000", "instance in a closed sequence follows")
s.undo()
check(pr().clip(cmc.id).fill == "#3399ff" and pr().synthetic(cm["id"])["color"] == "#3399ff", "undo")
s.redo()
w.edit_synthetic(it["leader"]["id"], leader={"cue_out": True, "cue_2": False, "numeral": "#ffff00"})
lc = pr().clip(leader.id)
check(lc.synth["numeral"] == "#ffff00" and pr().clip(lead_a.id).path.split(":")[3] == "100",
      f"leader setup follows ({pr().clip(lead_a.id).path})")
# double-click a Color Matte clip in the timeline: the color picker
picked = []
ni.pick_color = lambda parent, start, title: (picked.append(start), "#00ffff")[1]
w._clip_dbl(cmc.id)
ni.pick_color = orig_pick
check(picked == ["#ff0000"] and pr().clip(cmc.id).fill == "#00ffff", "double-click a matte: color picker")
# rename in the Project panel: clips follow
items = {i.data(0, ROLE_PATH): i for i in pp._all_tree_items() if i.data(0, ROLE_PATH)}
items[key_cm].setText(0, "Sunset")
pump()
check(pr().synthetic(cm["id"])["name"] == "Sunset" and pr().clip(cmc.id).name == "Sunset", "rename follows")
# remove: refused while used, allowed when not
pp.rebuild()
asked = []
orig_info = QMessageBox.information
QMessageBox.information = lambda *a, **k: asked.append(a[2])
pp.select_key(key_cm)
pp.remove_selected()
check(pr().synthetic(cm["id"]) is not None and asked, "a used item is not removed")
pp.select_key("syn:" + c2["id"])
pp.remove_selected()
QMessageBox.information = orig_info
check(pr().synthetic(c2["id"]) is None, "an unused item is removed")
# insert at playhead from the Project panel
s.set_playhead(40.0)
w.insert_paths(["syn:" + it["black"]["id"]], "overwrite")
check(any(c.syn_ref == it["black"]["id"] and abs(c.start - 40) < 1e-6 for c in pr().clips), "Insert / Overwrite at Playhead")

# ---------------------------------------------------------------- timeline: trim, menu, Properties
# A short timeline now stops at the full rail. Extend the test sequence
# so Ctrl-wheel and the rail can both reach the narrow 8.8 px matte.
s.set_playhead(600.)
w.insert_paths(["syn:" + it["black"]["id"]], "overwrite")
s.set_playhead(40.)
cv.set_zoom(2.2)
check(abs(cv.pps - 2.2) < 1e-6, "narrow trim setup reached 2.2 pixels per second")
cv.offset = 0.0
pump()
c = pr().clip(cmc.id)
tr_y = next((ty, h) for t_, ty, h in cv.rows() if t_.id == c.track_id)
r = cv.clip_rect(c, *tr_y)
check(r.width() < 2.5 * 7, f"clip is narrow on screen ({r.width():.1f} px)")
check(cv._edge_at(c, r, QPointF(r.right() - 1, r.center().y())) == "r" and
      cv._edge_at(c, r, QPointF(r.left() + 1, r.center().y())) == "l", "narrow clip still has trim handles")
def mouse(kind, x, y, btn=Qt.MouseButton.LeftButton):
    btns = Qt.MouseButton.NoButton if kind == QEvent.Type.MouseButtonRelease else btn
    if kind == QEvent.Type.MouseMove and btn == Qt.MouseButton.NoButton:
        btns = Qt.MouseButton.NoButton
    QApplication.sendEvent(cv, QMouseEvent(kind, QPointF(x, y), QPointF(cv.mapToGlobal(QPoint(int(x), int(y)))),
                                           btn if kind != QEvent.Type.MouseMove else Qt.MouseButton.NoButton,
                                           btns, Qt.KeyboardModifier.NoModifier))
x0, y0 = r.right() - 1, r.center().y()
d0 = c.duration
mouse(QEvent.Type.MouseMove, x0, y0, Qt.MouseButton.NoButton)
check(cv._hover_edge == (c.id, "r"), "hovering the Out edge shows the trim bracket")
img = cv.grab()
mouse(QEvent.Type.MouseButtonPress, x0, y0)
mouse(QEvent.Type.MouseMove, x0 + 40, y0)
mouse(QEvent.Type.MouseButtonRelease, x0 + 40, y0)
pump()
c = pr().clip(cmc.id)
check(abs(c.end - 22.0) < 1e-6 and abs(c.start - 16.0) < 1e-6,
      f"dragging the Out edge lengthens it up to the next clip ({d0:.2f} -> {c.duration:.2f})")
s.undo()
cv.set_zoom(60)
cv.offset = 10.0          # the matte (16 s – 20 s) and the black clip (22 s – 27 s) on screen
cv.update()
pump()
# stretch past the item's default length: any length (the black clip has room up to 40 s)
b = pr().clip(blk.id)
r = cv.clip_rect(b, *next((ty, h) for t_, ty, h in cv.rows() if t_.id == b.track_id))
s.select([])
before = b.duration
x0 = r.right() - 2
mouse(QEvent.Type.MouseButtonPress, x0, y0)
mouse(QEvent.Type.MouseMove, x0 + 600, y0)
mouse(QEvent.Type.MouseButtonRelease, x0 + 600, y0)
b = pr().clip(blk.id)
check(b.duration > before + 9, f"synthetic clips stretch past their default length ({before:.2f} -> {b.duration:.2f})")
s.undo()
# shorten from the In edge
c = pr().clip(cmc.id)
r = cv.clip_rect(c, *next((ty, h) for t_, ty, h in cv.rows() if t_.id == c.track_id))
before = (c.start, c.duration)
mouse(QEvent.Type.MouseButtonPress, r.left() + 2, y0)
mouse(QEvent.Type.MouseMove, r.left() + 62, y0)
mouse(QEvent.Type.MouseButtonRelease, r.left() + 62, y0)
c = pr().clip(cmc.id)
check(c.start > before[0] + 0.5 and abs(c.end - sum(before)) < 1e-6, "dragging the In edge shortens it")

# right-click menu
menus.clear()
r = cv.clip_rect(c, *next((ty, h) for t_, ty, h in cv.rows() if t_.id == c.track_id))
QApplication.sendEvent(cv, QContextMenuEvent(QContextMenuEvent.Reason.Mouse, r.center().toPoint(),
                                             cv.mapToGlobal(r.center().toPoint())))
m = acts(menus[-1])
names = [a.text() for a in menus[-1].actions() if a.text()]
check(names[0] == "Edit Color…", f"matte menu starts with Edit Color… ({names[:3]})")
check({"Enable", "Speed / Duration… (Ctrl+R)", "Reveal in Project", "Properties…", "Rename…"} <= set(m),
      "menu: Enable, Speed / Duration, Reveal in Project, Rename, Properties")
check(m["Enable"].isCheckable() and m["Enable"].isChecked(), "Enable is checked")
m["Enable"].trigger()
check(not pr().clip(cmc.id).enabled, "unchecking Enable disables the clip")
s.undo()
pp.tree.clearSelection()
m["Reveal in Project"].trigger()
pump()
sel = [i.data(0, ROLE_PATH) for i in pp.tree.selectedItems()]
check(sel == [key_cm], f"Reveal in Project selects its item ({sel})")
dialogs.clear()
m["Properties…"].trigger()
rows = dict(dialogs[-1].rows) if dialogs else {}
check(rows.get("Type") == "Color Matte" and rows.get("Color") == "#00ffff" and "Duration" in rows
      and rows.get("Clip Name") == "Sunset", f"clip Properties ({rows})")
dialogs[-1].show()
pump()
dialogs[-1].grab().save(os.path.join(out, "o2_properties.png"))
dialogs[-1].close()
# leader: its setup in the menu; a media clip: Reveal in Explorer + file facts
menus.clear()
lc = pr().clip(leader.id)
r = cv.clip_rect(lc, *next((ty, h) for t_, ty, h in cv.rows() if t_.id == lc.track_id))
QApplication.sendEvent(cv, QContextMenuEvent(QContextMenuEvent.Reason.Mouse, r.center().toPoint(),
                                             cv.mapToGlobal(r.center().toPoint())))
check([a.text() for a in menus[-1].actions()][0] == "Counting Leader Setup…", "leader menu: setup first")
src = os.path.join(scratch, "sample.mp4")
s.set_playhead(60.0)
w.insert_paths([src], "overwrite")
vc = next(c for c in pr().clips if c.path == src and c.kind == "video")
dialogs.clear()
w.show_properties(clip_id=vc.id)
rows = dict(dialogs[-1].rows)
check(rows.get("Type") == "Movie" and rows.get("File Path") == vc.path and "Source Frame Size" in rows
      and "File Size" in rows, f"video clip Properties ({sorted(rows)})")
dialogs.clear()
w.show_properties(vc.path)
rows = dict(dialogs[-1].rows)
check(rows.get("Image Size") == "1280 x 720" and rows.get("Frame Rate") == "30.00", "Project item Properties")
dialogs.clear()
w.show_properties("syn:" + it["leader"]["id"])
rows = dict(dialogs[-1].rows)
check(rows.get("Numeral Color") == "#ffff00" and rows.get("Cue Blip on Out") == "on", "leader item Properties")
pp.select_key("syn:" + it["bars"]["id"])
pp._no_exec_menu = True
pp.sender = lambda: pp.tree
pp._menu(QPoint(5, 5))
pm_ = acts(pp._last_menu)
check("Properties…" in pm_ and "Create Proxies" not in pm_ and "Reveal in Explorer" not in pm_,
      "Project menu of a synthetic item: Properties, no file actions")

# ---------------------------------------------------------------- save / reopen
proj = os.path.join(out, "o2.hcproj")
s.path = proj
w.save_project()
s.dirty = False
w.open_project(proj, confirm=False)
pump()
check(len(pr().synthetics) == n_syn + 6 and pr().synthetic(cm["id"])["name"] == "Sunset", "items saved")
c = pr().clip(cmc.id)
check(c is not None and c.syn_ref == cm["id"] and c.fill == "#00ffff", "clips keep their item")
_, arr = w.renderer.render(pr(), 1.0, 320, 180)
check(abs(int(arr[50, 20][2]) - 191) < 6, "bars render after reopening")
check(not s.offline, "generated sound is never offline")
w.grab().save(os.path.join(out, "o2_window.png"))

s.dirty = False
w.close()
pump()
print("FAILS:", len(fails))
for f in fails:
    print("  -", f)
sys.exit(1 if fails else 0)
