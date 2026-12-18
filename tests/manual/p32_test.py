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
from editor import ffmpeg_utils as fu, packaging
from editor.panels.delivery import Batch,MediaCache,preflight,batch_jobs
from editor.panels.project_manager import ProjectManager
from editor.panels.export import ExportDialog
from editor.model import new_id
from PyQt6.QtWidgets import QPushButton
import tempfile
work=Path(tempfile.mkdtemp(dir=out))
m=s.ensure_media(src)
p.width,p.height=320,180
made=s.place_media(src,0.,in_point=.5,out_point=1.5)
assert not preflight(p)
text=Clip("text",p.tracks_of("video")[0].id,0.,1.,text="A",font_family="Missing Type 123xyz")
p.clips.append(text)
assert any("Missing font" in msg for msg in preflight(p))
dlg=ExportDialog(p,str(work),"demo",None)
assert dlg.warnings
p.clips.remove(text)
from editor.panels.delivery import PreflightScan,PreflightDialog
scan=PreflightDialog(dlg)
scan.start()
for _ in range(300):
    QTest.qWait(40)
    if not scan.worker.isRunning():
        break
assert not scan.worker.isRunning()
pump()
assert "Scan failed" not in scan.text.toPlainText() and "True peak" in scan.text.toPlainText(), scan.text.toPlainText()
dark=Project()
dark.clips=[Clip("color",dark.tracks_of("video")[0].id,.2,1.2,fill="#000000")]
rows=[]
job=PreflightScan(dark,dict(format="mp4_h264",size=(320,180),range=(0.,1.4),fps=24.,audio=True))
job.completed.connect(rows.extend)
job.run()
for token in ("Video gap","Black video","Silence"):
    assert any(token in msg for msg in rows),rows
child=Project.from_dict(p.to_dict())
child.media[m.path].offline=True
sequence=child.add_sequence("Parent")
child.switch(sequence)
child.clips.append(Clip("nest",child.tracks_of("video")[0].id,0.,1.,seq_ref=p.seq_id))
assert any("Nested media offline" in msg for msg in preflight(child))
m.proxy=src
cache=MediaCache(w)
cache.tree.topLevelItem(0).setSelected(True)
cache.detach()
assert not m.proxy and Path(src).is_file()
p.item_labels[m.path]="Blue"
source=p.to_dict()
data,files=packaging.plan(source,[p.seq_id])
prj=packaging.collect(data,files,work,"Trim",lambda:False,lambda *_:None,handles=2)
assert p.to_dict()==source
sub=Project.load(str(prj))
media=next(iter(sub.media.values()))
assert media.vcodec=="prores" and media.has_audio and media.duration<m.duration
assert media.path.endswith(".mov") and Path(media.path).is_file()
assert sub.item_labels[media.path]=="Blue"
assert abs(sub.clips[0].in_point-2/m.fps)<1/m.fps+.001
assert abs(sub.duration()-1)<.001
manager=ProjectManager(p,str(work/"Original.hcproj"),w)
manager.transcode.click()
assert manager.handles.isEnabled() and not manager.proxies.isEnabled()
manager.show()
pump()
manager.grab().save(str(out/"manager32.png"))
manager.reject()
sid=s.duplicate_sequences([p.seq_id])[0]
p.seq_meta(sid)["name"]=p.seq_name
batch=Batch(w)
assert batch.tree.topLevelItemCount()==2
batch.show()
pump()
batch.grab().save(str(out/"batch32.png"))
batch.reject()
original=work/(p.seq_name+".wav")
original.write_bytes(b"KEEP")
jobs=batch_jobs(p,[p.seq_id,sid],str(work),"wav",False,set())
assert len(jobs)==2 and len({j["out"] for _,j in jobs})==2
def wait():
    for _ in range(600):
        QTest.qWait(50)
        if not w.queue.busy():
            return
    raise AssertionError("timeout")
for pr,settings in jobs:
    w.queue.add(pr,settings)
wait()
assert original.read_bytes()==b"KEEP" and all(Path(j["out"]).stat().st_size>1000 for _,j in jobs)
failed=dict(jobs[0][1],out=str(work/"later"/"retry.wav"))
w.queue.add(p,failed)
wait()
assert not Path(failed["out"]).exists()
Path(failed["out"]).parent.mkdir()
button=next(b for b in w.queue.findChildren(QPushButton) if b.text()=="Retry" and not b.isHidden())
button.click()
wait()
assert Path(failed["out"]).stat().st_size>1000
s.dirty = False
w.close()
print("FAILS: 0")
