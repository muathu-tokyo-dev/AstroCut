"""Mouse seeks must agree with the displayed frame and keep linked audio in sync."""
import json
import os
import sys
from pathlib import Path

import cv2
import numpy as np
from PyQt6.QtCore import QPoint, Qt
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication

assert os.environ.get("ASTROCUT_CPU_RUNNER") == "1"
root = Path(sys.argv[2])
out = root / "out"
os.environ["ASTROCUT_SETTINGS"] = str(out / "frame_seek.ini")
from editor import ffmpeg_utils as fu
from editor.mainwindow import MainWindow
from editor.model import Project
from editor.panels.export import ExportJob
from editor.timeline import HEADER_W

app = QApplication(sys.argv)
w = MainWindow()
w.resize(1440, 900)
w.show()
QTest.qWait(100)
s, tl = w.s, w.timeline
p = s.project
left = Qt.MouseButton.LeftButton
plain = Qt.KeyboardModifier.NoModifier
shift = Qt.KeyboardModifier.ShiftModifier


def point(dx):
    return QPoint(HEADER_W + dx, int(tl.ruler_y()) + 4)


def click(dx, mods=plain):
    QTest.mouseClick(tl, left, mods, point(dx))


def check_frame(n):
    expected = n / p.clock.fps
    assert abs(s.playhead-expected) < 1e-10, (p.clock.fps, s.playhead, expected)


p.fps = p.settings["rate"] = 60
tl.pps, tl.offset = 54., 1/180.
click(107)
w.step(1)
print("Click + Right:", s.playhead, p.clock.show(s.playhead))
check_frame(120)
for rate in (23.976, 25, 29.97, 30, 59.94, 60):
    p.fps = round(rate)
    p.settings["rate"] = rate
    tl.pps, tl.offset = 101., .137
    for dx in (7, 75, 199):
        n = p.clock.frame(tl.t_of(HEADER_W+dx))
        click(dx)
        check_frame(n)
    QTest.mousePress(tl, left, plain, point(15))
    QTest.mouseMove(tl, point(127))
    QTest.mouseRelease(tl, left, plain, point(127))
    check_frame(p.clock.frame(tl.t_of(HEADER_W+127)))
    s.snapping = True
    p.markers = [{"t": 1.503, "name": "cue"}]
    click(round(tl.x_of(1.503)-HEADER_W)+3, shift)
    check_frame(p.clock.frame(1.503))
    p.markers = []

# Gate the runner's existing audio and mark the same instants on the video.
# Trim 250 ms from the head, then keep five seconds with three A/V cues.
source = str(out / "sync.mp4")
cue = "between(mod(t,2),0.5,0.65)"
fu.run([fu.FFMPEG, "-v","error","-y","-i",str(root/"sample.mp4"),"-t","6",
        "-vf",f"fps=60,scale=1920:1080,drawbox=x=0:y=0:w=200:h=200:color=black:t=fill,"
              f"drawbox=x=0:y=0:w=200:h=200:color=white:t=fill:enable='{cue}'",
        "-af",f"aresample=48000,asetnsamples=n=48,volume=0:enable='not({cue})'",
        "-c:v","libx264","-preset","ultrafast","-crf","14","-c:a","aac","-b:a","192k",source],check=True)
p.width, p.height = 1920, 1080
s.import_files([source])
s.place_media(source, 0.)
s.structure()
QTest.qWait(100)
assert {c.kind for c in p.clips} == {"video","audio"}
tl.pps, tl.offset = 80., .0037
click(20)
check_frame(15)
s.ripple_trim("prev")
tl.pps, tl.offset = 80., .0037
click(400)
check_frame(300)
s.ripple_trim("next")
project = str(out/"sync.hcproj")
p.save(project)
restored = Project.load(project)
assert len(restored.clips)==2
for c in restored.clips:
    assert abs(c.duration-5.)<1e-9 and abs(c.in_point-.25)<1e-9, c
target = str(out/"result.mp4")
job = ExportJob(restored.to_dict(),dict(out=target,format="mp4_h264",size=[1920,1080],fps=60,
                 range=[0.,restored.duration()],audio=True,preset="veryfast",crf=16,hw="",encoder_mode="auto",qc=False))
result = []
job.done.connect(lambda ok,msg:result.append((ok,msg)))
job.run()
assert result and result[0][0],result


def verify(path, count, offset):
    streams = json.loads(fu.run([fu.FFPROBE, "-v", "error", "-show_entries",
                                 "stream=codec_type,start_time,duration", "-of", "json", path],
                                check=True).stdout)["streams"]
    assert {s["codec_type"] for s in streams} == {"video", "audio"}
    for stream in streams:
        assert abs(float(stream["start_time"])) < .001, stream
        assert abs(float(stream["duration"]) - count/60) <= .005, stream
    cap = cv2.VideoCapture(path)
    assert abs(cap.get(cv2.CAP_PROP_FPS)-60)<1e-6
    light = []
    while True:
        ok, frame = cap.read()
        if not ok:
            break
        light.append(frame[10:175,10:175].mean()>170)
    cap.release()
    assert len(light)==count, len(light)
    pcm = fu.run([fu.FFMPEG,"-v","error","-i",path,"-vn","-ac","1","-ar","48000",
                  "-f","f32le","pipe:1"],check=True).stdout
    sound = np.frombuffer(pcm,dtype="<f4")
    # RMS in 1 ms windows. Reject missing cues and drift above 5 ms.
    rms = np.sqrt(np.mean(sound[:len(sound)//48*48].reshape(-1,48)**2,axis=1))
    assert rms.max()>.01
    for i in range(3):
        expected = offset+2*i
        v = light.index(True,int((expected-.1)*60))/60
        lo = round((expected-.1)*1000)
        a = (lo+np.flatnonzero(rms[lo:lo+200]>.3*rms.max())[0])/1000
        print(Path(path).name,"video",v,"audio",a,"delta ms",round((a-v)*1000,3))
        assert abs(v-expected)<1e-8 and abs(a-v)<=.005
    print("frames",count,"decoded samples",len(sound))


verify(source,360,.5)
verify(target,300,.25)
w.s.dirty=False
w.close()
print("FAILS: 0")