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


from editor import ffmpeg_utils as fu,clip_tools,queue_store,export_qc,export_previews
from editor.panels.export import ExportJob
from editor.panels.export_dialog import ExportDialog
from editor.panels.media_links import review_sources
import numpy as np
from types import SimpleNamespace
out=out/"p74"
out.mkdir()
p.width,p.height=320,180
def media(name,color,freq,rate=30,par="1/1",channels=1):
    target=str(out/(name+".mp4"))
    fu.run([fu.FFMPEG,"-v","error","-f","lavfi","-i",f"color=c={color}:s=160x90:r={rate}:d=2",
            "-f","lavfi","-i",f"sine=frequency={freq}:duration=2","-ac",str(channels),
            "-vf","setsar="+par,"-c:v","libx264","-c:a","aac",target],check=True)
    return target
a=s.ensure_media(media("original","red",440))
b=s.ensure_media(media("other","green",220))
proxy=media("proxy","blue",880)
a.proxy=proxy
clips=[Clip("video","",0.,2.,path=x.path) for x in (a,b)]
sid=clip_tools.merge(s,clips,"In Points",clips[1],0,"Interview","",multicam=True,master=clips[0])
c=s.place_sequence(sid,0.)
s.structure()
assert c.camera==1
s.select([x.id for x in p.clips])
assert s.nest_selected("Show")
w._toggle_proxy(True)
d=ExportDialog(p,str(out),"Review",parent=w)
assert not d.collect()["use_proxies"]
d.use_proxies.click()
assert d.collect()["use_proxies"] and not d.use_previews.isEnabled()
assert "Proxy Review" in d.summary_text()
d.reject()
paths,lines=review_sources(p)
assert set(paths)=={a.path} and any(b.path in line for line in lines)
st=dict(format="mp4_h264",size=(320,180),fps=30,range=(0.,.4),video=True,audio=True,
        out=str(out/"review.mp4"),captions="burn",use_proxies=True)
assert "Proxy" in export_previews.reason(p,st,st["size"])
assert proxy in queue_store.dependencies(p,st)
assert proxy not in queue_store.dependencies(p,{**st,"use_proxies":False})
q=out/"review.json"
queue_store.save(q,[SimpleNamespace(pd=p.to_dict(),st=st,state="Waiting",stamp=None,report_rows=[],sources=None)])
pr,restored,_=queue_store.load(q)[0]
assert restored["use_proxies"]
def run(pr,settings,success=True):
    job=ExportJob(pr.to_dict(),settings)
    status=[]
    job.done.connect(lambda ok,msg:status.append((ok,msg)))
    job.run()
    assert status[0][0]==success,status
    if not success:
        return status[0][1]
    def decode(*opts):
        return fu.run([fu.FFMPEG,"-v","error","-i",status[0][1],*opts,"-"],check=True).stdout
    pic=np.frombuffer(decode("-an","-f","rawvideo","-pix_fmt","rgb24"),np.uint8).reshape(-1,180,320,3)
    buf=decode("-vn","-f","s16le")
    assert max(np.frombuffer(buf,"<i2"))>100
    return pic[:,90,160,:],buf
r,sound=run(p,dict(st,use_proxies=False,out=str(out/"master.mp4")))
blue,audio=run(pr,restored)
assert (r[:,0]>230).all() and (blue[:,2]>230).all() and audio==sound
assert "Proxy Review" in str(export_qc.inspect_streams(st,{}))
for path,reason in [(media("badpar","blue",880,par="4/3"),"pixel aspect ratio"),
                    (media("badrate","blue",880,rate=24),"frame rate"),
                    (media("badlayout","blue",880,channels=2),"audio layout")]:
    a.proxy=path
    assert reason in run(p,st,False)
a.proxy=proxy
a.offline=True
assert "originals" in run(p,st,False)
a.offline=False
Path(proxy).rename(out/"moved.mp4")
run(p,st,False)
print("Matched original audio and",len(blue),"marked frames in nested multicam")
s.dirty=False
w.close()
print("FAILS: 0")
