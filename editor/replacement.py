"""Flatten source color in a reversible, video-only ProRes intermediate."""
from copy import deepcopy
import os
from pathlib import Path
import shutil
import tempfile

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import QFileDialog, QInputDialog, QMessageBox, QProgressDialog

from . import ffmpeg_utils as fu
from .model import Project, Clip
from .preview import stamp
from .render import Renderer


def validate(s, c):
    m = s.project.media.get(c.path)
    if (c.kind!="video" or c.unrendered or c.speed!=1 or c.reverse or c.hold>=0 or c.remap!=1
            or c.keyframes.get("remap") or c.trans_in or c.trans_out or c.mask or c.blend!="normal"
            or not m or m.offline or m.native_fps or m.width%2 or m.height%2 or not m.width or not m.height
            or s.track_locked(c.track_id) or s.project.settings.get("sdr709")
            or m.vcodec not in ("h264","hevc","mpeg4","mpeg2video","mjpeg")
            or m.video_format.get("field_order") in ("tt","bb","tb","bt")
            or m.video_format.get("sample_aspect_ratio","1:1") not in ("1:1","0:1")
            or abs(m.fps-s.project.clock.fps)>.001 or not os.path.isfile(c.path)):
        raise ValueError("Select an unlocked, online 1× progressive video at sequence rate without transitions or masks.")
    if c.lumetri.get("lut"):
        from .color import load_cube
        if load_cube(c.lumetri["lut"]) is None:
            raise ValueError("Restore the missing color table first.")
    return m


def replace(s, c, destination, handles, progress=lambda i,n:False):
    m=validate(s,c)
    parent=s.project
    before=deepcopy(c)
    target=Path(destination).absolute()
    if target.suffix.lower()!=".mov" or os.path.lexists(target) or str(target) in parent.media:
        raise ValueError("Choose a new .mov file.")
    fps=m.fps
    lead=min(max(0,handles),int(c.in_point*fps+1e-6))
    start=c.in_point-lead/fps
    end=min(m.duration,c.in_point+c.duration+max(0,handles)/fps)
    count=round((end-start)*fps)
    if count<=0 or abs(count/fps-(end-start))>.001 or end<c.in_point+c.duration-1e-6:
        raise ValueError("Align the clip to whole source frames.")
    if shutil.disk_usage(target.parent).free < m.width*m.height*count*4:
        raise OSError("Insufficient space for intermediate.")
    sig=stamp(c.path)
    pr=Project()
    pr.width,pr.height,pr.fps=m.width,m.height,parent.fps
    pr.settings={"rate":fps}
    pr.media[c.path]=deepcopy(m)
    pr.clips=[Clip("video",pr.tracks_of("video")[0].id,0.,count/fps,path=c.path,
                   in_point=start,lumetri=deepcopy(c.lumetri))]
    with tempfile.TemporaryDirectory(dir=target.parent) as staging:
        movie=str(Path(staging)/"render.mov")
        cmd=fu.encode_command("mov_prores",m.width,m.height,fps,movie,"",opts={"prores":3})
        proc=fu.popen_in(cmd,8<<20,cwd=staging)
        renderer=Renderer(export=True)
        try:
            for i in range(count):
                if progress(i,count):
                    raise InterruptedError()
                image,array=renderer.render(pr,i/fps,m.width,m.height)
                proc.stdin.write(fu.frame_bytes(array,"bgra"))
            proc.stdin.close()
            if proc.wait():
                raise OSError("ProRes encoding failed.")
        finally:
            renderer.clear()
            if proc.poll() is None:
                proc.kill()
                proc.wait()
            proc.stdin.close()
        info=fu.probe(movie)
        if (info.vcodec!="prores" or (info.width,info.height)!=(m.width,m.height)
                or abs(info.duration-count/fps)>.5/fps or abs(info.fps-fps)>.001):
            raise OSError("Intermediate failed verification.")
        fu.run([fu.FFMPEG,"-v","error","-xerror","-i",movie,"-f","null","-"],check=True)
        if progress(count,count):
            raise InterruptedError()
        if s.project is not parent or parent.clip(c.id) is not c or before!=c or stamp(c.path)!=sig:
            raise ValueError("Clip or source changed.")
        os.link(movie,target)
    info.path=str(target)
    parent.media[info.path]=info
    c.unrendered=dict(id=c.id,path=c.path,offset=start,lumetri=c.lumetri)
    c.path,c.in_point,c.lumetri=info.path,lead/fps,{}
    s.structure()


def restore(s,c):
    prior=c.unrendered
    if not prior or s.track_locked(c.track_id):
        raise ValueError("Select an unlocked rendered clip.")
    if not os.path.isfile(prior["path"]) or prior["path"] not in s.project.media:
        raise ValueError("Link the original media before restoring.")
    c.path=prior["path"]
    c.in_point+=prior["offset"]
    if not prior.get("cfr"):
        c.lumetri=prior["lumetri"]
    c.unrendered={}
    s.structure()


def command(win,clip,undo):
    s=win.s
    videos=[c for c in ([clip] if clip else s.selected_clips()) if c.kind=="video"]
    title="Restore Unrendered" if undo else "Render and Replace"
    try:
        if undo:
            copies=[c for c in ([clip] if clip else s.selected_clips()) if c.unrendered.get("cfr")]
            if copies:
                if any(s.track_locked(c.track_id) or c.unrendered["path"] not in s.project.media
                       or not os.path.isfile(c.unrendered["path"]) for c in copies):
                    raise ValueError("Unlock tracks and link original media first.")
                for c in copies:
                    c.path=c.unrendered["path"]
                    c.unrendered={}
                s.structure()
                return
        if len(videos)!=1:
            raise ValueError("Select one video clip.")
        c=videos[0]
        if undo:
            restore(s,c)
            return
        validate(s,c)
        handles,ok=QInputDialog.getInt(win,title,"ProRes 422 HQ · Bakes source Color only. Motion, opacity, effects and audio remain editable.\nHandles (frames per side)",12,0,300)
        if not ok:
            return
        path,_=QFileDialog.getSaveFileName(win,title,str(Path(c.path).with_suffix(".render.mov")),"QuickTime (*.mov)")
        if not path:
            return
        win.stop()
        d=QProgressDialog("Rendering video…","Cancel",0,100,win)
        d.setWindowModality(Qt.WindowModality.ApplicationModal)
        d.setAutoReset(False)
        d.show()
        def update(i,n):
            d.setValue(i*100//n)
            return d.wasCanceled()
        try:
            replace(s,c,path,handles,update)
        finally:
            d.close()
    except InterruptedError:
        win.statusBar().showMessage("Rendering cancelled.",4000)
    except Exception as exc:
        QMessageBox.warning(win,title,str(exc))
