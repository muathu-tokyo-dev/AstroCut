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



from editor import transcript as tx
from editor.model import Track, make_srt
from editor.export_settings import caption_cues
from unittest.mock import patch
from copy import deepcopy
panel=w.text_panel
audio=Clip("audio",p.tracks_of("audio")[0].id,0.,4.,path=src)
p.clips.append(audio)
s.structure()
panel.set_transcript(tx.from_segments([(0,4,"",[(0.,.6,"Xin"),(1.,1.6,"chao"),(1.8,2.2,"bạn"),(3.,3.8,"nhé")])]))
panel.select_words(1,1)
with patch("PyQt6.QtWidgets.QInputDialog.getText",return_value=("chào",True)):
    panel.edit_word()
def words():
    return [(a,v) for _,_,a,_,v in tx.flat(s.project.transcript)]
assert words()[1]==(1.,"chào")
assert s.razor(2.,[audio])
assert len(words())==4 and not p.transcript_stale()
p.in_point,p.out_point=0.,.5
assert s.extract()
assert words()[0]==(.5,"chào") and len(words())==3
s.undo()
assert len(words())==4
s.redo()
p=s.project
assert words()[0]==(.5,"chào")
clip=p.clips_on(audio.track_id)[0]
copy=deepcopy(clip)
copy.id="copy"
copy.start=5.
p.clips.append(copy)
s.structure()
assert words()[-1]==(5.5,"chào")
copy.path=src+".replaced"
s.structure()
assert p.transcript_stale() and not panel.review.isHidden()
panel.review_changes()
assert s.playhead==5.
panel.keep_current()
assert not p.transcript_stale()
copy.speed=1.5
s.structure()
assert p.transcript_stale()
s.undo()
p=s.project
p.clips.clear()
p.transcript=[]
inner=Clip("audio",audio.track_id,0.,3.,path=src)
from dataclasses import asdict
sid=p.add_sequence("Speech",{"tracks":[asdict(p.track(audio.track_id))],"clips":[asdict(inner)]})
nested=Clip("audio",audio.track_id,0.,3.,seq_ref=sid)
p.clips.append(nested)
panel.set_transcript(tx.from_segments([(0,3,"Đã sửa")]))
assert "Estimated" in panel.view.toPlainText()
p.seq_data(sid)["clips"][0]["in_point"]=1.
s.structure()
assert p.transcript_stale() and words()[0][1]=="Đã"
cap=Track("caption","Captions")
p.tracks.append(cap)
c=Clip("text",cap.id,0.,3.,text="Tiếng Việt",font_size=85)
p.clips.append(c)
panel.from_captions()
assert not p.transcript_stale() and c.font_size==85
assert "00:00:00,000 --> 00:00:01,000\nTiếng Việt" in make_srt(caption_cues(p,1.,2.))
assert not Project.from_dict(p.to_dict()).transcript_stale()

s.dirty=False
w.close()
print("FAILS: 0")
