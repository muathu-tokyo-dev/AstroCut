"""AstroCut offscreen workflow. argv: app_dir scratch_dir."""
import os
import sys
from pathlib import Path

out = Path(sys.argv[2]) / "out"
out.mkdir(parents=True, exist_ok=True)
os.environ.update(QT_QPA_PLATFORM="offscreen", QT_QPA_FONTDIR=r"C:\Windows\Fonts",
                  ASTROCUT_SETTINGS=str(out / f"test-{os.getpid()}.ini"))
sys.path.insert(0, sys.argv[1])
from PyQt6.QtCore import Qt, QTimer
from PyQt6.QtWidgets import QApplication
from PyQt6.QtTest import QTest
from editor.mainwindow import MainWindow
from editor.theme import apply_theme
from editor.model import Project, Clip

app = QApplication(sys.argv)
apply_theme(app)
w = MainWindow()
w.resize(1560, 920)
w.show()
def pump():
    for _ in range(10):
        app.processEvents()
pump()
s = w.s
p = s.project
src = str(Path(sys.argv[2]) / "sample.mp4")


import shutil
from editor.panels.media_links import inspect_links, apply_links, offline_file
from PyQt6.QtWidgets import QDialog
def copy(folder):
    dest = out / folder / "take.mp4"
    dest.parent.mkdir(exist_ok=True)
    shutil.copyfile(src, dest)
    return str(dest)
a,b,x,y,u,v = [copy(d) for d in ("A","B","newA","newB","proxyA","proxyB")]
s.import_files([a,b])
p.media[a].bin = s.new_bin(name="A")
p.media[b].bin = s.new_bin(name="B")
p.media[a].markers = [{"t":.1,"name":"Here"}]
p.clips.append(Clip("video",p.tracks_of("video")[0].id,0,1,path=a,in_point=.4))
p.subclips.append(dict(path=b,id="two",name="B2",**{"in":.3,"out":1.1}))
s.structure()
for pairs in ([(a,x),(b,x)],[(a,b)]):
    try:
        inspect_links(p,pairs,False)
        assert False
    except ValueError:
        pass
p.media[b].duration += 10
try:
    inspect_links(p,[(a,x),(b,y)],False)
    assert False
except ValueError as ex:
    assert "duration" in str(ex)
p.media[b].duration -= 10
apply_links(s,inspect_links(p,[(a,u),(b,v)],True),True)
from editor.panels.link_media import LinkMediaDialog, find_by_name
from editor import ffmpeg_utils as fu
from PyQt6.QtWidgets import QMessageBox
from unittest.mock import patch
assert not find_by_name(str(out), {"take.mp4"})
p.clips[0].keyframes["opacity"] = [[0,.8],[.5,.6]]
s.select([p.clips[0].id])
nest = s.nest_selected("Sources")
assert nest and nest.seq_ref
p.media[a].offline=True
s.check_offline()
assert w.offline_in_sequence() and p.media[a].proxy == u
dialog = LinkMediaDialog(w,[a])
assert not dialog._look(str(out/"newA"),False) and not dialog.locate(a,b)
dialog.deleteLater()
with patch.object(QMessageBox,"question",return_value=QMessageBox.StandardButton.No) as ask:
    w.export_video()
    assert "Attached proxies" in ask.call_args.args[2]
w.project_panel.grab().save(str(out/"before46.png"))
apply_links(s,inspect_links(p,[(a,x),(b,y)],False),False)
assert p.media[x].bin=="A" and p.media[y].bin=="B" and p.media[y].proxy==v
child=Project.from_dict(p.to_dict()).nest_project(nest).clips[0]
assert child.keyframes["opacity"]==[[0,.8],[.5,.6]]
assert p.media[x].markers[0]["name"]=="Here" and child.path==x
assert child.in_point==.4 and p.subclips[0]["path"]==y
assert not w.offline_in_sequence()
w.poll_offline()
for _ in range(150):
    if x in w.assets.thumbs and x in w.assets.waves:
        break
    QTest.qWait(50)
assert w.assets.waves[x].max()>.05
w.renderer.clear()
replacement = str(out/"red.mp4")
fu.run([fu.FFMPEG,"-v","error","-y","-f","lavfi","-i","color=red:s=1280x720:r=30:d=8",
        "-f","lavfi","-i","anullsrc=r=44100:cl=mono","-shortest","-c:v","libx264","-preset","ultrafast",
        "-c:a","aac",replacement],check=True)
os.replace(replacement,x)
with patch.object(w.previews,"invalidate",wraps=w.previews.invalidate) as invalid:
    w.poll_offline()
    assert invalid.called
assert w.assets._generation[x]==1
w.assets._on_wave(x,0,"stale",0)
assert not isinstance(w.assets.waves.get(x),str)
for _ in range(100):
    if x in w.assets.thumbs and x in w.assets.waves:
        break
    QTest.qWait(50)
assert x in w.assets.thumbs and x in w.assets.waves
assert w.assets.waves[x].max()<.001
color=w.assets.thumbs[x].toImage().pixelColor(40,40)
assert color.red()>230 and color.green()<20
s.undo()
assert a in s.project.media and b in s.project.media
s.redo()
assert x in s.project.media and y in s.project.media
QTimer.singleShot(50,lambda: QApplication.activeModalWidget().accept())
offline_file(w.project_panel)
assert any(m.offline and m.label=="Offline Video" for m in s.project.media.values())
w.project_panel.grab().save(str(out / "links.png"))
s.dirty=False
w.close()
print("FAILS: 0")
