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



from editor.model import Track
from editor import transcript
from editor.panels.delivery import preflight
from editor.render import Renderer
p.width,p.height=320,180
m,v=p.tracks_of("video")
c=Clip("color",v.id,0.,2.,fill="#ff0000",track_matte=dict(track=m.id))
p.clips=[c,Clip("color",m.id,0.,2.,fill="#ffffff",opacity=.5)]
for name in ("VI","EN"):
    tr=Track("caption",name)
    p.tracks.append(tr)
    p.clips.append(Clip("text",tr.id,0.,1.,text="Xin chào"))
p.transcript=transcript.from_captions(p.clips[2:])
p.transcript[0]["words"][0][2]="Chữ"
p.mark_transcribed(True)
s.structure()
def check(pr):
    r=Renderer(export=True)
    im,px=r.render(pr,1.5,320,180)
    assert px[90,160,:3].tolist()==[0,0,127]
    r.clear()
    assert not preflight(pr) and not pr.transcript_stale()
    assert pr.transcript[0]["words"][0][2]=="Chữ"
check(p)
original=p.seq_id
s.select([c.id])
assert s.nest_selected() is None
s.copy_selection()
v.targeted=False
m.targeted=True
s.paste()
assert len(p.clips)==4
sid=s.duplicate_sequences([original])[0]
s.undo()
assert sid not in s.project.sequence_ids()
s.redo()
p=s.project
s.switch_sequence(sid)
check(p)
p.tracks[0],p.tracks[1]=p.tracks[1],p.tracks[0]
check(p)
p.save(str(out/"dup.hcproj"))
check(Project.load(str(out/"dup.hcproj")))
p.clips[2].text="Changed"
assert p.transcript_stale()
a,b=s.duplicate_sequences([sid,original])
s.switch_sequence(a)
assert p.transcript_stale()
s.switch_sequence(b)
check(p)
s.switch_sequence(original)
check(p)
s.select([x.id for x in p.clips])
inner=s.nest_selected()
assert inner and not s.unnest(inner)
s.select([inner.id])
outer=s.nest_selected()
assert outer
copy=s.duplicate_sequences([original])[0]
s.switch_sequence(copy)
assert p.clips[0].seq_ref==outer.seq_ref and not preflight(p)
s.switch_sequence(b)
p.clips[0].track_matte["track"]="absent"
broken=s.duplicate_sequences([b])[0]
s.switch_sequence(broken)
assert any("track matte" in issue for issue in preflight(p))

s.dirty=False
w.close()
print("FAILS: 0")
