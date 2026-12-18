"""P-20: Project Manager. argv: app_dir scratch_dir"""
import os, sys
os.environ["QT_QPA_PLATFORM"] = "offscreen"
os.environ["QT_QPA_FONTDIR"] = r"C:\Windows\Fonts"
app_dir, scratch = sys.argv[1], sys.argv[2]
out = os.path.join(scratch, "out")
os.makedirs(out, exist_ok=True)
os.environ["ASTROCUT_SETTINGS"] = os.path.join(out, "p20_settings.ini")
sys.path.insert(0, app_dir)
sys.stdout.reconfigure(encoding="utf-8")
from PyQt6.QtCore import QPoint, Qt
from PyQt6.QtWidgets import QApplication
app = QApplication(sys.argv)
from editor.theme import apply_theme
apply_theme(app)
from editor.model import Project

fails = []
def check(c, m):
    print(("PASS " if c else "FAIL ") + m)
    if not c:
        fails.append(m)


from pathlib import Path
from tempfile import TemporaryDirectory
from PyQt6.QtTest import QTest
from PyQt6.QtGui import QImage
from editor.model import Clip, MediaInfo, asdict
from editor.panels.project_manager import ProjectManager
from editor.packaging import plan, collect, sources
import time


def wait():
    end = time.monotonic() + 20
    while dlg.worker and time.monotonic() < end:
        QTest.qWait(10)
    assert not dlg.worker, "Worker timed out"
    print(dlg.note.text(), dlg.summary.text())


with TemporaryDirectory(dir=out) as tmp:
    root = Path(tmp)
    original = root / "Source"
    original.mkdir()
    p = Project()
    a, b, unused, proxy = [str(original / d / "shot.png") for d in ("A", "B", "C", "Proxy")]
    for i, path in enumerate((a, b, unused, proxy)):
        Path(path).parent.mkdir()
        img = QImage(16, 16, QImage.Format.Format_RGB32)
        img.fill(0xff000000 + i)
        assert img.save(path)
        if path != proxy:
            p.media[path] = MediaInfo(path, "image", 2, 16, 16, bin="Stills")
    p.media[a].proxy = proxy
    p.bins = ["Stills"]
    p.subclips = [{"path": b, "id": "child", "name": "Part", "in": 0, "out": 1}]
    p.freeform = {b: [3, 4], unused: [9, 9]}
    lut, take = str(original / "Grade.cube"), str(original / "Take.wav")
    for name in (lut, take):
        Path(name).write_bytes(b"fixture")
    nested = p.add_sequence("Nested")
    skip = p.add_sequence("Other")
    t = p.tracks_of("video")[0].id
    p.packed[nested]["clips"] = [asdict(Clip("image", t, 0, 2, path=b, lumetri={"lut": lut}))]
    p.packed[skip]["clips"] = [asdict(Clip("image", t, 0, 2, path=unused))]
    p.clips = [Clip("image", t, 0, 2, path=a, label=a),
               Clip("nest", t, 2, 2, seq_ref=nested),
               Clip("audio", p.tracks_of("audio")[0].id, 0, 1, path="syn:tone:1000:-18"),
               Clip("audio", p.tracks_of("audio")[0].id, 1, 1, path=take, takes=[take])]
    before = p.to_dict()
    dlg = ProjectManager(p, str(root / "Dự án.hcproj"))
    dlg.show()
    QTest.qWait(30)
    QTest.mouseClick(dlg.tree.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.ShiftModifier,
                     QPoint(10, dlg.tree.visualItemRect(dlg.items()[0]).center().y()))
    check(not dlg.selected(), "Shift-click clears every sequence")
    check(not dlg.ok.isEnabled(), "empty selection blocked")
    QTest.mouseClick(dlg.tree.viewport(), Qt.MouseButton.LeftButton, Qt.KeyboardModifier.NoModifier,
                     QPoint(10, dlg.tree.visualItemRect(dlg.items()[0]).center().y()))
    check(dlg.selected() == [p.seq_id], "ordinary click selects one after Shift-click")
    dlg.proxies.click()
    dlg.calculate.click()
    wait()
    check("5 file" in dlg.summary.text() and len(list(root.iterdir())) == 1, "calculate without writes")
    dlg.ok.click()
    wait()
    output = dlg.output
    assert output
    check(before == p.to_dict(), "original unchanged")
    check("Media/" in output.read_text(encoding="utf8"), "relative links")
    dlg.close()
    data, files = plan(before, [skip], False, False)
    check(len(files) == 3 and data["active"] == skip and not data["media"]["Media/shot.png"]["proxy"],
          "include unused without proxies, activate remaining sequence")
    other = collect(data, files, root, "Dự án", lambda: False, lambda *_: None)
    check(other != output and output.exists(), "unique destination")
    cancelled = []
    try:
        collect(data, files, root, "Cancelled", lambda: bool(cancelled), lambda *_: cancelled.append(True))
    except InterruptedError:
        pass
    check(cancelled and not list(root.glob(".astrocut-*")) and not (root / "Copied_Cancelled").exists(),
          "cancel during copy cleans staging")
    original.rename(root / "Offline")
    try:
        plan(before, [skip])
        check(False, "offline detection")
    except ValueError as exc:
        check("Link Media" in str(exc), "offline guidance")
    for name in ("Moved", "Moved again"):
        dest = root / name
        output.parent.rename(dest)
        output = dest / output.name
        loaded = Project.load(str(output))
        check(set(loaded.sequence_ids()) == {nested, p.seq_id}, "nested closure only")
        check(len(loaded.media) == 2 and len(set(sources(loaded.to_dict()))) == 5 and
              all(Path(x).is_file() and Path(x).parent == dest / "Media" for x in sources(loaded.to_dict())),
              "all selected dependencies local")
        left = loaded.clips[0].path
        right = loaded.packed[nested]["clips"][0]["path"]
        check(QImage(left).pixel(0, 0) != QImage(right).pixel(0, 0) and loaded.clips[0].label == a,
              "same name different media, text untouched")
        check(loaded.subclips[0]["path"] == right and loaded.freeform == {right: [3, 4]}
              and loaded.media[left].bin == "Stills" and loaded.clips[-1].takes == [loaded.clips[-1].path],
              "subclip, layout, bin and take")
        loaded.save(str(output))

print("FAILS:", len(fails))
sys.exit(bool(fails))
