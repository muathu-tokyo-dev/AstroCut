"""Low #2: Clip menu Group / Ungroup, Make Subclip, Nest / Un-nest. argv: app_dir scratch_dir"""
import os, sys, wave
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = r"C:\Windows\Fonts"
app_dir, scratch = sys.argv[1], sys.argv[2]
out = os.path.join(scratch, "out")
os.makedirs(out, exist_ok=True)
os.environ["ASTROCUT_SETTINGS"] = os.path.join(out, "l2_settings.ini")
sys.path.insert(0, app_dir)
sys.stdout.reconfigure(encoding="utf-8")
import numpy as np
from PyQt6.QtWidgets import QApplication
app = QApplication(sys.argv)
from editor.theme import apply_theme
apply_theme(app)
from editor import ffmpeg_utils as fu
from editor.mainwindow import MainWindow
from editor.model import Clip, Project
from editor.timeline import MEDIA_MIME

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
pr = lambda: s.project

# ================= Group
A = s.place_media(src, 0.0, None, 0.0, 2.0)
B = s.place_media(src, 3.0, None, 0.0, 2.0)
s.structure()
va = next(c for c in A if c.kind == "video")
vb = next(c for c in B if c.kind == "video")
s.select([va.id, vb.id], linked=False)
check(s.group_selected(), "Group")
check(va.group_id and va.group_id == vb.group_id, "both clips share a group id")
check(s.history.labels[-1] == "Group / Ungroup", f"history label ({s.history.labels[-1]})")
s.select([va.id])
ids = set(s.selected)
check({c.id for c in A + B} == ids, f"clicking one grouped clip selects the group and its linked audio ({len(ids)})")
check(s.selected[-1] == va.id, "the clicked clip stays primary")
s.select([va.id], linked=False, grouped=False)
check(s.selected == [va.id], "Alt+click picks one clip of the group")
# move the group: the timeline moves every selected clip
s.select([vb.id])
for c in s.selected_clips():
    c.start += 1.0
s.commit()
check(abs(pr().clip(va.id).start - 1.0) < 1e-6 and abs(pr().clip(vb.id).start - 4.0) < 1e-6, "group moves together")
s.undo()
check(abs(pr().clip(va.id).start) < 1e-6 and pr().clip(va.id).group_id, "undo the move keeps the group")
# copy / paste makes a new group
s.select([va.id])
s.copy_selection()
s.set_playhead(10.0)
s.paste()
pasted = s.selected_clips()
gp = {c.group_id for c in pasted if c.group_id}
check(len(gp) == 1 and gp != {va.group_id}, "pasted copy is its own group")
s.undo()
s.select([va.id])
check(s.ungroup_selected() and not pr().clip(va.id).group_id and not pr().clip(vb.id).group_id, "Ungroup")
s.select([va.id])
check(set(s.selected) == {c.id for c in A}, "after Ungroup a click selects only the clip and its audio")
s.undo()
p_save = os.path.join(out, "l2_group.acut")
pr().save(p_save)
check(Project.load(p_save).clip(va.id).group_id == pr().clip(va.id).group_id != "", "group saved / loaded")

# ================= Make Subclip
sc = s.make_subclip(src, 1.0, 2.5, "Intro")
check(sc and pr().subclips[-1]["name"] == "Intro" and sc["in"] == 1.0 and sc["out"] == 2.5, "make_subclip stores the range")
check(s.history.labels[-1] == "Subclip", f"history label ({s.history.labels[-1]})")
pp = w.project_panel
pp.rebuild()
pump()
key = "sub:" + sc["id"]
gi = next((pp.grid.item(i) for i in range(pp.grid.count()) if pp.grid.item(i).text().startswith("Intro")), None)
check(gi is not None and gi.text().startswith("Intro\n00:00:01:15"), "Project panel lists the subclip with its duration")
md = pp.grid.mimeData([gi])
line = bytes(md.data(MEDIA_MIME)).decode("utf-8")
check(line == f"{pr().media[sc['path']].path}|1.0|2.5", f"dragging it carries the range ({line})")
tree_types = []
stack = [pp.tree.invisibleRootItem()]
while stack:
    n = stack.pop()
    for k in range(n.childCount()):
        tree_types.append((n.child(k).text(0), n.child(k).text(1)))
        stack.append(n.child(k))
check(("Intro", "Subclip") in tree_types, "List View shows it as type Subclip")
w.open_in_source(key)
pump()
check(abs(w.source.in_pt - 1.0) < 1e-6 and abs(w.source.out_pt - 2.5) < 1e-6, "opening it sets Source In / Out")
s.set_playhead(20.0)
n0 = len(pr().clips)
w.insert_paths([key], "overwrite")
made = [c for c in pr().clips if abs(c.start - 20.0) < 1e-6]
check(len(pr().clips) == n0 + 2 and all(abs(c.in_point - 1.0) < 1e-6 and abs(c.duration - 1.5) < 1e-6 for c in made),
      "Overwrite at Playhead uses the subclip range")
# Make Subclip from the Source Monitor's In / Out
w.source.in_pt, w.source.out_pt = 0.5, 1.0
w.timeline.clearFocus()
sc2 = w.make_subclip("From Source")
check(sc2 and (sc2["in"], sc2["out"]) == (0.5, 1.0), "Make Subclip uses Source In / Out")
# ... and from the selected timeline clip when the timeline has focus
w.timeline.setFocus()
pump()
s.select([vb.id])
rng = w.subclip_range() if app.focusWidget() is w.timeline else ("skip",)
check(rng == ("skip",) or (rng[1], rng[2]) == (0.0, 2.0), f"with the timeline focused, the selected clip's range ({rng})")
w.source.media = None
s.select([vb.id])
sc3 = w.make_subclip("From Clip")
check(sc3 and (sc3["in"], sc3["out"]) == (0.0, 2.0), "Make Subclip from a selected clip")
# remove a subclip from the Project panel
pp.rebuild()
pump()
pp.stack.setCurrentIndex(0)
pp.grid.clearSelection()
for i in range(pp.grid.count()):
    if pp.grid.item(i).text().startswith("From Clip"):
        pp.grid.item(i).setSelected(True)
pp.remove_selected()
check(not any(x["name"] == "From Clip" for x in pr().subclips) and src.replace("\\", "/").lower() in
      {k.replace("\\", "/").lower() for k in pr().media}, "removing a subclip keeps its media")
s.undo()
check(any(x["name"] == "From Clip" for x in pr().subclips), "undo brings it back")
pr().save(p_save)
check([x["name"] for x in Project.load(p_save).subclips] == [x["name"] for x in pr().subclips], "subclips saved / loaded")

# ================= Nest
s.reset(Project(), None)
pump()
P = s.place_media(src, 0.0, None, 0.0, 4.0)
v1 = pr().tracks_of("video")[-1]
v2 = pr().tracks_of("video")[-2]
shape = Clip("shape", v2.id, 1.0, 2.0, shape="ellipse", fill="#ff2020", shape_w=0.3, shape_h=0.3)
pr().clips.append(shape)
s.structure()
W, H = 320, 180
R = w.renderer
def frame(t):
    _, arr = R.render(pr(), t, W, H)
    return arr[:, :, :3].astype(np.int16).copy()
def mix(name):
    path = os.path.join(out, name)
    r = fu.run(fu.build_audio_mix_command(pr(), path, out))
    if r.returncode != 0:
        print(r.stderr.decode("utf-8", "ignore")[-800:])
        return None
    with wave.open(path) as f:
        return np.frombuffer(f.readframes(f.getnframes()), np.int16).astype(np.float32)
f_before = frame(1.5)
a_before = mix("l2_before.wav")
s.select([])
check(s.nest_selected("x") is None, "nothing selected: no nest")
s.select([next(c.id for c in P if c.kind == "audio")], linked=False, grouped=False)
check(s.nest_selected() is None and len(pr().clips) == 3, "audio-only selection is refused")
s.select([c.id for c in pr().clips], linked=False)
n = w.nest("Scene 1")
check(n is not None and n.kind == "nest" and n.label == "Scene 1" and n.name == "Scene 1", "Nest makes one clip")
check(len(pr().clips) == 2 and pr().clips[1].kind == "audio" and len(pr().seq_data(n.seq_ref)["clips"]) == 3 and abs(n.duration - 4.0) < 1e-6, "selected clips moved inside")
check(n.track_id == v1.id, "the nest sits on the lowest video track of the selection")
check(s.history.labels[-1] == "Nest" and set(s.selected) == {n.id, pr().clips[1].id}, f"history label ({s.history.labels[-1]}) + selected")
f_nest = frame(1.5)
d = np.abs(f_nest - f_before).mean()
check(d < 1.5, f"nested picture matches the original ({d:.2f})")
aud = fu.audible_clips(pr())
check(len(aud) == 1 and abs(aud[0].start) < 1e-6 and abs(aud[0].duration - 4.0) < 1e-6, "the nest's sound is heard")
a_nest = mix("l2_nest.wav")
check(a_before is not None and a_nest is not None and len(a_before) == len(a_nest)
      and np.abs(a_before - a_nest).max() < 2, "nested audio mix equals the original")
check(pr().max_duration(n) == 4.0, "a nest cannot be trimmed past its contents")
# trim the head: razor at 1.0 and delete the left part
s.razor(1.0, list(pr().clips))
left = next(c for c in pr().clips if c.start < 0.5)
s.select([left.id], linked=True)
s.delete()
rest = next(c for c in pr().clips if c.kind == "nest")
audio = next(c for c in pr().clips if c.kind == "audio")
check(len(pr().clips) == 2 and abs(rest.in_point - 1.0) < 1e-6 and abs(rest.start - 1.0) < 1e-6, "razor + delete trims it")
d = np.abs(frame(1.5) - f_before).mean()
check(d < 1.5, f"trimmed nest still shows the right frame ({d:.2f})")
aud = fu.audible_clips(pr())
check(len(aud) == 1 and abs(aud[0].start - 1.0) < 1e-6 and abs(aud[0].in_point - 1.0) < 1e-6
      and abs(aud[0].duration - 3.0) < 1e-6, "trimmed nest's sound starts at the cut")
# motion and effects on the nest
rest.scale = 0.5
s.commit()
f_small = frame(1.5)
check(f_small[5, 5].sum() == 0 and f_small[90, 160].sum() > 0, "Motion scales the whole nested picture")
w.apply_effect_to(rest, "vfx:black_white")
g = frame(1.5)[60:120, 110:210]
check(np.abs(g[:, :, 0] - g[:, :, 2]).max() <= 2, "an effect on the nest changes everything inside")
audio.speed = rest.speed = 2.0
audio.duration = rest.duration = 1.5
s.commit()
aud = fu.audible_clips(pr())
check(abs(aud[0].speed - 2.0) < 1e-6 and abs(aud[0].duration - 1.5) < 1e-6, "nest speed applies to its sound")
check(s.unnest(rest) == [] and len(pr().clips) == 2, "Un-nest refuses a sped-up nest")
audio.speed = rest.speed = 1.0
audio.duration = rest.duration = 3.0
s.commit()
# save / load
p_nest = os.path.join(out, "l2_nest.acut")
pr().save(p_nest)
lp = Project.load(p_nest)
check(lp.clips[0].kind == "nest" and len(lp.seq_data(lp.clips[0].seq_ref)["clips"]) == 3, "nest saved / loaded")
# Un-nest
s.select([rest.id], linked=False)
made = s.unnest()
check(len(made) == 3 and all(c.kind != "nest" for c in pr().clips), "Un-nest puts the clips back")
vid = next(c for c in made if c.kind == "video")
check(abs(vid.start - 1.0) < 1e-6 and abs(vid.in_point - 1.0) < 1e-6 and abs(vid.duration - 3.0) < 1e-6,
      "only the part the nest showed comes back")
sh = next(c for c in made if c.kind == "shape")
check(abs(sh.start - 1.0) < 1e-6 and sh.track_id == v2.id, "graphic returns to its track")
au = next(c for c in made if c.kind == "audio")
check(au.link_id and au.link_id == vid.link_id, "video and audio stay linked")
check(s.history.labels[-1] == "Un-nest", f"history label ({s.history.labels[-1]})")
s.undo()
check(len(pr().clips) == 2 and any(c.kind == "nest" for c in pr().clips), "undo Un-nest")
# a nest above other clips is transparent where empty
s.reset(Project(), None)
pump()
P = s.place_media(src, 0.0, None, 0.0, 4.0)
v2 = pr().tracks_of("video")[-2]
shape = Clip("shape", v2.id, 1.0, 2.0, shape="ellipse", fill="#ff2020", shape_w=0.3, shape_h=0.3)
pr().clips.append(shape)
s.structure()
f0 = frame(1.5)
s.select([shape.id], linked=False)
n2 = s.nest_selected()
check(n2.track_id == v2.id, "nesting a graphic keeps its track")
d = np.abs(frame(1.5) - f0).mean()
check(d < 1.5, f"empty areas of a nest show the track below ({d:.2f})")
# nest inside a nest
s.select([c.id for c in pr().clips], linked=False)
n3 = s.nest_selected("Outer")
d = np.abs(frame(1.5) - f0).mean()
check(n3 is not None and d < 1.5 and len(fu.audible_clips(pr())) == 1, f"nest inside a nest ({d:.2f})")

# timeline + menu
w.timeline.zoom_fit()
pump(40)
w.timeline.grab().save(os.path.join(out, "l2_timeline.png"))
s.undo()
pump()
clip_menu = next(a.menu() for a in w.menuBar().actions() if a.text().replace("&", "") == "Clip")
items = [a.text() for a in clip_menu.actions()]
for want in ("Make Subclip…", "Group", "Ungroup", "Nest…", "Un-nest"):
    check(want in items, f"Clip menu has {want}")

print("FAILS:", len(fails))
for f in fails:
    print("  -", f)
print("OK" if not fails else "FAILED")
w.s.dirty = False
w.close()
sys.exit(1 if fails else 0)
