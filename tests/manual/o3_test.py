"""User fixes of 17/12 (second round): Color Matte follows Motion; a moved clip overwrites what it lands on;
Linked Selection on / off for select, razor and trim (kept in settings); Project panel menu order (View first,
Properties last) and the Browse folder button; speed: stacked videos (parallel decode, one decoder per stacked
clip of the same file, layers hidden under a full-frame layer are skipped) and a light undo (decoders and the
timeline view kept, a change still pending in the history timer is undone alone).
argv: app_dir scratch_dir"""
import os, sys, time
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = r"C:\Windows\Fonts"
app_dir, scratch = sys.argv[1], sys.argv[2]
out = os.path.join(scratch, "out")
os.makedirs(out, exist_ok=True)
os.environ["ASTROCUT_SETTINGS"] = os.path.join(out, "o3_settings.ini")
sys.path.insert(0, app_dir)
sys.stdout.reconfigure(encoding="utf-8")
from PyQt6.QtCore import QPoint, Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication, QMenu, QTabBar
app = QApplication(sys.argv)
from editor import theme
from editor.theme import apply_theme
apply_theme(app)
from editor import recent
from editor.mainwindow import MainWindow
from editor.render import Renderer
from editor.panels.project_panel import ROLE_PATH

fails = []
def check(c, m):
    print(("PASS " if c else "FAIL ") + m, flush=True)
    if not c:
        fails.append(m)
def pump(n=10):
    for _ in range(n):
        app.processEvents()
QMenu.exec = lambda self, *a: None
src = os.path.join(scratch, "sample.mp4")

w = MainWindow()
w.resize(1600, 900)
w.show()
pump()
for clock, size in ((w.source.tc, 14), (w.program.tc, 14), (w.timeline_panel.tc, 18)):
    check(clock.font().pixelSize() == size and clock.palette().windowText().color().name() == theme.ACCENT_2,
          f"timecode style applied after QSS asset URLs ({size}px)")
check('url("' in app.styleSheet(), "quoted icon paths for special characters in TEMP")
s = w.s
pr = lambda: s.project
cv = w.timeline
def fresh():
    s.dirty = False
    s.reset(type(pr())(), None)
    pump()
def rect(c):
    for tr, ty, h in cv.rows():
        if tr.id == c.track_id:
            return cv.clip_rect(c, ty, h)
def show(c_id):
    return sorted((c.kind, pr().track(c.track_id).name, round(c.start, 2), round(c.duration, 2)) for c in pr().clips)

# ---------------------------------------------------------------- Color Matte follows Motion
fresh()
it = w.new_synthetic("color", values={}, color="#ff8800")
cm = s.place_synthetic(it["id"], 0.0)[0]
s.structure()
_, arr = w.renderer.render(pr(), 1.0, 320, 180)
check(tuple(arr[5, 5][:3]) == (0, 136, 255), "matte fills the frame")
cm.scale = 0.5
cm.pos_x = 0.25
_, arr = w.renderer.render(pr(), 1.0, 320, 180)
check(tuple(arr[5, 5][:3]) == (0, 0, 0) and tuple(arr[90, 80][:3]) == (0, 136, 255) and tuple(arr[90, 250][:3]) == (0, 0, 0),
      "Scale / Position move the matte")
cm.scale, cm.pos_x = 1.0, 0.5
cm.keyframes = {"opacity": [[0.0, 0.0], [2.0, 1.0]]}
_, arr = w.renderer.render(pr(), 1.0, 320, 180)
check(80 < arr[90, 160][2] < 180, f"opacity keyframes too ({arr[90, 160][:3]})")

# Ctrl-click and marquee selections share the same Effect Controls targets.
from editor.effects import new_effect
from editor.model import new_id
fresh()
s.place_media(src, 0.0)
s.structure()
s.razor(4.0)
cv.zoom_fit()
pump()
pair = sorted((c for c in pr().clips if c.kind == "video"), key=lambda c: c.start)
for clip in pair:
    clip.effects = [new_effect("gaussian_blur", new_id()) for _ in range(2)]
    clip.keyframes["fx:" + clip.effects[1]["id"] + ":blurriness"] = [[0., 25., "linear"]]
s.commit()
s.select([pair[0].id])
for count in (2, 1, 2):
    QTest.mouseClick(cv, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.ControlModifier,
                     rect(pair[1]).center().toPoint())
    pump()
    check([c.id for c in s.selected_clips() if c.kind == "video"] == [c.id for c in pair[:count]],
          f"Ctrl-click retains {count} video(s)")
ec = w.effect_controls
ec.rows["scale"][0].setValue(125)
s.commit()
check(all(c.scale == 1.25 for c in pair), "Scale applies to both selected videos")
first_ids = [c.effects[0]["id"] for c in pair]
ec.fx_remove(pair[1].effects[1]["id"])
check([e["id"] for c in pair for e in c.effects] == first_ids and
      all(not any(k.startswith("fx:") for k in c.keyframes) for c in pair),
      "remove only the matching second Blur and its keys on both videos")
s.undo()
check(all(len(pr().clip(c.id).effects) == 2 and pr().clip(c.id).scale == 1.25 for c in pair),
      "one Undo restores both effects without reverting Scale")
s.redo()
check(all(len(pr().clip(c.id).effects) == 1 for c in pair), "one Redo removes both effects")

# ---------------------------------------------------------------- a moved clip overwrites
fresh()
s.place_media(src, 0.0)
s.structure()
s.razor(4.0)
cv.zoom_fit()
pump()
right = next(c for c in pr().clips if c.kind == "video" and c.start > 3)
r = rect(right)
p0 = QPoint(int(r.center().x()), int(r.center().y()))
dx = int(-1.0 * cv.pps)
QTest.mousePress(cv, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, p0)
for k in (0.3, 0.7, 1.0):
    QTest.mouseMove(cv, p0 + QPoint(int(dx * k), 0))
QTest.mouseRelease(cv, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, p0 + QPoint(dx, 0))
vs = sorted((round(c.start, 2), round(c.end, 2), pr().track(c.track_id).name) for c in pr().clips if c.kind == "video")
au = sorted((round(c.start, 2), round(c.end, 2), pr().track(c.track_id).name) for c in pr().clips if c.kind == "audio")
check(len(vs) == 2 and vs[0][1] == vs[1][0] and vs[1][0] < 3.5 and {v[2] for v in vs} == {"V1"},
      f"moved left onto its neighbour: overwrites it, stays on V1 ({vs})")
check(len(au) == 2 and au[0][1] == au[1][0] and {a[2] for a in au} == {"A1"}, f"linked audio too, stays on A1 ({au})")
s.undo()
check(sorted(round(c.start, 2) for c in pr().clips if c.kind == "video") == [0.0, 4.0], "undo")

# ---------------------------------------------------------------- Linked Selection
fresh()
s.place_media(src, 0.0)
s.structure()
cv.zoom_fit()
pump()
check(w.timeline_panel.btn_link.isChecked() and w.link_action.isChecked() and s.linked_selection, "on by default")
v = next(c for c in pr().clips if c.kind == "video")
r = rect(v)
QTest.mouseClick(cv, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, r.center().toPoint())
check(len(s.selected) == 2, "on: clicking the video selects its audio too")
w.timeline_panel.btn_link.click()
check(not s.linked_selection and not w.link_action.isChecked(), "button turns it off (menu follows)")
check(str(recent.settings().value("linked_selection")).lower() in ("false", "0"), "kept in settings")
s.select([])
QTest.mouseClick(cv, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, r.center().toPoint())
check(s.selected == [v.id], "off: only the video is selected")
s.set_tool("razor")
QTest.mouseClick(cv, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                 QPoint(int(cv.x_of(3.0)), int(r.center().y())))
s.set_tool("select")
nv = sum(1 for c in pr().clips if c.kind == "video")
na = sum(1 for c in pr().clips if c.kind == "audio")
check(nv == 2 and na == 1, f"off: the razor cuts only the video ({nv} video, {na} audio)")
s.undo()
v = next(c for c in pr().clips if c.kind == "video")
a = next(c for c in pr().clips if c.kind == "audio")
r = rect(v)
p0 = QPoint(int(r.right() - 2), int(r.center().y()))
assert not cv.fade_handle_at(p0.toPointF()) and cv._edge_at(v, r, p0) == "r"
QTest.mousePress(cv, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, p0)
QTest.mouseMove(cv, p0 + QPoint(-int(2 * cv.pps), 0))
QTest.mouseRelease(cv, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, p0 + QPoint(-int(2 * cv.pps), 0))
check(pr().clip(v.id).duration < 7 and abs(pr().clip(a.id).duration - 8) < 1e-6, "off: trimming the video leaves the audio")
s.undo()
w.link_action.trigger()
check(s.linked_selection and w.timeline_panel.btn_link.isChecked(), "menu turns it back on (button follows)")
s.set_tool("razor")
point = QPoint(int(cv.x_of(3.0)), int(r.center().y()))
cv._update_cursor(point.toPointF())
check(cv._razor_guide == (point.x(), {v.track_id, a.track_id}), "razor shows both linked cuts")
blade = cv.cursor().pixmap().toImage()
# A sticky ruler must not shift the preview down by the scroll offset.
scroll = w.timeline_panel.track_sa.verticalScrollBar()
old_scroll = scroll.value()
scroll.setValue(min(scroll.maximum(), 18))
pump()
cv._update_cursor(point.toPointF())
image = cv.grab().toImage()
scale = image.devicePixelRatio()
def has_guide(y):
    return any(image.pixelColor(x, int(y * scale)).name() == "#268dff"
               for x in range(round(point.x() * scale)-1, round(point.x() * scale)+3))
check(has_guide(rect(v).top()+3) and has_guide(rect(a).center().y())
      and not has_guide(rect(a).bottom()+3), "razor pixels align with the linked pair after scrolling")
scroll.setValue(old_scroll)
pump()
cv._update_cursor(point.toPointF(), Qt.KeyboardModifier.AltModifier)
check(cv._razor_guide == (point.x(), {v.track_id}), "Alt previews only the clicked side")
empty = QPoint(point.x(), round(cv.mix_y() + 8))
cv._update_cursor(empty.toPointF())
check(not cv._razor_guide and cv.cursor().pixmap().toImage() != blade, "empty space shows a blocked blade")
cv._update_cursor(r.topLeft())
check(not cv._razor_guide and not blade.isNull() and cv.cursor().pixmap().toImage() != blade,
      "snapped edge has a blocked blade and no cut guide")
QTest.mouseClick(cv, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier, point)
s.set_tool("select")
check(not cv._razor_guide, "guide clears after cut")
check(sum(1 for c in pr().clips if c.kind == "audio") == 2, "on: the razor cuts video and audio")
QTest.mouseClick(cv, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.AltModifier,
                 QPoint(int(cv.x_of(1.0)), int(r.center().y())))
check(len(s.selected) == 1, "on + Alt: one side only")

# Linked expansion and Add Edit can both supply clips on a locked track.
from copy import deepcopy
from PyQt6.QtGui import QAction
add_edit = next(action for action in w.findChildren(QAction) if action.text() == "Add Edit")
for locked_kind in ("audio", "video"):
    for command in ("razor", "menu", "shortcut", "only locked"):
        fresh()
        s.place_media(src, 0.0)
        locked = next(c for c in pr().clips if c.kind == locked_kind)
        other = next(c for c in pr().clips if c.kind != locked_kind)
        pr().track(locked.track_id).locked = True
        s.structure()
        cv.zoom_fit()
        s.set_playhead(3.0)
        cv.setFocus()
        pump()
        before = deepcopy(pr().clips)
        index = s.history.index
        if command == "razor":
            s.set_tool("razor")
            cv._update_cursor(rect(locked).center())
            check(not cv._razor_guide, "locked track blocks the razor guide")
            cv._update_cursor(rect(other).center())
            check(cv._razor_guide and cv._razor_guide[1] == {other.track_id}, "linked locked side excluded")
            QTest.mouseClick(cv, Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                             QPoint(round(cv.x_of(3.0)), round(rect(other).center().y())))
            s.set_tool("select")
        elif command == "only locked":
            s.select([locked.id], linked=False)
            add_edit.trigger()
            check(pr().clips == before and s.history.index == index, "locked selection never falls back to targets")
            continue
        else:
            s.select([other.id])
            if command == "shortcut":
                QTest.keyClick(cv, Qt.Key.Key_K, Qt.KeyboardModifier.ControlModifier)
            else:
                add_edit.trigger()
        after = deepcopy(pr().clips)
        right = [c for c in after if c.start > 0]
        check(len(after) == 3 and len(right) == 1 and right[0].track_id == other.track_id
              and right[0].link_id != locked.link_id and other.link_id == locked.link_id
              and pr().clip(locked.id) == next(c for c in before if c.id == locked.id)
              and s.history.index == index + 1, f"{command} respects locked {locked_kind}")
        s.undo()
        check(pr().clips == before, "one undo restores the pair")
        s.redo()
        check(pr().clips == after, "redo keeps the lock boundary")

# ---------------------------------------------------------------- Project panel menu, Browse button
pp = w.project_panel
s.import_files([src])
pp.set_view(1)          # List
pp.rebuild()
pp.select_key(next(k for k in pr().media))
pp._no_exec_menu = True
pp.sender = lambda: pp.tree
pp._menu(QPoint(5, 5))
names = [a_.text() for a_ in pp._last_menu.actions() if a_.text()]
check(names[0] == "View" and names[-1] == "Properties…", f"View first, Properties last ({names[0]} … {names[-1]})")
check(names.index("Open in Source Monitor") < names.index("Insert at Playhead") < names.index("Rename (F2)")
      < names.index("New Item") < names.index("Clear (Delete)") < names.index("Properties…"),
      f"open, place, organise, new, remove, properties ({names})")
pp.tree.clearSelection()
pp._menu(QPoint(5, 400))
names = [a_.text() for a_ in pp._last_menu.actions() if a_.text()]
check(names[0] == "View" and "Properties…" not in names, f"empty area: View first ({names})")
check(pp.browse.isVisible() and pp.browse.parent() is pp.search.parent(), "folder button next to the search box")
asked = []
w.import_dialog = lambda: asked.append(1)
pp.importRequested.disconnect()
pp.importRequested.connect(w.import_dialog)
pp.browse.click()
check(asked == [1], "folder button opens Import (File Explorer)")
recent.settings().setValue("media_dir", os.path.dirname(src))
check(os.path.normcase(pp.last_folder()) == os.path.normcase(os.path.dirname(src)), "at the folder used last time")
recent.settings().setValue("media_dir", os.path.join(scratch, "no such folder"))
check(os.path.isdir(pp.last_folder()), "a folder that is gone: a sensible fallback")

# ---------------------------------------------------------------- stacked video speed
fresh()
if len(pr().tracks_of("video")) < 3:
    s.add_track("video")
vids = list(reversed([t for t in pr().tracks if t.kind == "video"]))
for i, tr in enumerate(vids):
    s.place_media(src, 0.0, None, in_point=i * 1.0, out_point=i * 1.0 + 5, vtrack=tr.id, audio=False)
s.structure()
R = Renderer()
for c in pr().clips:
    if c.track_id != vids[0].id:
        c.scale = 0.4
R.render(pr(), 0.5, 640, 360)
check(R.stats == {"layers": 3, "decoded": 3}, f"picture-in-picture: all three decoded ({R.stats})")
keys = sorted(R.readers)
check(len(keys) == 3 and sum(1 for k in keys if "#" in k) == 2, f"one decoder per stacked clip of a file ({keys})")
t0 = time.perf_counter()
for i in range(30):
    R.render(pr(), 0.5 + i / 30, 640, 360)
ms = (time.perf_counter() - t0) / 30 * 1000
check(ms < 120, f"stacked playback is fast enough ({ms:.1f} ms/frame)")
for c in pr().clips:
    c.scale = 1.0
R.render(pr(), 1.0, 640, 360)
check(R.stats == {"layers": 1, "decoded": 1}, f"full-frame top layer: the ones under it are skipped ({R.stats})")
top = next(c for c in pr().clips if c.track_id == vids[-1].id)
top.opacity = 0.5
R.render(pr(), 1.0, 640, 360)
check(R.stats["layers"] == 2, f"a half-transparent top layer shows the one under it ({R.stats})")
top.opacity = 1.0
top.pos_x = 0.6
R.render(pr(), 1.0, 640, 360)
check(R.stats["layers"] == 2, "a moved top layer does not hide the others")
top.pos_x = 0.5
R._blit = lambda *a_: False             # compare painted pictures (the OpenCV blit resizes a bit differently)
_, a1 = R.render(pr(), 1.0, 640, 360)
a1 = a1.copy()
del R._blit
R2 = Renderer()
R2._covers = lambda *a_: False          # same picture without the skipping
_, a2 = R2.render(pr(), 1.0, 640, 360)
check((abs(a1.astype(int) - a2.astype(int)).max()) <= 1, "skipping hidden layers does not change the picture")

# ---------------------------------------------------------------- light undo
fresh()
s.place_media(src, 0.0)
s.structure()
pump()
w.render_program()
c = next(c for c in pr().clips if c.kind == "video")
readers = dict(w.renderer.readers)
cv.set_zoom(123.0)
pps = cv.pps
c.scale = 0.7
s.commit()
c.scale = 0.9
s.live()               # still pending in the history timer
s.undo()
pump(20)
check(abs(pr().clip(c.id).scale - 0.7) < 1e-9, f"undo right after a change undoes only it ({pr().clip(c.id).scale})")
check(readers and all(w.renderer.readers.get(k) is r_ for k, r_ in readers.items()), "decoders stay open")
check(abs(cv.pps - pps) < 1e-9, "timeline zoom unchanged")
s.redo()
check(abs(pr().clip(c.id).scale - 0.9) < 1e-9, "redo")
t0 = time.perf_counter()
s.undo()
pump(5)
ms = (time.perf_counter() - t0) * 1000
check(ms < 500, f"undo is quick ({ms:.0f} ms)")
s.dirty = False
fresh()
check(not w.renderer.readers, "opening another project still closes the decoders")

# ---------------------------------------------------------------- UI like Premiere
from editor.panels.project_panel import COLUMNS
bar = w._ws_layout
check(w.home_button.isVisible() and bar.indexOf(w.home_button) == 0, "Home button at the left of the top bar")
backs = []
w.backToStart.connect(lambda: backs.append(1))
s.dirty = False
w.home_button.click()
check(backs == [1], "Home goes back to the start screen")
w.show()
pump()
w.set_workspace("Color")
check(bar.indexOf(w.ws_menu_button) == bar.indexOf(w.ws_buttons["Color"]) + 1, "≡ sits next to the open workspace")
m = QMenu()
w._fill_ws_menu(m)
acts = [a_ for a_ in m.actions() if a_.text()]
check([a_.text() for a_ in acts if a_.isChecked()] == ["Color"] and "Reset to Saved Layout" in [a_.text() for a_ in acts],
      "workspace menu: switch, reset, panels")
w.set_workspace("Editing")
pump()
fresh()
s.import_files([src])
pump()
D = w.docks
check(D["project"].windowTitle() == "Project: Untitled" and D["program"].windowTitle() == f"Program: {pr().seq_name}"
      and D["source"].windowTitle() == "Source: (no clips)", "panel titles say what they show")
w.open_in_source(src)
pump()
check(D["source"].windowTitle() == "Source: sample.mp4" and D["source"]._label.text() == "Source: sample.mp4",
      "Source title follows the clip")
check(D["effects"].windowTitle() == "Effects", "other panels keep their names")
tb = next((b for b in w.findChildren(QTabBar) if any(b.tabText(i) == "Source: sample.mp4" for i in range(b.count()))), None)
check(tb is not None and w.dock_at(tb.mapToGlobal(tb.tabRect(
    next(i for i in range(tb.count()) if tb.tabText(i) == "Source: sample.mp4")).center())) is D["source"],
      "tabs show it, and the panel under a tab is still found")
pp.rebuild()
pp.set_view(1)
check(pp.proj_name.text() == "Untitled.hcproj", "project file row")
check(pp.count.text() == "2 items", f"count ({pp.count.text()})")
pp.select_key(src)
pump()
check(pp.count.text() == "1 of 2 items selected", f"selection count ({pp.count.text()})")
hdr = pp.tree.header()
check(hdr.visualIndex(COLUMNS.index("Frame Rate")) == 1 and hdr.visualIndex(COLUMNS.index("Media Start")) == 2,
      "Frame Rate, then Media Start")
row = next(it for it in pp._all_tree_items() if it.data(0, ROLE_PATH) == src)
check(row.text(COLUMNS.index("Media Start")) == "00:00:00:00", "Media Start value")
pg = w.program
pg._fill_settings()
names = [a_.text() for a_ in pg.settings_menu.actions() if a_.text()]
check(names[0] == "Playback Resolution" and "Safe Margins" in names, f"Program wrench menu ({names})")
next(a_ for a_ in pg.settings_menu.actions() if a_.text() == "Safe Margins").trigger()
check(pg.view.safe and pg.btn_safe.isChecked(), "wrench: Safe Margins")
pg._toggle_safe()
w.grab().save(os.path.join(out, "o3_window.png"))

w.link_action.setChecked(True)
s.set_linked_selection(True)
s.dirty = False
w.close()
pump()
print("FAILS:", len(fails))
for f in fails:
    print("  -", f)
sys.exit(1 if fails else 0)
