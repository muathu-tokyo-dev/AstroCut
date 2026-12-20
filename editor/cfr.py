"""Reversible full-source CFR copies. Timeline seconds and source audio are preserved."""
import json
import os
import shutil
import subprocess
import tempfile
from fractions import Fraction
from pathlib import Path
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QApplication,QInputDialog,QProgressDialog,QMessageBox,QFileDialog
from . import cadence,ffmpeg_utils as fu

RATES=("24","25","30","30000/1001","50","60","60000/1001","15")


def estimate(media):
    return int(media.duration*(max(8e6,media.width*media.height*6)/8+192000))


def convert(s,items,target,rate,cancel=lambda:False):
    target=Path(target).absolute()
    pr=s.project
    items=list(items)
    if not items or len({c.path for c in items})!=1 or not any(c.kind=="video" for c in items):
        raise ValueError("Select video clips from one source.")
    path=items[0].path
    m=pr.media.get(path)
    if (not m or m.n_audio>1 or m.channels>2 or m.native_fps or m.offline or rate not in RATES
            or m.width%2 or m.height%2 or m.video_format.get("field_order") in ("tt","bb","tb","bt")
            or any(c.kind not in ("video","audio") or c.unrendered or c.stream or
                   s.track_locked(c.track_id) or c.reverse or c.speed!=1 or c.hold>=0 or c.remap!=1
                   or c.keyframes.get("remap") for c in items)):
        raise ValueError("Use unlocked 1× progressive clips with one mono or stereo stream at most.")
    if target.suffix.lower()!=".mov" or os.path.lexists(target) or str(target) in pr.media:
        raise ValueError("Choose a new QuickTime file.")
    if shutil.disk_usage(target.parent).free<estimate(m):
        raise OSError("Insufficient disk space.")
    stamp=cadence.stamp(path)
    snapshot=pr.to_dict()
    meta=fu.run([fu.FFPROBE,"-v","error","-show_entries","format=start_time","-of","json",path],check=True)
    start=float(json.loads(meta.stdout)["format"].get("start_time",0))
    def run(args):
        with subprocess.Popen([fu.FFMPEG,"-nostdin","-v","error","-xerror",*args],
                              creationflags=fu.NO_WINDOW,stderr=subprocess.DEVNULL) as proc:
            while proc.poll() is None:
                if cancel():
                    proc.kill()
                    raise InterruptedError()
                try:
                    proc.wait(timeout=.08)
                except subprocess.TimeoutExpired:
                    pass
            if proc.returncode:
                raise OSError("CFR encode or decode verification failed.")
    with tempfile.TemporaryDirectory(dir=target.parent) as tmp:
        movie=str(Path(tmp)/"cfr.mov")
        run(["-i",path,"-map","0:v:0","-map","0:a:0?","-vf",f"fps={rate}:start_time=0:round=near",
             "-c:v","libx264","-preset","veryfast","-crf","15","-pix_fmt","yuv420p",
             "-af","aresample=async=1:first_pts=0","-c:a","pcm_s16le",movie])
        info=fu.probe(movie)
        fps=float(Fraction(rate))
        if (abs(info.fps-fps)>.001 or abs(info.duration-m.duration)>1/fps+.001
                or info.n_audio!=m.n_audio or info.channels!=m.channels
                or (info.width,info.height)!=(m.width,m.height)):
            raise ValueError("CFR media does not match source timing or layout.")
        run(["-i",movie,"-f","null","-"])
        if cancel():
            raise InterruptedError()
        if (s.project is not pr or pr.to_dict()!=snapshot or stamp!=cadence.stamp(path)
                or any(pr.clip(c.id) is not c for c in items)):
            raise ValueError("The source or project changed during conversion.")
        os.link(movie,target)
    info.path=str(target)
    info.timecode=m.timecode
    pr.media[info.path]=info
    for c in items:
        c.unrendered=dict(id=c.id,path=c.path,offset=0.,cfr=rate,start_pts=start)
        c.path=info.path
    s.mediaAdded.emit(info)
    s.structure()


def command(win):
    s=win.s
    items=s.selected_clips()
    title="Create CFR Copy"
    m=s.project.media.get(items[0].path) if items else None
    if not m or m.kind!="video":
        s.message.emit("Select video clips from one source.",4000)
        return
    rate,ok=QInputDialog.getItem(win,title,f"Full source · estimated {estimate(m)/1048576:.1f} MiB\n"
             "Replace selected clips only. Restore Unrendered returns to the original.\nFrame rate",RATES,1,False)
    if not ok:
        return
    path,_=QFileDialog.getSaveFileName(win,title,str(Path(m.path).with_suffix(".cfr.mov")),"QuickTime (*.mov)")
    if not path:
        return
    win.stop()
    dialog=QProgressDialog("Converting and checking media…","Cancel",0,0,win)
    dialog.setWindowModality(Qt.WindowModality.ApplicationModal)
    dialog.show()
    def cancel():
        QApplication.processEvents()
        return dialog.wasCanceled()
    try:
        convert(s,items,path,rate,cancel)
    except InterruptedError:
        s.message.emit("Conversion cancelled.",4000)
    except Exception as exc:
        QMessageBox.warning(win,title,str(exc))
    finally:
        dialog.close()
