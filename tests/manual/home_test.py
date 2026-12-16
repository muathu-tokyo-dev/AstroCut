"""Home screen flow test, isolated settings. argv: app_dir out_dir"""
import os, sys, shutil, time, json
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = r"C:\Windows\Fonts"
app_dir, out = sys.argv[1], sys.argv[2]
sandbox = os.path.join(out, "home_sandbox")
shutil.rmtree(sandbox, ignore_errors=True)
os.makedirs(sandbox)
sys.path.insert(0, app_dir)
from editor import ffmpeg_utils as fu  # resolve ffmpeg before LOCALAPPDATA is redirected
os.environ["LOCALAPPDATA"] = os.path.join(sandbox, "appdata")
os.environ["ASTROCUT_SETTINGS"] = os.path.join(sandbox, "settings.ini")
from PyQt6.QtWidgets import QApplication
app = QApplication(sys.argv)
from editor.theme import apply_theme
apply_theme(app)
from editor import recent, home
from editor.app import AppController
from editor import ffmpeg_utils as fu

def pump(n=30):
    for _ in range(n):
        app.processEvents()

fails = []
def check(cond, msg):
    print(("PASS " if cond else "FAIL ") + msg)
    if not cond:
        fails.append(msg)

src = os.path.join(os.path.dirname(out), "sample.mp4")
if not os.path.exists(src):
    fu.run([fu.FFMPEG, "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=1280x720:rate=30:duration=8",
            "-f", "lavfi", "-i", "sine=frequency=330:duration=8", "-c:v", "libx264", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-shortest", src], check=True)

# legacy migration
recent.settings().setValue("recent", [os.path.join(sandbox, "old one.hcproj")])
check(len(recent.load()) == 1 and recent.load()[0]["name"] == "old one", "legacy 'recent' list migrated")
recent.remove(os.path.join(sandbox, "old one.hcproj"))

# names
check(home.validate_name("") != "", "empty name rejected")
check(home.validate_name("a:b") != "", "forbidden char rejected")
check(home.validate_name("CON") != "", "reserved name rejected")
check(home.validate_name("trail.") != "", "trailing dot rejected")
check(home.validate_name("Phim Tết 2027") == "", "unicode name accepted")

ctl = AppController()
ctl.start(["main.py"])
pump()
h = ctl.home
check(h is not None and h.isVisible() and ctl.win is None, "home shown first, editor not created")
check(h.stack.currentWidget() is h.empty, "empty state with no projects")
h.grab().save(os.path.join(out, "home_empty.png"))

d = home.NewProjectDialog(h)
check(d.name.text().startswith("Untitled Project"), "default name " + d.name.text())
check(d.location.text().endswith("AstroCut Projects"), "default location " + d.location.text())
check(d.size.currentData() == (1920, 1080) and d.fps.currentData() == 30, "defaults 1080p / 30 fps")
d.name.setText("bad|name")
check(not d.create.isEnabled() and d.error.text(), "invalid name disables Create")
d.name.setText("Untitled Project 1")
d.location.setText(os.path.join(sandbox, "Projects"))
d.drop.add([src])
pump()
d.resize(600, 560)
d.show(); pump()
d.grab().save(os.path.join(out, "home_newdialog.png"))
d._accept()
data = d.result_data
d.close()

ctl.create_project(dict(data, copy=True, place=True, name="Trip Vlog",
                        folder=os.path.join(sandbox, "Projects", "Trip Vlog"),
                        path=os.path.join(sandbox, "Projects", "Trip Vlog", "Trip Vlog.hcproj")))
pump()
w = ctl.win
p1 = os.path.join(sandbox, "Projects", "Trip Vlog", "Trip Vlog.hcproj")
check(os.path.exists(p1), "project file created in its own folder")
check(os.path.exists(os.path.join(sandbox, "Projects", "Trip Vlog", "Media", "sample.mp4")), "media copied")
check(w.isVisible() and not h.isVisible(), "editor shown, home hidden")
check(len(w.s.project.clips) == 2 and not w.s.dirty, "media placed on timeline and saved")
check(w.current_workspace if hasattr(w, "current_workspace") else True, "workspace")
e = recent.find(recent.load(), p1)
check(e and e.get("thumb") and os.path.exists(e["thumb"]), "thumbnail cached")
check(e and abs(e.get("duration", 0) - 8.0) < 0.2 and e.get("width") == 1920, "meta stored")

# second project, no media, 720p
ctl.create_project({"name": "Podcast Ep 12", "folder": os.path.join(sandbox, "Projects", "Podcast Ep 12"),
                    "path": os.path.join(sandbox, "Projects", "Podcast Ep 12", "Podcast Ep 12.hcproj"),
                    "width": 1280, "height": 720, "fps": 25, "media": [], "place": True, "copy": False})
pump()
check(w.s.project.width == 1280 and w.s.project.fps == 25, "second project settings applied")
w.back_to_start()
pump()
check(h.isVisible() and not w.isVisible(), "Back to Start Screen returns home")
check(h.model.rowCount() == 2, "two recent projects listed")

# missing + pinned + old entry
gone = os.path.join(sandbox, "Projects", "Wedding Teaser.hcproj")
recent.touch(gone, duration=95.0, width=3840, height=2160, fps=24)
recent.update(gone, last_opened=time.time() - 3 * 86400)
recent.set_pinned(p1, True)
# autosave newer than project
w.open_project(p1, confirm=False)
w.s.dirty = True
w._autosave()
os.utime(recent.autosave_path(p1), (time.time() + 5, time.time() + 5))
w.s.dirty = False
w.back_to_start()
pump()
check(h.model.index(0, 0).data(home.ENTRY)["path"] == p1, "pinned first")
check(h.recovery.isVisible(), "autosave recovery bar shown")
h.grab().save(os.path.join(out, "home_grid.png"))
h.btn_list.setChecked(True)
pump()
h.grab().save(os.path.join(out, "home_list.png"))
h.btn_grid.setChecked(True)
h.search.setText("podc")
pump()
check(h.model.rowCount() == 1, "search filters as you type")
h.search.setText("zzz")
pump()
check(h.stack.currentWidget() is h.empty and "match" in h.empty.title.text().lower(), "no-match state")
h.search.setText("")
for i, (label, key) in enumerate(h.SORTS):
    h.sort.setCurrentIndex(i)
    pump(2)
names = [h.model.index(r, 0).data(home.ENTRY)["name"] for r in range(h.model.rowCount())]
check(names[0] == "Trip Vlog", "pinned stays first under any sort: " + ", ".join(names))
h.sort.setCurrentIndex(0)

# recovery -> opens autosave dirty
h._open_autosave()
pump()
check(w.isVisible() and w.s.dirty and w.s.path == p1, "Open Autosave restores into original path, dirty")
w.save_project()
check(not os.path.exists(recent.autosave_path(p1)), "saving removes stale autosave")
w.back_to_start()
pump()
check(not h.recovery.isVisible(), "recovery bar gone after save")

# remove from list keeps file
recent.remove(p1)
h.refresh()
check(os.path.exists(p1) and h.model.rowCount() == 2, "remove from list keeps file")
recent.touch(p1)

# relocate missing
recent.relocate(gone, p1 + ".x")  # path does not exist either; just checks rename in list
check(recent.find(recent.load(), p1 + ".x") is not None, "relocate updates path")
recent.remove(p1 + ".x")

# startup with argv skips home
ctl2 = AppController()
ctl2.start(["main.py", p1])
pump()
check(ctl2.home is None and ctl2.win.isVisible(), "argv .hcproj skips home")
ctl2.win.s.dirty = False
ctl2.win.close()

# show_home false -> editor directly
recent.settings().setValue("show_home", "false")
ctl3 = AppController()
ctl3.start(["main.py"])
pump()
check(ctl3.home is None and ctl3.win.isVisible(), "'show at startup' off opens editor")
recent.settings().setValue("show_home", "true")

print("FAILS:", len(fails))
