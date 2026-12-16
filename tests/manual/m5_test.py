"""Medium #5: Essential Graphics > Layers — list of text / shape layers at the playhead (top first), select,
hide / show (Clip.enabled, Shift+E), restack (arrows, drag order, fallback new track), rename. argv: app_dir scratch_dir"""
import os, sys
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = r"C:\Windows\Fonts"
app_dir, scratch = sys.argv[1], sys.argv[2]
out = os.path.join(scratch, "out")
os.makedirs(out, exist_ok=True)
os.environ["ASTROCUT_SETTINGS"] = os.path.join(out, "m5_settings.ini")
sys.path.insert(0, app_dir)
sys.stdout.reconfigure(encoding="utf-8")
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QApplication, QLabel, QToolButton
app = QApplication(sys.argv)
from editor.theme import apply_theme
apply_theme(app)
from editor.mainwindow import MainWindow
from editor import ffmpeg_utils as fu
from editor.model import Clip

fails = []
def check(c, m):
    print(("PASS " if c else "FAIL ") + m)
    if not c:
        fails.append(m)
def pump(n=20):
    for _ in range(n):
        app.processEvents()

src = os.path.join(scratch, "sample.mp4")
w = MainWindow()
w.resize(1920, 1080)
w.show()
pump()
s = w.s
w.show_panel("graphics")
pump()
gp = w.graphics_panel
box = gp.layers
lst = box.list
check(box.empty.isVisibleTo(gp) and not lst.isVisibleTo(gp), "empty project: 'no layers' hint")

s.set_playhead(1.0)
T = w.new_item("text", (0.5, 0.3))
R = w.new_item("rect", (0.5, 0.5))
E = w.new_item("ellipse", (0.5, 0.7))
pump()
def row_widgets():
    return [lst.itemWidget(lst.item(i)) for i in range(lst.count())]
def row_names():
    return [next(l.text() for l in rw.findChildren(QLabel) if l.objectName() == "LayerName") for rw in row_widgets()]
order = [c.id for c in s.graphic_layers()]
trk = {tr.id: i for i, tr in enumerate(s.project.tracks)}
check(len(order) == 3 and [trk[s.project.clip(i).track_id] for i in order] == sorted(trk[s.project.clip(i).track_id] for i in order),
      f"three layers, top track first ({[s.project.clip(i).name for i in order]})")
TOP, MID, BOT = order
rows = [lst.item(i).data(Qt.ItemDataRole.UserRole) for i in range(lst.count())]
check(rows == order, "Layers list follows the stacking order (top first)")
names = row_names()
check(names == [s.project.clip(i).name for i in order], f"row names {names}")
sel_row = rows.index(E.id)
check(lst.item(sel_row).isSelected(), "current selection (the ellipse) is highlighted")

# click selects
lst.itemClicked.emit(lst.item(2))
pump()
check(s.primary() is not None and s.primary().id == BOT, "clicking a row selects that clip")
check(box.parent() is not None and box.isVisibleTo(gp), "Layers box survives the panel rebuild on selection")
check(not box.down.isEnabled() and box.up.isEnabled(), "arrows: bottom layer can only go up")

# hide / show with the eye
eyes = [b for rw in row_widgets() for b in rw.findChildren(QToolButton) if b.objectName() == "LayerEye"]
check(len(eyes) == 3, "one eye per layer")
w.render_program()
pump()
check(E.id in w.renderer.boxes, "ellipse is drawn")
box.toggle_visible(E.id)
pump()
w.render_program()
pump()
check(not s.project.clip(E.id).enabled and E.id not in w.renderer.boxes, "eye hides the layer in the Program render")
names = [l for rw in row_widgets() for l in rw.findChildren(QLabel) if l.objectName() == "LayerName"]
check(any("777" in l.styleSheet() for l in names), "hidden layer is dimmed in the list")
s.undo()
pump()
check(s.project.clip(E.id).enabled, "hide is undoable")

# Shift+E (Clip > Enable) on the selection
s.select([R.id])
acts = {a.shortcut().toString(): a for a in w.findChildren(type(w.menuBar().actions()[0])) if not a.shortcut().isEmpty()}
a = acts.get("Shift+E")
check(a is not None, "Clip > Enable / Disable Clip has Shift+E")
if a:
    a.trigger()
    check(not s.project.clip(R.id).enabled, "Shift+E disables the selected clip")
    a.trigger()
    check(s.project.clip(R.id).enabled, "Shift+E again enables it")

# restack with the arrows (swap)
s.select([TOP])
pump()
tA, tB = s.project.clip(TOP).track_id, s.project.clip(MID).track_id
box.down.click()
pump()
order = [c.id for c in s.graphic_layers()]
check(order[:2] == [MID, TOP] and s.project.clip(TOP).track_id == tB and s.project.clip(MID).track_id == tA,
      "Send Backward swaps tracks with the layer below")
check([lst.item(i).data(Qt.ItemDataRole.UserRole) for i in range(lst.count())] == order, "list refreshed")
s.undo()
pump()
check([c.id for c in s.graphic_layers()][0] == TOP, "restack is undoable")

# drag order: move the bottom layer to the top
box.reorder(BOT, 0)
pump()
order = [c.id for c in s.graphic_layers()]
check(order == [BOT, TOP, MID], f"dragging the bottom layer to the top restacks it ({order.index(BOT)})")

# fallback: swap impossible (a longer clip would overlap something) -> new track is added above
s.undo()
pump()
pr = s.project
top_layer = s.graphic_layers()[0]
blocker = Clip("shape", top_layer.track_id, top_layer.end + 0.5, 3.0, shape="rect")
pr.clips.append(blocker)
mid = s.graphic_layers()[1]
mid.duration = (blocker.start - mid.start) + 1.0          # now it cannot go onto the top track
s.commit()
n_vid = len(pr.tracks_of("video"))
s.select([mid.id])
box.up.click()
pump()
pr = s.project
order = [c.id for c in s.graphic_layers()]
check(order[0] == mid.id and len(pr.tracks_of("video")) == n_vid + 1, "no room to swap: a new track is added above")
check([t.name for t in pr.tracks_of("video")] == [f"V{i}" for i in range(n_vid + 1, 0, -1)],
      f"video tracks renumbered ({[t.name for t in pr.tracks_of('video')]})")
check(pr.clip(top_layer.id).track_id == top_layer.track_id, "the other layer did not move")

# rename
box.rename(T.id, "Title")
pump()
check(s.project.clip(T.id).name == "Title" and "Title" in row_names(), "rename sets the clip label")

# playhead outside the graphics -> empty
s.set_playhead(s.project.duration() + 5)
pump()
check(box.empty.isVisibleTo(gp) and lst.count() == 0, "no layers at the playhead -> hint")
s.set_playhead(1.0)
pump()
check(lst.count() == 3, "back over the graphics -> list again")
gp.grab().save(os.path.join(out, "m5_layers.png"))

# disabled audio is not mixed
A = s.place_media(src, 20.0, None, 0.0, 3.0)
s.structure()
aud = next(c for c in A if c.kind == "audio")
check(aud in fu.audible_clips(s.project), "audio clip is mixed")
s.toggle_enabled([s.project.clip(c.id) for c in A])
check(s.project.clip(aud.id) not in fu.audible_clips(s.project), "disabled audio clip is left out of the mix")
check(not s.project.clip(aud.id).enabled, "toggle_enabled persists")

print(f"FAILS: {len(fails)}")
for f_ in fails:
    print("  -", f_)
print("OK" if not fails else "FAILED")
w.s.dirty = False
w.close()
