"""Effect registry, Effects panel and presets (roadmap batch C): registry entries (id, type, folder,
description, keywords, version) for every item; effect type aliases migrate old projects and presets,
unknown types are kept; Favorites and Recently Used (stored in the test settings); search by keyword;
folder state kept across rebuilds; applying to several selected clips is one undo step and reports the
clips that can't take it; presets: replace in place, rename, delete, export / import (.acpreset, name
conflicts, bad file), missing effect types, keyframes fitted to a shorter clip.
argv: app_dir scratch_dir"""
import os, sys
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = r"C:\Windows\Fonts"
app_dir, scratch = sys.argv[1], sys.argv[2]
out = os.path.join(scratch, "out")
os.makedirs(out, exist_ok=True)
ini = os.path.join(out, "c1_settings.ini")
if os.path.exists(ini):
    os.remove(ini)
os.environ["ASTROCUT_SETTINGS"] = ini
sys.path.insert(0, app_dir)
sys.stdout.reconfigure(encoding="utf-8")
import json
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QApplication
app = QApplication(sys.argv)
from editor.theme import apply_theme
apply_theme(app)
from editor import effects as fx, fx_presets, fx_registry as reg
from editor.color import PRESETS
from editor.mainwindow import MainWindow
from editor.model import TRANSITIONS, Clip, Project, keys_value

fails = []
def check(c, m):
    print(("PASS " if c else "FAIL ") + m)
    if not c:
        fails.append(m)
def pump(n=20):
    for _ in range(n):
        app.processEvents()

# ---------------- registry
ids = [e.id for e in reg.BUILTINS]
check(len(ids) == len(set(ids)), "registry ids are unique")
want = ({f"vfx:{k}" for k in fx.EFFECT_DEFS} | {f"trans:{k}" for k in TRANSITIONS}
        | {f"lumetri:{n}" for n in PRESETS if n != "Original"} | {"afade", "atrans:gain", "atrans:exp", "audio:dialogue", "audio:denoise",
                                                                 "audio:music_duck"})
check(set(ids) == want, "registry covers every effect, transition, color preset and audio item")
check(all(e.name and e.desc and e.kind in reg.KIND_LABELS and e.path and e.version >= 1 for e in reg.BUILTINS),
      "every entry has a name, description, type, folder and version")
check({e.kind for e in reg.BUILTINS} == {"video_effect", "audio_effect", "video_transition", "audio_transition",
                                         "color_preset"}, "the four item types (+ color presets) are told apart")
uk = reg.get("vfx:ultra_key")
check(uk is not None and uk.path == ("Video Effects", "Keying") and uk.kind_label == "Video Effect",
      "get: Ultra Key in Video Effects › Keying")
check(uk.matches("green screen") and uk.matches("CHROMA key") and not uk.matches("blur"),
      "search matches keywords, every word, any case")
check(reg.get("trans:cross").matches("dissolve") and reg.get("trans:cross").matches("transition"),
      "search matches the type label")
check(reg.get("vfx:nope") is None and reg.get("preset:none") is None, "unknown ids give None")
a_clip, v_clip = Clip("audio", "t", 0, 1), Clip("color", "t", 0, 1)
check(reg.accepts(uk, v_clip) and not reg.accepts(uk, a_clip), "video effects: not on an audio-only clip")
check(reg.accepts(reg.get("afade"), a_clip) and not reg.accepts(reg.get("afade"), v_clip),
      "audio transitions: only with audio")
check(not reg.accepts(reg.get("lumetri:Warm"), v_clip), "color presets: not on a color matte")
check(all(fx.EFFECT_DEFS[k]["version"] == 1 and fx.EFFECT_DEFS[k]["desc"] for k in fx.EFFECT_DEFS),
      "EFFECT_DEFS carry version + description")

# ---------------- migration of an old project (aliased type) and unknown types
fx.EFFECT_ALIASES["old_blur"] = "gaussian_blur"
d = {"width": 640, "height": 360, "fps": 30,
     "tracks": [{"id": "v1", "kind": "video", "name": "V1"}],
     "clips": [{"id": "c1", "kind": "color", "track_id": "v1", "start": 0.0, "duration": 2.0, "fill": "#808080",
                "effects": [{"id": "e1", "type": "old_blur", "on": True, "params": {"blurriness": 7.0}},
                            {"id": "e2", "type": "future_fx", "on": True, "params": {"x": 1}}],
                "keyframes": {"fx:e1:blurriness": [[0.0, 3.0], [1.0, 9.0]]}}]}
pj = Project.from_dict(json.loads(json.dumps(d)))
cc = pj.clip("c1")
check([e["type"] for e in cc.effects] == ["gaussian_blur", "future_fx"], "old effect type migrated on open")
check([e["id"] for e in fx.active(cc)] == ["e1"] and abs(cc.value("fx:e1:blurriness", 0.5) - 6.0) < 1e-6,
      "migrated effect keeps its keyframes; unknown type not drawn")
pj2 = Project.from_dict(json.loads(json.dumps(pj.to_dict())))
check([e["type"] for e in pj2.clip("c1").effects] == ["gaussian_blur", "future_fx"],
      "unknown effect type kept through save and open")
check(reg.canonical_id("vfx:old_blur") == "vfx:gaussian_blur", "stored ids follow the alias")

# ---------------- window, Effects panel
w = MainWindow()
w.resize(1600, 1000)
w.show()
pump()
s = w.s
pr = lambda: s.project
panel = w.effects
msgs = []
w.statusBar().messageChanged.connect(lambda m: msgs.append(m))
tops = lambda: [panel.tree.topLevelItem(i).text(0) for i in range(panel.tree.topLevelItemCount())]
check(tops() == list(reg.TOP_FOLDERS), "fresh settings: only the built-in folders")
leaf = panel.folder_item("Video Effects/Keying").child(0)
check(leaf.data(0, Qt.ItemDataRole.UserRole) == "vfx:ultra_key" and "Video Effect" in leaf.toolTip(0)
      and "green" in leaf.toolTip(0).lower(), "tooltip: type + description")

# folder state survives a rebuild and a search
panel.folder_item("Video Transitions").setExpanded(False)
panel.folder_item("Video Effects").setExpanded(True)
panel.folder_item("Video Effects/Distort").setExpanded(True)
panel.build()
check(not panel.folder_item("Video Transitions").isExpanded() and panel.folder_item("Video Effects/Distort").isExpanded(),
      "rebuild keeps open / closed folders")
panel.search.setText("chroma")
pump()
hits = []
stack = [panel.tree.topLevelItem(i) for i in range(panel.tree.topLevelItemCount())]
while stack:
    n = stack.pop()
    if n.data(0, Qt.ItemDataRole.UserRole):
        hits.append(n.data(0, Qt.ItemDataRole.UserRole))
    stack += [n.child(i) for i in range(n.childCount())]
check(sorted(hits) == ["vfx:color_key", "vfx:ultra_key"], "search by keyword 'chroma' finds the two keyers only")
panel.search.setText("")
pump()
check(not panel.folder_item("Video Transitions").isExpanded() and panel.folder_item("Video Effects/Distort").isExpanded()
      and not panel.folder_item("Video Effects/Keying").isExpanded(), "clearing the search restores the folders")

# Favorites
panel.toggle_favorite("vfx:mosaic")
panel.toggle_favorite("trans:wipe")
check(tops()[0] == "Favorites", "Favorites folder on top")
fav = panel.folder_item("Favorites")
check([fav.child(i).data(0, Qt.ItemDataRole.UserRole) for i in range(fav.childCount())] == ["vfx:mosaic", "trans:wipe"],
      "Favorites lists the items in the order added")
check(json.loads(reg.recent.settings().value(reg.FAV_KEY)) == ["vfx:mosaic", "trans:wipe"],
      "Favorites stored in the (test) settings")
panel.toggle_favorite("trans:wipe")
check(reg.favorites() == ["vfx:mosaic"], "remove from Favorites")

# ---------------- apply to several clips: one undo, skips what can't take it
v1 = pr().tracks_of("video")[-1]
a1 = pr().tracks_of("audio")[0]
c1 = Clip("color", v1.id, 0.0, 3.0, fill="#3050c0")
c2 = Clip("color", v1.id, 3.0, 3.0, fill="#30c050")
au = Clip("audio", a1.id, 0.0, 2.0, path=os.path.join(scratch, "sample.mp4"))
pr().clips += [c1, c2, au]
s.structure()
s.select([c1.id, c2.id, au.id])
msgs.clear()
w.apply_effect("vfx:invert")
pump()
check([e["type"] for e in pr().clip(c1.id).effects] == ["invert"]
      and [e["type"] for e in pr().clip(c2.id).effects] == ["invert"], "batch: both color clips get Invert")
check(any("Applied Invert to 2 clips" in m and "skipped 1" in m for m in msgs), "batch: reports the skipped clip")
s.undo()
pump()
check(not pr().clip(c1.id).effects and not pr().clip(c2.id).effects, "batch: one undo removes it from all clips")
check(reg.recently_used()[0] == "vfx:invert", "Recently Used remembers the applied effect")
pump()
check("Recently Used" in tops() and panel.folder_item("Recently Used").child(0).data(0, Qt.ItemDataRole.UserRole)
      == "vfx:invert", "Recently Used folder in the panel")
msgs.clear()
s.select([c1.id, c2.id])
w.apply_effect("lumetri:Warm")
check(any("none of the selected clips" in m for m in msgs) and not pr().clip(c1.id).lumetri,
      "batch: nothing fits -> message, no change")
for k in list(fx.EFFECT_DEFS)[:12]:
    reg.note_used("vfx:" + k)
check(len(reg.recently_used()) == reg.RECENT_MAX and reg.recently_used()[0] == "vfx:" + list(fx.EFFECT_DEFS)[11],
      "Recently Used keeps the last 10, newest first")
panel.clear_recent()
check(not reg.recently_used() and "Recently Used" not in tops(), "Clear Recently Used")

# ---------------- presets
s.select([c1.id])
w.apply_effect_to(pr().clip(c1.id), "vfx:mosaic")
w.apply_effect_to(pr().clip(c1.id), "vfx:noise")
cx = pr().clip(c1.id)
e_m = cx.effects[0]
cx.toggle_animation(f"fx:{e_m['id']}:h_blocks", 0.0)
cx.set_value(f"fx:{e_m['id']}:h_blocks", 2.0, 100.0)
cx.set_value(f"fx:{e_m['id']}:h_blocks", 2.8, 200.0)
s.commit()
ec = w.effect_controls
ec.rebuild()
pump()
check(ec.save_preset([e_m["id"]], name="Blocks") is not None, "save preset A")
check(ec.save_preset([cx.effects[1]["id"]], name="Grain") is not None, "save preset B")
check(ec.save_preset([e_m["id"], cx.effects[1]["id"]], name="Blocks") is not None
      and [p["name"] for p in fx_presets.load()] == ["Blocks", "Grain"]
      and len(fx_presets.get("Blocks")["effects"]) == 2, "saving under an existing name updates it in place")
check(fx_presets.get("Blocks")["version"] == fx_presets.VERSION, "preset carries a version")
asked = []
ec._confirm_hook = lambda t, x: (asked.append(t), False)[1]
check(ec.confirm_replace_preset("Blocks") is False and asked == ["Replace Preset"], "replace asks first")
ec._confirm_hook = None

panel.toggle_favorite("preset:Blocks")
check(panel.rename_preset("Blocks", "Big Blocks") and fx_presets.get("Big Blocks") is not None
      and fx_presets.get("Blocks") is None, "rename preset")
check(reg.favorites() == ["vfx:mosaic", "preset:Big Blocks"], "rename follows the preset in Favorites")
check(not panel.rename_preset("Big Blocks", "Grain") and not panel.rename_preset("Big Blocks", "  "),
      "rename to a used or empty name refused")
item = panel.folder_item("Presets").child(0)
check(item.text(0) == "Big Blocks" and "Effect Preset" in item.toolTip(0) and "Mosaic" in item.toolTip(0),
      "preset item: type and its effects in the tooltip")
check(reg.get("preset:Big Blocks").matches("noise"), "search finds a preset by the effects in it")

# keyframes fitted to a shorter clip (keys at 2.0 and 2.8 s, clip of 2.5 s)
short = Clip("color", v1.id, 6.0, 2.5, fill="#999999")
pr().clips.append(short)
s.structure()
s.select([short.id])
w.apply_effect("preset:Big Blocks")
pump()
sh = pr().clip(short.id)
km = next(e for e in sh.effects if e["type"] == "mosaic")
kl = sh.keyframes.get(f"fx:{km['id']}:h_blocks", [])
times = [k[0] for k in kl]
src_keys = pr().clip(c1.id).keyframes[f"fx:{e_m['id']}:h_blocks"]
want_end = keys_value(src_keys, 2.5)
check(times == [0.0, 2.0, 2.5] and abs(kl[-1][1] - want_end) < 1e-6 and 100.0 < want_end < 200.0,
      "keys past the clip end become one key at the end holding the value there")
check(len(set(times)) == len(times), "no two keys at the same time")

# export / import
path = os.path.join(out, "c1_presets.acpreset")
check(panel.export_presets(["Big Blocks", "Grain"], path) == 2 and os.path.exists(path), "export presets to a file")
data = json.load(open(path, encoding="utf-8"))
check(data["kind"] == fx_presets.FILE_KIND and [p["name"] for p in data["presets"]] == ["Big Blocks", "Grain"],
      "file format: kind + presets")
panel._confirm_hook = lambda t, x: False
check(not panel.delete_preset("Grain") and fx_presets.get("Grain") is not None, "delete: Cancel keeps it")
panel._confirm_hook = lambda t, x: True
check(panel.delete_preset("Grain") and fx_presets.get("Grain") is None, "delete preset")
check(reg.favorites() == ["vfx:mosaic", "preset:Big Blocks"], "delete leaves other favorites alone")
added = panel.import_presets(path)
check(added == ["Big Blocks (2)", "Grain"], "import: a used name gets (2)")
check(all(reg.get("preset:" + n) is not None for n in added), "imported presets in the registry")
bad = os.path.join(out, "c1_bad.acpreset")
open(bad, "w", encoding="utf-8").write('{"hello": 1}')
msgs.clear()
check(panel.import_presets(bad) == [] and any("Import failed" in m for m in msgs), "import of a wrong file refused")

# a preset file from another version: an aliased type and an unknown type
other = {"kind": fx_presets.FILE_KIND, "version": 1, "presets": [{
    "name": "Mixed", "effects": [{"id": "a", "type": "old_blur", "on": True, "params": {"blurriness": 5.0}},
                                 {"id": "b", "type": "future_fx", "on": True, "params": {}}],
    "keys": {"a:blurriness": [[0.0, 1.0], [1.0, 4.0]], "broken": [[0, 1]]}}]}
op = os.path.join(out, "c1_other.acpreset")
json.dump(other, open(op, "w", encoding="utf-8"))
msgs.clear()
check(panel.import_presets(op) == ["Mixed"] and any("future_fx" in m for m in msgs),
      "import reports effects this version doesn't have")
check(fx_presets.missing_types("Mixed") == ["future_fx"], "missing types listed")
s.select([c2.id])
msgs.clear()
w.apply_effect("preset:Mixed")
pump()
c2n = pr().clip(c2.id)
check([e["type"] for e in c2n.effects] == ["gaussian_blur"], "apply skips the unknown type, migrates the alias")
check(len(c2n.keyframes.get(f"fx:{c2n.effects[0]['id']}:blurriness", [])) == 2, "keys of the aliased effect kept")
check(any("without 1 effect" in m for m in msgs), "apply reports the skipped effect")

# several clips at once with a preset, one undo
s.select([c1.id, c2.id, au.id])
before = [len(pr().clip(c1.id).effects), len(pr().clip(c2.id).effects)]
w.apply_effect("preset:Grain")
pump()
check([len(pr().clip(c1.id).effects), len(pr().clip(c2.id).effects)] == [before[0] + 1, before[1] + 1],
      "preset applied to every selected video clip")
s.undo()
pump()
check([len(pr().clip(c1.id).effects), len(pr().clip(c2.id).effects)] == before, "one undo for the whole batch")

# a fresh panel reads the same settings
from editor.panels.color_fx import EffectsPanel
p2 = EffectsPanel()
check(p2.folder_item("Favorites") is not None and p2.folder_item("Favorites").childCount() == 2,
      "Favorites persist (new panel)")
check(p2.folder_item("Presets").childCount() == 4, "presets persist (new panel)")
w.grab().save(os.path.join(out, "c1_window.png"))
reg.note_used("vfx:tint")
p2.build()
p2.resize(340, 640)
p2.show()
pump()
p2.grab().save(os.path.join(out, "c1_effects_panel.png"))

fx.EFFECT_ALIASES.pop("old_blur", None)
s.dirty = False
print("FAILS:", len(fails))
w.close()
sys.exit(1 if fails else 0)
