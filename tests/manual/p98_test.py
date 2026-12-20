"""P-98. Large metadata-only catalog plus 50 generated, same-named sources."""
import os
import sys
import csv
import time
from pathlib import Path
from unittest.mock import patch
import numpy as np
from PyQt6.QtGui import QDropEvent, QImage, QColor
from PyQt6.QtCore import Qt, QPointF
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication
out = Path(sys.argv[2])/"out"/"p98"
out.mkdir(exist_ok=True)
os.environ["ASTROCUT_SETTINGS"] = str(out/"catalog.ini")
from editor import ffmpeg_utils as fu
from editor.model import MediaInfo, Clip
from editor.mainwindow import MainWindow
from editor.panels.project_panel import ROLE_PATH
from editor.timeline import HEADER_W
from editor.theme import apply_theme

app = QApplication(sys.argv)
apply_theme(app)
w = MainWindow()
w.resize(1366,768)
w.show()
QTest.qWait(100)
s, pp = w.s, w.project_panel
p = s.project
src = str(Path(sys.argv[2])/"sample.mp4")
p.media[src] = fu.probe(src)
p.clips.append(Clip("video",p.tracks_of("video")[0].id,0.,8.,path=src))
s.structure()
paths = []
for i in range(50):
    path = out/str(i)/"same.png"
    path.parent.mkdir()
    im = QImage(32,18,QImage.Format.Format_RGB32)
    im.fill(QColor(i*5, 111, 22))
    assert im.save(str(path))
    m = MediaInfo(str(path),"image",1.,32,18,label=f"Test {i:02}")
    p.media[m.path] = m
    w.assets.request(m)
    paths.append(m.path)
p.media[src].proxy = src
pp.rebuild()
from editor.panels.project_panel import ROLE_PROXY, VIEW_ICON, VIEW_LIST
pp.set_view(VIEW_ICON)
assert dict(pp._view_items(pp.grid))[src].data(ROLE_PROXY) == "Attached"
p.media[src].proxy = str(out/"missing.mp4")
pp.rebuild()
assert dict(pp._view_items(pp.grid))[src].data(ROLE_PROXY) == "Missing"
pp.set_view(VIEW_LIST)
p.media[src].proxy = ""
md = pp.mime_for([paths[17]])
def drop(x,y):
    return QDropEvent(QPointF(x,y), Qt.DropAction.CopyAction, md, Qt.MouseButton.LeftButton,
                      Qt.KeyboardModifier.NoModifier)
ev = drop(40,20)
w.source.dropEvent(ev)
QTest.qWait(100)
assert ev.isAccepted() and w.source.media.path == paths[17]
cv = w.timeline
tr, y, h = next((t,y,h) for t,y,h in cv.rows() if t.kind=="video")
ev = drop(HEADER_W+60,y+h/2)
cv.dropEvent(ev)
QTest.qWait(100)
assert ev.isAccepted() and any(c.path == paths[17] for c in p.clips)
# Queue reorder and late poster completion, without external reads.
from editor.panels.project_panel import Assets
assets = Assets()
with patch.object(assets.pool, "submit") as submit:
    for path in paths[:6]:
        assets.request(MediaInfo(path, "video", 3.))
    assert submit.call_count == 2
    assets.prioritize([paths[5]])
    assets._next_thumb()
    assert submit.call_args.args[1] == paths[5]
    path = paths[0]
    ticket = assets._tickets[path]
    assets.refresh_poster(MediaInfo(path, "video", 3.,poster=2.))
    assets._on_thumb(path,paths[1],ticket)
    assert path not in assets.thumbs
    assets._on_thumb(path,path,assets._tickets[path])
    assert path in assets.thumbs
assets.shutdown()
assets._on_thumb(paths[1],paths[1],1)
assert not assets._pending and paths[1] not in assets.thumbs
# Virtual entries have no underlying files. Keep file replacement polling out of the input measurement.
w.offline_timer.stop()
for i in range(5000):
    path = str(out/f"virtual{i}"/"metadata.mp4")
    p.media[path] = MediaInfo(path,"video",4.,320,180,label=f"Clip {i:04}",scene=f"Find {i:04}")
key = paths[17]
p.media[key].scene = " ".join(f"find {i:04}" for i in range(20))
rows = []
clock = time.perf_counter
begin = clock()
pp.rebuild()
app.processEvents()
rows.append(["first",0,(clock()-begin)*1000])
assert pp.tree.topLevelItemCount() >= 5050
pp._select_keys([key])
w.grab().save(str(out/"list.png"))
w.s.set_playhead(0.)
w._begin(False)
QTest.qWait(80)
latency = []
with patch.object(pp,"_rebuild_now",wraps=pp._rebuild_now) as builds:
    for i in range(20):
        begin = clock()
        pp.search.setText(f"find {i:04}")
        latency.append((clock()-begin)*1000)
        rows.append(["input",i,latency[-1]])
        app.processEvents()
    QTest.qWait(200)
    print("first ms",rows[0][2],"input p95",np.percentile(latency,95),"builds", builds.call_count, flush=True)
    assert pp.selected_keys() == [key]
    rows.append(["filter builds",builds.call_count,0])
    assert builds.call_count == 1 and w.playing and w.s.playhead > 0
w.stop()
pp.search.clear()
QTest.qWait(140)
pp._select_keys([key])
with patch.object(pp,"_rebuild_now",wraps=pp._rebuild_now) as builds:
    begin = clock()
    assert pp.apply_rename(key,"Đổi tên 17")
    QTest.qWait(80)
    rows.append(["rename builds", builds.call_count, (clock()-begin)*1000])
    print("rename",rows[-1], flush=True)
    assert builds.call_count == 0 and pp.selected_keys() == [key]
for path in paths:
    w.assets.updated.emit(path)
items = dict(pp._view_items(pp.tree))
assert items[key].text(0) == "Đổi tên 17"
for i,path in enumerate(paths):
    assert items[path].icon(0).pixmap(16,9).toImage().pixelColor(4,4).red() == i*5
if os.getenv("ASTROCUT_P98_AB") == "1":
    import subprocess
    import types
    old = types.ModuleType("editor.panels.pre98")
    old.__package__ = "editor.panels"
    ref = "b84bd3a" if os.getenv("ASTROCUT_P116_AB") == "1" else "d8b7657"
    code = subprocess.check_output(["rtk","proxy","git","show",ref+":editor/panels/project_panel.py"])
    exec(compile(code,ref+"/editor/panels/project_panel.py","exec"),old.__dict__)
    from editor.session import Session
    for pair, order in enumerate(("AB","BA","AB","BA")):
        for mode in order:
            session = Session()
            session.project = p
            panel = (old.ProjectPanel if mode == "A" else type(pp))(session,w.assets)
            panel.resize(480,420)
            panel.show()
            app.processEvents()
            begin = clock()
            panel.rebuild()
            app.processEvents()
            rows.append([mode+" first", pair, (clock()-begin)*1000])
            start = clock()
            for i in range(20):
                begin = clock()
                panel.search.setText(f"find {i:04}")
                rows.append([mode+" input",pair,(clock()-begin)*1000])
                app.processEvents()
            QTest.qWait(180)
            rows.append([mode+" settled",pair,(clock()-start)*1000])
            assert panel.tree.topLevelItemCount() == 2
            panel.close()
            panel.deleteLater()
            QTest.qWait(20)
with (out/"project.csv").open("w",encoding="utf8",newline="") as f:
    csv.writer(f).writerows([["stage","index/count","ms"],*rows])
print("PASS visible priority, poster tickets, close, 50 sources, rename, filters, two drops")
s.dirty = False
w.close()
print("FAILS: 0")
