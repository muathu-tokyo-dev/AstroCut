"""Screenshot AstroCut UI offscreen with a sample clip. argv: app_dir out_dir [workspace_index...]"""
import os, sys
os.environ["QT_QPA_PLATFORM"] = "offscreen"
sys.path.insert(0, sys.argv[1])
from PyQt6.QtWidgets import QApplication
app = QApplication(sys.argv)
from editor.theme import apply_theme
apply_theme(app)
from editor.mainwindow import MainWindow, WORKSPACES as WS
from editor import ffmpeg_utils as fu

out = sys.argv[2]
src = os.path.join(out, "sample.mp4")
if not os.path.exists(src):
    fu.run([fu.FFMPEG, "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=1280x720:rate=30:duration=8",
            "-f", "lavfi", "-i", "sine=frequency=330:duration=8", "-c:v", "libx264", "-pix_fmt", "yuv420p",
            "-c:a", "aac", "-shortest", src], check=True)
w = MainWindow()
w.resize(1920, 1080)
w.show()
w.s.import_files([src])
clips = w.s.place_media(src, 0.0)
w.s.place_media(src, 8.0)
if os.environ.get("SEL"):
    kind = os.environ["SEL"]
    w.s.select([c.id for c in clips if c.kind == kind], linked=False)
if hasattr(w.s, "structureChanged"):
    w.s.structureChanged.emit()
w.s.set_playhead(3.0)
for _ in range(30):
    app.processEvents()

if os.environ.get("DIALOG"):
    from editor.panels.export import ExportDialog
    d = ExportDialog(w.s.project, out, "sample_export", w.program.view.grab(), w)
    d.resize(960, 520)
    d.show()
    for _ in range(20):
        app.processEvents()
    d.grab().save(os.path.join(out, "ui_export.png"))
    print("dialog")
for n in (sys.argv[3:] or ["1"]):
    try:
        w.set_workspace(WS[int(n)])
    except Exception as ex:
        print("ws err", ex)
    for _ in range(30):
        app.processEvents()
    p = os.path.join(out, f"ui_{n}.png")
    w.grab().save(p)
    print(p)
