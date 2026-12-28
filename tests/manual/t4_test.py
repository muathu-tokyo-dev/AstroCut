"""New Sequence dialog like Premiere (Sequence Presets / Settings / Tracks, Sequence Name), Sequence Settings
(the Settings tab), exact frame rates (29.97…), and the Clip Mismatch Warning. argv: app_dir scratch_dir"""
import os, sys
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = r"C:\Windows\Fonts"
app_dir, scratch = sys.argv[1], sys.argv[2]
out = os.path.join(scratch, "out")
os.makedirs(out, exist_ok=True)
os.environ["ASTROCUT_SETTINGS"] = os.path.join(out, "t4_settings.ini")
sys.path.insert(0, app_dir)
sys.stdout.reconfigure(encoding="utf-8")
from PyQt6.QtWidgets import QApplication, QDialog
app = QApplication(sys.argv)
from editor.theme import apply_theme
apply_theme(app)
from editor.mainwindow import MainWindow
from editor.model import Project
from editor.panels import new_sequence as nsm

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
w.resize(1600, 900)
w.show()
pump(40)
s = w.s
pr = lambda: s.project

# --- the dialog
dlg = nsm.NewSequenceDialog(w, "Sequence 02", 1920, 1080, 30.0)
tabs = [dlg.tabs.tabText(i) for i in range(dlg.tabs.count())]
check(tabs == ["Sequence Presets", "Settings", "Tracks"], f"tabs ({tabs})")
groups = [dlg.tree.topLevelItem(i).text(0) for i in range(dlg.tree.topLevelItemCount())]
check(groups == ["Broadcast", "HD 1080p", "Social", "UHD 4K HDR", "UHD 4K", "Legacy", "2K"], f"preset groups ({groups})")
two_k = dlg.tree.topLevelItem(groups.index("2K"))
check(two_k.childCount() == 16, "2K preset count")
for label, width, height in (("QHD 1440p", 2560, 1440), ("DCI 2K", 2048, 1080)):
    for rate in (23.976, 24., 25., 29.97, 30., 50., 59.94, 60.):
        name = f"{label} {rate:g}"
        dlg.select_preset(name)
        picked = dlg.values()
        check((picked["width"], picked["height"], picked["rate"]) == (width, height, rate),
              f"2K preset {name}")
hd = dlg.tree.topLevelItem(1)
check([hd.child(i).text(0) for i in range(hd.childCount())] ==
      ["HD 1080p 23.976", "HD 1080p 25", "HD 1080p 29.97", "HD 1080p 50", "HD 1080p 59.94"], "HD 1080p rates")
rates = [dlg.rate.itemText(i) for i in range(dlg.rate.count())]
check(rates[0] == "10.00 frames/second" and "12.50 frames/second" in rates and "23.976 frames/second" in rates
      and "29.97 frames/second" in rates and rates[-1] == "60.00 frames/second", f"Timebase list ({rates})")
check(dlg.mode.findText("Custom") == 0 and dlg.mode.findText("ARRI Cinema") > 0 and
      dlg.mode.findText("AVC-Intra 100 1080p") > 0 and dlg.mode.findText("DNxHR 4K") > 0, "Editing Modes")
dlg.select_preset("HD 1080p 29.97")
v = dlg.values()
check((v["width"], v["height"], v["rate"], v["fps"]) == (1920, 1080, 29.97, 30), f"preset fills settings ({v})")
desc = dlg.desc.toPlainText()
check("HD 1080p 29.97" in desc and "1920h 1080v" in desc and "Working Color Space: Rec. 709" in desc
      and "Total video tracks: 2" in desc and "Sample rate: 48000" in desc, "Preset Description details")
dlg.select_preset("UHD 4K HDR 25")
check(dlg.values()["settings"]["color_space"] == "Rec. 2100 HLG", "an HDR preset sets the color space")
dlg.h.setValue(1920)
dlg.w.setValue(1080)
check(dlg.aspect.text().startswith("9:16") and dlg.tree.currentItem() is None and "Custom" in dlg.desc.toPlainText(),
      "editing a size: Custom, aspect 9:16")
check(dlg.linear.isChecked() and not dlg.max_depth.isChecked() and not dlg.max_quality.isChecked(),
      "render switches: linear color on, max depth / quality off")
for values in [(False, False, False), (True, True, True), (True, False, True)]:
    keys = ("max_bit_depth", "max_render_quality", "linear_color")
    old = dict(zip(keys, values))
    legacy = nsm.NewSequenceDialog(w, "Old", 640, 360, 30., old, settings_only=True)
    for dialog in (legacy, dlg):
        switches = (dialog.max_depth, dialog.max_quality, dialog.linear)
        check(all(not c.isEnabled() and "Unavailable" in c.toolTip() for c in switches),
              "unsupported renderer options are marked and disabled")
    check(all(legacy.values()["settings"][k] == v for k, v in old.items()),
          "preserve stored renderer flags")
    legacy.close()
dlg.pformat.setCurrentText("QuickTime")
check(dlg.pcodec.itemText(0) == "Apple ProRes 422 LT", "Video Previews codec follows the format")
dlg.tabs.setCurrentIndex(0)
dlg.select_preset("HD 1080p 25")
dlg.show()
pump()
dlg.grab().save(os.path.join(out, "t4_presets.png"))
dlg.tabs.setCurrentIndex(1)
pump()
dlg.grab().save(os.path.join(out, "t4_settings.png"))
dlg.close()

# --- File > New > Sequence through the dialog
def fill(d):
    d.select_preset("UHD 4K 29.97")
    d.nv.setValue(3)
    d.na.setValue(4)
    d.color.setCurrentText("Rec. 2100 PQ")
    d.name.setText("Main 4K")
    d.accept()
w._seq_dialog_hook = fill
A = pr().seq_id
sid = w.new_sequence_dialog()
pump()
check(sid and pr().seq_id == sid and pr().seq_name == "Main 4K", "a new sequence, opened")
check((pr().width, pr().height, pr().fps) == (3840, 2160, 30) and abs(pr().rate - 29.97) < 1e-9,
      f"size and rate ({pr().width}x{pr().height} {pr().fps} / {pr().rate})")
names = [t.name for t in pr().tracks]
check(names == ["V3", "V2", "V1", "A1", "A2", "A3", "A4"], f"Tracks tab counts ({names})")
check(pr().settings.get("color_space") == "Rec. 2100 PQ" and pr().settings.get("preset") is None,
      "settings kept (a changed preset is Custom)")
check(s.history.labels[s.history.index] == "New Sequence", "one undo step")
p2 = Project.from_dict(pr().to_dict())
check(p2.settings.get("color_space") == "Rec. 2100 PQ" and abs(p2.rate - 29.97) < 1e-9, "settings saved")
w._seq_dialog_hook = lambda d: d.reject()
check(w.new_sequence_dialog() is None and len(pr().sequence_ids()) == 2, "Cancel makes nothing")

# --- Sequence Settings: the Settings tab only, with the saved choices
seen = []
def edit(d):
    seen.append(([d.tabs.tabText(i) for i in range(d.tabs.count())], d.color.currentText(), d.values()["rate"]))
    d.set_rate(25.0)
    d.sample.setCurrentIndex(d.sample.findData(44100))
    d.accept()
w._seq_dialog_hook = edit
w.sequence_settings()
pump()
check(seen and seen[0][0] == ["Settings"] and seen[0][1] == "Rec. 2100 PQ" and abs(seen[0][2] - 29.97) < 1e-9,
      f"Sequence Settings shows the saved settings ({seen})")
check(pr().fps == 25 and pr().rate == 25.0 and pr().settings["sample_rate"] == 44100, "Sequence Settings applies")
s.undo()
pump()
check(abs(pr().rate - 29.97) < 1e-9 and pr().settings["sample_rate"] == 48000, "undo")
w._seq_dialog_hook = None
s.switch_sequence(A)
pump()

# --- Clip Mismatch Warning
B = s.new_sequence("Custom", 640, 360, 25)
asked = []
w._mismatch_hook = lambda m: (asked.append(m), True)[1]
w.insert_paths([src], "overwrite")
pump()
check(len(asked) == 1 and asked[0].width == 1280, "a mismatching first clip asks")
check((pr().width, pr().height, pr().fps, pr().seq_name) == (1280, 720, 30, "Custom"),
      f"Change sequence settings ({pr().width}x{pr().height}@{pr().fps} {pr().seq_name})")
w.insert_paths([src], "overwrite")
check(len(asked) == 1, "only the first clip asks")
s.undo()
s.undo()
s.undo()
pump()
check(not pr().clips and pr().width == 640, f"undo: back to 640x360 ({pr().width}, {len(pr().clips)} clips)")
w._mismatch_hook = lambda m: (asked.append(m), False)[1]
w.insert_paths([src], "overwrite")
check(pr().width == 640 and pr().clips, "Keep existing settings")
s.undo()
w._mismatch_hook = lambda m: (asked.append(m), True)[1]
n = len(asked)
s.new_sequence("Same", 1280, 720, 30)
w.insert_paths([src], "overwrite")
check(len(asked) == n, "a matching clip does not ask")
w._mismatch_hook = None

# the dialog itself; "Always ask" off remembers the answer
md = nsm.ClipMismatchDialog(w, "1280 x 720, 30.00 fps", "640 x 360, 25.00 fps")
check(md.always.isChecked() and md.change_btn.text() == "Change sequence settings"
      and md.keep_btn.text() == "Keep existing settings", "Clip Mismatch Warning dialog")
md.show()
pump()
md.grab().save(os.path.join(out, "t4_mismatch.png"))
md.always.setChecked(False)
md.keep_btn.click()
check(md.change is False and md.result() == QDialog.DialogCode.Accepted, "Keep button")
w.settings.setValue("clip_mismatch", "keep")
s.new_sequence("Fresh", 640, 360, 25)
w.insert_paths([src], "overwrite")
check(pr().width == 640, "a remembered 'keep' is used without asking")
w.settings.remove("clip_mismatch")

s.dirty = False
w.close()
print("FAILS:", len(fails))
for f in fails:
    print("  -", f)
sys.exit(1 if fails else 0)
