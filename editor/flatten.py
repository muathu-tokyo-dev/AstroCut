"""Flatten the visible angles on a duplicate without changing the source edit."""
from dataclasses import replace
from pathlib import Path
from .model import Clip
from . import multicam


def angle(pr,c):
    """Conservative one-to-one replacement. Never drop a composite, transition or gap."""
    base=Clip("nest",c.track_id,c.start,c.duration,id=c.id,seq_ref=c.seq_ref,
              in_point=c.in_point,label=c.label,link_id=c.link_id,camera=c.camera,
              camera_id=c.camera_id,split_audio=c.split_audio,color_label=c.color_label)
    sub=pr.nest_project(c)
    n=multicam.angle_number(pr,c)
    if not n or not sub:
        raise ValueError("Camera not found")
    if c!=base or pr.track(c.track_id).locked:
        raise ValueError("Locked track or processing on nest")
    if ((sub.width,sub.height,sub.rate)!=(pr.width,pr.height,pr.rate)
            or sub.settings.get("sdr709") or pr.settings.get("sdr709")):
        raise ValueError("Different sequence settings or managed color")
    if not c.split_audio and any(x.kind=="audio" for x in sub.clips):
        raise ValueError("Embedded mix")
    tid=multicam.cameras(pr,c)[n-1]
    if any(x.enabled and sub.track(x.track_id).kind=="caption" for x in sub.clips):
        raise ValueError("Nested captions")
    start,end=c.in_point,c.in_point+c.duration
    sources=[x for x in sub.clips_on(tid) if x.enabled and x.start<end-1e-7 and x.end>start+1e-7]
    if len(sources)!=1 or sources[0].start>start+1e-7 or sources[0].end<end-1e-7:
        raise ValueError("Gap or multiple source clips")
    x=sources[0]
    m=pr.media.get(x.path)
    if not m or m.offline or not Path(x.path).is_file():
        raise ValueError("Camera offline")
    if x!=Clip("video",tid,x.start,x.duration,id=x.id,path=x.path,in_point=x.in_point,
               label=x.label,color_label=x.color_label,link_id=x.link_id,sync_origin=x.sync_origin):
        raise ValueError("Processing on source angle")
    name=multicam.camera_name(pr,c,tid,n)
    return replace(x,id=c.id,track_id=c.track_id,start=c.start,duration=c.duration,
                   in_point=x.in_point+start-x.start,link_id=c.link_id,sync_origin=None,
                   label=name,color_label=c.color_label or x.color_label,angle_name=name)


def plan(pr):
    pieces,notes={},[]
    for i,c in enumerate(pr.clips):
        if c.camera and c.kind=="nest":
            try:
                pieces[i]=angle(pr,c)
            except ValueError as exc:
                notes.append(f"{pr.clock.show(c.start)} · {c.name} · {exc}")
    return pieces,notes


def duplicate(s):
    pr=s.project
    pieces,notes=plan(pr)
    if not pieces:
        raise ValueError("No supported multi-camera clips.")
    # Freeze only affected follows while the complete angle list still exists.
    affected={pr.clips[i].id for i in pieces}
    follows={}
    for i,a in enumerate(pr.clips):
        if a.kind=="audio" and a.follow_track and any(c.id in affected for c in pr.followed_angles(a)):
            sub=pr.nest_project(a)
            data=sub._pack_active()
            data["patch_video"]=data["patch_audio"]=""
            data["transcript"],data["transcript_source"]=[],{}
            follows[i]=data
    sid=s.duplicate_sequences([pr.seq_id],commit=False)[0]
    pr.seq_meta(sid)["name"]=s._unique_seq_name(pr.seq_name+" Flattened")
    data=pr.packed[sid]
    from .model import asdict
    for i,source in pieces.items():
        row=data["clips"][i]
        data["clips"][i]=asdict(replace(source,id=row["id"],track_id=row["track_id"],link_id=row["link_id"]))
    for i,audio in follows.items():
        ref=pr.add_sequence(s._unique_seq_name("Camera Audio"),audio)
        data["clips"][i].update(seq_ref=ref,follow_track="")
        s.closed_tabs.add(ref)
    s.switch_sequence(sid)
    s.commit(label="Flatten Multi-Camera")
    s.structureChanged.emit()
    return sid


def command(win):
    from PyQt6.QtWidgets import QMessageBox
    s=win.s
    pr=s.project
    pieces,notes=plan(pr)
    title="Flatten Multi-Camera"
    if not pieces:
        QMessageBox.information(win,title,"No supported multi-camera clips.\n"+"\n".join(notes))
        return
    prompt=(f"Create a new sequence with {len(pieces)} source clips? "
            "Keep master audio and freeze following audio edits.\n"
            f"Unchanged nests: {len(notes)}")
    box=QMessageBox(QMessageBox.Icon.Question,title,prompt,
                    QMessageBox.StandardButton.Yes|QMessageBox.StandardButton.No,win)
    if notes:
        box.setDetailedText("\n".join(notes))
    if box.exec()==QMessageBox.StandardButton.Yes:
        if pr is not s.project or plan(pr)!=(pieces,notes):
            QMessageBox.warning(win,title,"The sequence changed. Review again.")
            return
        duplicate(s)
