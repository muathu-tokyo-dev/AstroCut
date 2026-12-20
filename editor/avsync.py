"""A sync reference belongs to a linked pair, not to a file or a track."""
from collections import defaultdict
from .through import linear


def supported(pair):
    return (len(pair)==2 and {c.kind for c in pair}=={"video","audio"}
            and all(linear(c) for c in pair))


def mark(pair):
    if supported(pair):
        for c in pair:
            c.sync_origin=c.start-c.in_point
    else:
        for c in pair:
            c.sync_origin=None


def offset(c,other):
    return (c.start-c.in_point-c.sync_origin)-(other.start-other.in_point-other.sync_origin)


def badges(pr):
    groups=defaultdict(list)
    for c in pr.clips:
        if c.link_id:
            groups[c.link_id].append(c)
    result={}
    clock=pr.clock
    for pair in groups.values():
        if supported(pair) and all(c.sync_origin is not None for c in pair):
            a,b=pair
            frames=clock.frame(offset(a,b))
            if frames:
                result[a.id]=frames
                result[b.id]=-frames
    return result


def plan(s,c,mode):
    pr=s.project
    pair=pr.linked(c)
    if pr.clip(c.id) is not c or not supported(pair):
        raise ValueError("Select a linked pair of forward 1× video and audio clips.")
    if any(s.track_locked(x.track_id) or x.group_id or x.path not in pr.media
           or pr.media[x.path].offline for x in pair):
        raise ValueError("Unlock, ungroup and link both sources first.")
    if mode=="Set Sync Point":
        return None,"Use this alignment as the sync reference for both clips?"
    other=next(x for x in pair if x is not c)
    if None in (c.sync_origin,other.sync_origin):
        raise ValueError("Review alignment, then choose Set Sync Point.")
    delta=offset(c,other)
    frames=pr.clock.frame(delta)
    if not frames:
        raise ValueError("Already in sync.")
    if mode=="Move Into Sync":
        t=c.start-delta
        if t < -1e-7:
            raise ValueError("Move would cross sequence start.")
        hits=[f"{x.name} at {pr.clock.show(x.start)}" for x in pr.clips_on(c.track_id)
              if x.id!=c.id and t<x.end-1e-7 and t+c.duration>x.start+1e-7]
        if hits:
            raise ValueError("Move would overwrite:\n"+"\n".join(hits))
        return max(0.,t),f"Move {c.name} by {-frames:+d} frames to {pr.clock.show(t)}?"
    if mode!="Slip Into Sync":
        raise ValueError("Unknown sync operation.")
    t=c.in_point+delta
    if t < -1e-7 or t+c.duration>pr.media[c.path].duration+1e-7:
        raise ValueError("Not enough source handles to slip.")
    return max(0.,t),f"Slip {c.name} by {frames:+d} frames without moving it?"


def apply(s,c,mode):
    target,_=plan(s,c,mode)
    if mode=="Set Sync Point":
        mark(s.project.linked(c))
    elif mode=="Move Into Sync":
        c.start=target
    else:
        c.in_point=target
    s.structure()


def command(canvas,c,mode):
    from PyQt6.QtWidgets import QMessageBox
    try:
        target,note=plan(canvas.s,c,mode)
        if QMessageBox.question(canvas,mode,note)==QMessageBox.StandardButton.Yes:
            if plan(canvas.s,c,mode)!=(target,note):
                raise ValueError("Timeline changed. Review again.")
            apply(canvas.s,c,mode)
    except ValueError as exc:
        QMessageBox.warning(canvas,mode,str(exc))
