"""Source intervals for the Timeline. Do the sweep on changes, never on repaint."""
from bisect import bisect_left
from collections import defaultdict
from dataclasses import replace
from . import cadence
from .model import Clip


def linear(c):
    return (c.kind in ("audio","video") and c.path and not c.seq_ref and not c.reverse
            and c.speed==1 and c.hold<0 and c.remap==1 and not c.keyframes.get("remap"))


def continuous(a,b):
    return (linear(a) and linear(b) and (a.track_id,a.kind,a.path,a.stream)==(b.track_id,b.kind,b.path,b.stream)
            and abs(a.end-b.start)<1e-7 and abs(a.in_point+a.duration-b.in_point)<1e-7)


def index(pr):
    groups=defaultdict(list)
    edges={}
    prev={}
    for c in sorted(pr.clips,key=lambda c:c.start):
        left=prev.get(c.track_id)
        if left and continuous(left,c):
            edges[c.id]=left.id
        prev[c.track_id]=c
        if c.kind=="video" and linear(c) and c.path in pr.media:
            groups[c.path].append(c)
    bars=defaultdict(list)
    for path,clips in groups.items():
        fps=pr.media[path].fps or 30.
        events=defaultdict(int)
        spans=[]
        for c in clips:
            a=round(c.in_point*fps)
            b=round((c.in_point+c.duration)*fps)
            events[a]+=1
            events[b]-=1
            spans.append((c,a,b))
        active=0
        starts,ends=[],[]
        for t,d in sorted(events.items()):
            if active<2<=active+d:
                starts.append(t)
            if active>=2>active+d:
                ends.append(t)
            active+=d
        for c,a,b in spans:
            i=bisect_left(ends,a+1)
            while i<len(starts) and starts[i]<b:
                lo,hi=max(a,starts[i]),min(b,ends[i])
                if lo<hi:
                    bars[c.id].append((c.start+(lo-a)/fps,c.start+(hi-a)/fps,lo,hi))
                i+=1
    return bars,edges


def other(pr,c,t):
    if not linear(c) or c.kind!="video" or c.path not in pr.media:
        return
    fps=pr.media[c.path].fps or 30.
    frame=round(c.in_point*fps)+int((t-c.start)*fps+1e-6)
    if not round(c.in_point*fps)<=frame<round((c.in_point+c.duration)*fps):
        return
    for b in pr.clips:
        if b.id!=c.id and b.kind=="video" and linear(b) and c.path==b.path:
            start=round(b.in_point*fps)
            if start<=frame<round((b.in_point+b.duration)*fps):
                return b,b.start+(frame-start)/fps


def compatible(s,a,b):
    if not continuous(a,b) or s.track_locked(a.track_id):
        return False
    if (a.group_id or a.unrendered or a.trans_in or a.trans_out or a.effects or a.mask
            or a.takes or a.spatial or a.audio_fx or a.audio_fade_in or a.audio_fade_out):
        return False
    if a.kind=="audio":
        plain=Clip("audio",a.track_id,a.start,a.duration,id=a.id,path=a.path,in_point=a.in_point,
                   stream=a.stream,link_id=a.link_id,sync_origin=a.sync_origin,sync_pair_id=a.sync_pair_id,
                   label=a.label,gain=a.gain,volume=a.volume,
                   pan=a.pan,muted=a.muted,enabled=a.enabled,color_label=a.color_label)
        if a!=plain:
            return False
    expected=replace(a,id=b.id,start=b.start,duration=b.duration,in_point=b.in_point,link_id=b.link_id,
                     sync_pair_id=b.sync_pair_id,
                     keyframes={name:[[k[0]-a.duration,*k[1:]] for k in keys] for name,keys in a.keyframes.items()})
    return expected==b


def plan(s,a,b):
    if not a or not b or not continuous(a,b):
        return []
    pr=s.project
    left,right=pr.linked(a),pr.linked(b)
    if len(left)!=len(right) or bool(a.link_id)!=bool(b.link_id) or a.link_id and a.link_id==b.link_id:
        return []
    pairs=[]
    for x in left:
        match=[y for y in right if continuous(x,y)]
        if (len(match)!=1 or abs(x.end-a.end)>1e-7 or x.path!=a.path or not compatible(s,x,match[0])
                or x.path not in pr.media or pr.media[x.path].offline):
            return []
        pairs.append((x,match[0]))
    if len({y.id for x,y in pairs})!=len(right) or not any(x.kind=="video" for x,y in pairs):
        return []
    try:
        if not cadence.constant(a.path):
            return []
    except OSError:
        return []
    return pairs


def join(s,left,right):
    pairs=plan(s,s.project.clip(left),s.project.clip(right))
    if not pairs:
        return False
    for a,b in pairs:
        a.duration=b.end-a.start
        s.project.clips.remove(b)
    s.select([a.id for a,b in pairs],linked=False)
    s.structure()
    return True
