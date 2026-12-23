"""Multiple sequences: tabs, Project panel items, nesting a sequence in another, cycles, undo, save / load,
old (version 2) projects. argv: app_dir scratch_dir"""
import copy, json, os, sys
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = r"C:\Windows\Fonts"
app_dir, scratch = sys.argv[1], sys.argv[2]
out = os.path.join(scratch, "out")
work = os.path.join(out, "s1")
os.makedirs(work, exist_ok=True)
os.environ["ASTROCUT_SETTINGS"] = os.path.join(out, "s1_settings.ini")
sys.path.insert(0, app_dir)
sys.stdout.reconfigure(encoding="utf-8")
import numpy as np
from PyQt6.QtWidgets import QApplication, QLabel
app = QApplication(sys.argv)
from editor.theme import apply_theme
apply_theme(app)
from editor import ffmpeg_utils as fu, recent
from editor.mainwindow import MainWindow
from editor.model import Clip, Project, describe_change
from editor.panels.project_panel import ROLE_PATH, _drag_line

fails = []
def check(c, m):
    print(("PASS " if c else "FAIL ") + m)
    if not c:
        fails.append(m)
def pump(n=20):
    for _ in range(n):
        app.processEvents()

src = os.path.join(scratch, "sample.mp4")

# ---------------- model
p = Project()
check(p.sequence_ids() == [p.seq_id] and p.seq_name == "Sequence 01", "a new project has Sequence 01")
d = p.to_dict()
check(d["version"] == 3 and d["active"] == p.seq_id and len(d["sequences"]) == 1 and "clips" not in d,
      "file version 3: sequences + active")
v2 = {"app": "AstroCut", "version": 2, "width": 1280, "height": 720, "fps": 25,
      "tracks": [{"kind": "video", "name": "V1", "id": "tv"}, {"kind": "audio", "name": "A1", "id": "ta"}],
      "clips": [{"kind": "nest", "track_id": "tv", "start": 0, "duration": 2, "id": "n1", "label": "Old Nest",
                 "nested": {"tracks": [{"kind": "video", "name": "V1", "id": "iv"}],
                            "clips": [{"kind": "color", "track_id": "iv", "start": 0, "duration": 2, "id": "c1",
                                       "fill": "#ff0000"}]}}],
      "media": {}, "markers": [{"t": 1.0, "name": "M", "color": "#5ec75e"}]}
p2 = Project.from_dict(v2)
nc = p2.clip("n1")
check((p2.width, p2.fps, len(p2.markers)) == (1280, 25, 1) and len(p2.sequence_ids()) == 2,
      "a version 2 project opens as one sequence (+ one per old nest)")
check(nc.seq_ref and nc.nested is None and p2.seq_meta(nc.seq_ref)["name"] == "Old Nest"
      and p2.seq_data(nc.seq_ref)["clips"][0]["id"] == "c1", "an old inline nest becomes a real sequence")
p3 = Project.from_dict(json.loads(json.dumps(p2.to_dict())))
check(p3.seq_id == p2.seq_id and p3.clip("n1").seq_ref == nc.seq_ref and p3.seq_duration(nc.seq_ref) == 2.0,
      "and survives save / load")

# ---------------- session + UI
w = MainWindow()
w.resize(1920, 1080)
w.show()
pump()
s = w.s
tabs = w.timeline_panel.seq_tabs
pr = lambda: s.project
A = pr().seq_id
check(tabs.count() == 1 and tabs.tabText(0) == "Sequence 01", "one tab for the sequence")
made = s.place_media(src, 0.0, None, 0.0, 4.0)
v2t = pr().tracks_of("video")[-2]
pr().clips.append(Clip("shape", v2t.id, 1.0, 2.0, shape="ellipse", fill="#ff2020", shape_w=0.3, shape_h=0.3))
s.structure()
s.set_playhead(1.5)
W, H = 320, 180
def frame(t):
    _, arr = w.renderer.render(pr(), t, W, H)
    return arr[:, :, :3].astype(np.int16).copy()
fA = frame(1.5)
n_hist = len(s.history.labels)
B = s.new_sequence()
pump()
check(pr().seq_id == B and pr().seq_name == "Sequence 02" and not pr().clips, "New Sequence opens an empty one")
check(tabs.count() == 2 and tabs.tabText(tabs.currentIndex()) == "Sequence 02", "a tab per sequence, the new one current")
check(s.history.labels[-1] == "New Sequence" and len(s.history.labels) == n_hist + 1, "one undo step")
check(abs(s.playhead) < 1e-9, "its own playhead")
tabs.setCurrentIndex(0)
pump()
check(pr().seq_id == A and len(pr().clips) == 3 and abs(s.playhead - 1.5) < 1e-9, "clicking a tab opens it (playhead kept)")
check(len(s.history.labels) == n_hist + 1, "switching is not an undo step")
check(w.docks["program"].windowTitle() == "Program: Sequence 01" and
      w.docks["timeline"].windowTitle() == "Timeline: Sequence 01", "panels show the open sequence")
check(not w._ws_bar.findChildren(QLabel) and w.home_button.parent() is w._ws_bar and
      w._ws_layout.indexOf(w.ws_buttons["Editing"]) >= 0, "workspace row keeps Home and tabs without branding or titles")
tabs.setCurrentIndex(1)
pump()
# nest sequence A into B
c = s.place_sequence(A, 0.0)
s.structure()
check(c is not None and c.kind == "nest" and c.seq_ref == A and abs(c.duration - 4.0) < 1e-6 and c.label == "Sequence 01",
      "dropping a sequence makes a nest clip of its length")
check(s.history.labels[-1] == "Add Nested Sequence", f"history ({s.history.labels[-1]})")
d_ = np.abs(frame(1.5) - fA).mean()
check(d_ < 1.5, f"the nest shows the other sequence ({d_:.2f})")
aud = fu.audible_clips(pr())
check(len(aud) == 1 and abs(aud[0].duration - 4.0) < 1e-6, "and plays its sound")
o = os.path.join(work, "mixB.wav")
check(fu.run(fu.build_audio_mix_command(pr(), o, work)).returncode == 0, "the mix of B works")
check(s.place_sequence(B, 5.0) is None, "a sequence cannot be put inside itself")
s.switch_sequence(A)
check(s.place_sequence(B, 5.0) is None and len(pr().clips) == 3, "nor inside a sequence it contains (cycle)")
# edit A, see it in B
shape = next(x for x in pr().clips if x.kind == "shape")
shape.pos_x = 0.2
s.commit()
fA2 = frame(1.5)
s.switch_sequence(B)
d_ = np.abs(frame(1.5) - fA2).mean()
check(d_ < 1.5, f"edits in a sequence show up where it is nested ({d_:.2f})")
# undo while B is open: the edit in A goes away, B stays open
s.undo()
check(pr().seq_id == B and abs(frame(1.5) - fA).mean() < 1.5, "undo keeps the open sequence and undoes the edit in A")
s.redo()
# double-click on the nest opens its sequence
nest = next(x for x in pr().clips if x.kind == "nest")
w._clip_dbl(nest.id)
pump()
check(pr().seq_id == A and tabs.tabText(tabs.currentIndex()) == "Sequence 01", "double-click a nest opens its sequence")
# Nest selected clips -> a new sequence
s.select([x.id for x in pr().clips if x.kind == "shape"], linked=False)
nn = s.nest_selected()
pump()
check(nn and pr().seq_meta(nn.seq_ref)["name"] == "Nested Sequence 01" and tabs.count() == 3, "Nest makes a real sequence (tab)")
check(s.history.labels[-1] == "Nest", f"history label ({s.history.labels[-1]})")
check(abs(frame(1.5) - fA2).mean() < 1.5, "the picture is unchanged")
w._clip_dbl(nn.id)
pump()
check(pr().seq_id == nn.seq_ref and len(pr().clips) == 1 and pr().clips[0].kind == "shape", "open it: its clips are there")
s.switch_sequence(A)
# rename
w.timeline_panel.seq_tabs.setCurrentIndex(1)
pump()
check(s.rename_sequence(B, "Final Cut") and tabs.tabText(1) == "Final Cut", "Rename Sequence (tab)")
check(s.history.labels[-1] == "Rename Sequence", f"history label ({s.history.labels[-1]})")
pp = w.project_panel
pp.rebuild()
pump()
keys = [pp.grid.item(i).data(ROLE_PATH) for i in range(pp.grid.count())]
check({"seq:" + A, "seq:" + B, "seq:" + nn.seq_ref} <= set(keys), "Project panel lists the sequences")
gi = next(pp.grid.item(i) for i in range(pp.grid.count()) if pp.grid.item(i).data(ROLE_PATH) == "seq:" + B)
check(gi.text().startswith("Final Cut\n00:00:04:00"), f"with name and duration ({gi.text()!r})")
check(_drag_line(pr(), "seq:" + A) == "seq:" + A, "dragging one carries its key")
def tree_item(k):
    stack = [pp.tree.invisibleRootItem()]
    while stack:
        n_ = stack.pop()
        for i in range(n_.childCount()):
            if n_.child(i).data(0, ROLE_PATH) == k:
                return n_.child(i)
            stack.append(n_.child(i))
tree_item("seq:" + B).setText(0, "Master")
pump()
check(pr().seq_meta(B)["name"] == "Master", "renaming in the List View renames the sequence")
tree_item("seq:" + B).setText(5, "x")
pump(40)
check(tree_item("seq:" + B).text(5) == "", "sequences take no metadata")
# open from the Project panel, overwrite from the Project panel
w.open_in_source("seq:" + nn.seq_ref)
check(pr().seq_id == nn.seq_ref, "double-click a sequence item opens it")
s.switch_sequence(B)
s.set_playhead(6.0)
w.insert_paths(["seq:" + nn.seq_ref], "overwrite")
check(any(x.kind == "nest" and x.seq_ref == nn.seq_ref and abs(x.start - 6.0) < 1e-6 for x in pr().clips),
      "Overwrite at Playhead with a sequence")
# delete
check(not s.delete_sequence(A) and A in pr().sequence_ids(), "a nested sequence cannot be deleted")
C = s.new_sequence("Scratch")
s.switch_sequence(B)
check(s.delete_sequence(C) and C not in pr().sequence_ids(), "Delete Sequence")
check(s.history.labels[-1] == "Delete Sequence", f"history label ({s.history.labels[-1]})")
s.undo()
check(C in pr().sequence_ids() and pr().seq_id == B, "undo the delete")
s.switch_sequence(C)
check(s.delete_sequence(C) and pr().seq_id != C, "deleting the open sequence opens another")
# save / load
path = os.path.join(work, "s1.acut")
pr().save(path)
lp = Project.load(path)
check(lp.sequence_ids() == pr().sequence_ids() and lp.seq_id == pr().seq_id, "sequences and the open one saved / loaded")
check(lp.seq_meta(B)["name"] == "Master" and any(x["kind"] == "nest" for x in lp.seq_data(B)["clips"]), "with nests")
meta = recent.project_meta(path)
check(abs(meta["duration"] - pr().duration()) < 1e-6 and meta["width"] == pr().width, "the Home screen reads a version 3 file")
# history labels work across sequences
a = pr().to_dict()
b = copy.deepcopy(a)
b["sequences"][0]["clips"][0]["start"] += 1
check(describe_change(a, b) == "Move", "History labels look inside the changed sequence")
w.timeline_panel.resize(1200, 360)
pump(40)
w.timeline_panel.grab().save(os.path.join(out, "s1_timeline.png"))

print("FAILS:", len(fails))
for f_ in fails:
    print("  -", f_)
print("OK" if not fails else "FAILED")
w.s.dirty = False
w.close()
sys.exit(1 if fails else 0)
