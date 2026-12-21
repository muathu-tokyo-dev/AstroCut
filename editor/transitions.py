"""Transition model (adapter): every video and audio transition of the open sequence as one object with an
id, its clips, track, timing, alignment and type, derived from the fields the project already stores —
video: `Clip.trans_in` / `trans_out` ({"type", "dur", "before"}); audio: `Clip.audio_fade_in/out` (+ `_type`).
Nothing is stored twice: `update` writes changes back into those fields, so old projects stay as they are.

Ids: "v:<clip id>:in" / "v:<clip id>:out" (video, on the clip that holds it), "a:<clip id>:in" /
"a:<clip id>:out" (audio; a crossfade is named by the incoming clip's "in" side and covers both clips).
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .model import AUDIO_TRANSITIONS, TRANSITIONS, transition_lead

VERSION = 1


def video_edge(project, clip, attr):
    """The Clip End control also represents a cut stored on the next clip."""
    if attr == "trans_out" and not clip.trans_out:
        nxt = project.neighbors(clip)[1]
        if nxt and nxt.kind not in ("audio", "adjust"):
            return nxt.trans_in
    return getattr(clip, attr)


def bounded_duration(clip, prev, frames, fps, ratio):
    """One duration rule for typed seconds, frame counts and Timeline handles."""
    after = max(1, int(clip.duration * fps + 1e-6))
    if prev:
        before = max(1, int(prev.duration * fps + 1e-6))
        limit = min(before / ratio if ratio else float("inf"),
                    after / (1 - ratio) if ratio < 1 else float("inf"))
        frames = min(frames, int(limit + 1e-6))
    else:
        frames = min(frames, after)
    return max(1, frames) / fps


def video_target(project, clip, at_start, duration=1.0):
    """Resolve a drop or shortcut to the one clip that owns this edit."""
    if clip.kind == "audio":
        clip = next((c for c in project.linked(clip) if c.kind not in ("audio", "adjust")), None)
    if clip is None or clip.kind == "adjust":
        return None
    track = project.track(clip.track_id)
    if track is None or track.locked:
        return None
    prev, nxt = project.neighbors(clip)
    if not at_start and nxt is not None and nxt.kind not in ("audio", "adjust"):
        prev, clip, at_start = clip, nxt, True
    if at_start and prev is not None and prev.kind not in ("audio", "adjust"):
        length = min(duration, 2*prev.duration, 2*clip.duration)
        return clip, True, "Between clips", clip.start - length/2, length
    length = min(duration, clip.duration)
    if at_start:
        return clip, True, "Clip start", clip.start, length
    return clip, False, "Clip end", clip.end-length, length


@dataclass
class Transition:
    id: str
    kind: str                 # "video" | "audio"
    type: str                 # TRANSITIONS key (video) / AUDIO_TRANSITIONS key or "" = old linear fade (audio)
    track_id: str
    left: str | None          # clip before the cut (or the clip itself at its end)
    right: str | None         # clip after the cut (or the clip itself at its start)
    start: float              # sequence seconds (nominal: before media limits)
    end: float
    align: str                # "center" | "start" (starts at the cut) | "end" (ends at the cut) | "custom"
    params: dict = field(default_factory=dict)
    enabled: bool = True
    version: int = VERSION

    @property
    def duration(self) -> float:
        return self.end - self.start

    @property
    def name(self) -> str:
        if self.kind == "video":
            return TRANSITIONS.get(self.type, self.type)
        return AUDIO_TRANSITIONS.get(self.type, "Fade (linear)")

    @property
    def settings(self) -> dict:
        """Video: every parameter with its default filled in."""
        if self.kind != "video":
            return {}
        from .model import transition_params
        return transition_params({"type": self.type, "params": self.params})


def _align(before: float) -> str:
    if abs(before - 0.5) < 1e-6:
        return "center"
    if before <= 1e-6:
        return "start"
    if before >= 1 - 1e-6:
        return "end"
    return "custom"


def list_transitions(project) -> list[Transition]:
    out = []
    for c in project.clips:
        prev, nxt = project.neighbors(c)
        if c.kind != "audio":
            if c.trans_in:
                d = float(c.trans_in.get("dur", 0.0))
                if prev is not None:
                    lead = transition_lead(c.trans_in)
                    out.append(Transition(f"v:{c.id}:in", "video", c.trans_in.get("type", "cross"), c.track_id,
                                          prev.id, c.id, c.start - lead, c.start - lead + d,
                                          _align(c.trans_in.get("before", 0.5)), dict(c.trans_in.get("params") or {})))
                else:
                    out.append(Transition(f"v:{c.id}:in", "video", c.trans_in.get("type", "cross"), c.track_id,
                                          None, c.id, c.start, c.start + d, "start",
                                          dict(c.trans_in.get("params") or {})))
            if c.trans_out and not (nxt is not None and nxt.trans_in):
                d = float(c.trans_out.get("dur", 0.0))
                out.append(Transition(f"v:{c.id}:out", "video", c.trans_out.get("type", "cross"), c.track_id,
                                      c.id, None, c.end - d, c.end, "end", dict(c.trans_out.get("params") or {})))
            continue
        aprev = prev if prev is not None and prev.kind == "audio" else None
        anxt = nxt if nxt is not None and nxt.kind == "audio" else None
        if c.audio_fade_in > 0:
            cross = (aprev is not None and c.audio_fade_in_type and aprev.audio_fade_out > 0
                     and aprev.audio_fade_out_type)
            if cross:
                d = c.audio_fade_in
                out.append(Transition(f"a:{c.id}:in", "audio", c.audio_fade_in_type, c.track_id, aprev.id, c.id,
                                      c.start - d*c.audio_before, c.start + d*(1-c.audio_before),
                                      {0.: "start", .5: "center", 1.: "end"}.get(c.audio_before, "custom"),
                                      {"out_dur": aprev.audio_fade_out, "out_type": aprev.audio_fade_out_type}))
            else:
                out.append(Transition(f"a:{c.id}:in", "audio", c.audio_fade_in_type, c.track_id, None, c.id,
                                      c.start, c.start + c.audio_fade_in, "start"))
        if c.audio_fade_out > 0:
            crossed = (anxt is not None and c.audio_fade_out_type and anxt.audio_fade_in > 0
                       and anxt.audio_fade_in_type)
            if not crossed:
                out.append(Transition(f"a:{c.id}:out", "audio", c.audio_fade_out_type, c.track_id, c.id, None,
                                      c.end - c.audio_fade_out, c.end, "end"))
    return sorted(out, key=lambda t: (t.start, t.id))


def get(project, tid: str) -> Transition | None:
    return next((t for t in list_transitions(project) if t.id == tid), None)


def update(project, tid: str, type: str | None = None, duration: float | None = None,
           align: str | None = None, params: dict | None = None) -> bool:
    """Write a change back into the clip fields. A crossfade changes both clips. Returns False when the id
    or a value is unknown. (The caller commits the history step.)"""
    kind, cid, side = (tid.split(":") + ["", "", ""])[:3]
    c = project.clip(cid)
    if c is None or side not in ("in", "out"):
        return False
    if kind == "v":
        data = c.trans_in if side == "in" else c.trans_out
        if not data or (type is not None and type not in TRANSITIONS):
            return False
        data = dict(data)
        if type is not None:
            data["type"] = type
        if duration is not None:
            data["dur"] = max(0.0, float(duration))
        if align is not None:
            if align not in ("center", "start", "end"):
                return False
            data["before"] = {"center": 0.5, "start": 0.0, "end": 1.0}[align]
        if params is not None:
            from .model import TRANSITION_PARAMS
            known = {q["key"] for q in TRANSITION_PARAMS.get(data.get("type"), [])}
            if not set(params) <= known:
                return False
            data["params"] = dict(data.get("params") or {}, **params)
        setattr(c, "trans_in" if side == "in" else "trans_out", data)
        return True
    if kind == "a":
        if type is not None and type not in AUDIO_TRANSITIONS and type != "":
            return False
        if align is not None and align not in ("center", "start", "end"):
            return False
        t = get(project, tid)
        if t is None:
            return False
        if align is not None and t.left and t.right:
            project.clip(t.right).audio_before = {"center": .5, "start": 0., "end": 1.}[align]
        clips = [project.clip(x) for x in (t.left, t.right) if x]
        for x in clips:
            s_ = "in" if x.id == t.right else "out"
            if type is not None:
                setattr(x, f"audio_fade_{s_}_type", type)
            if duration is not None:
                setattr(x, f"audio_fade_{s_}", max(0.0, float(duration)))
        return True
    return False


def remove(project, tid: str) -> bool:
    t = get(project, tid)
    if t is None:
        return False
    if t.kind == "video":
        c = project.clip(tid.split(":")[1])
        setattr(c, "trans_in" if tid.endswith(":in") else "trans_out", None)
        return True
    for x in (t.left, t.right):
        if x:
            c = project.clip(x)
            s_ = "in" if x == t.right else "out"
            setattr(c, f"audio_fade_{s_}", 0.0)
            setattr(c, f"audio_fade_{s_}_type", "")
    return True
