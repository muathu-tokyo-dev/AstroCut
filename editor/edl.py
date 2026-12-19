"""Single picture track CMX 3600 interchange. Record and source Out are exclusive."""
import os
import re
import unicodedata
from pathlib import Path

from .model import transition_lead
from .timecode import source_clock


def ascii_text(text):
    return " ".join(unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode().split())


def build(pr, tid):
    clock = pr.clock
    errors, notes, reels, lines = [], [], {}, []
    if clock.base not in (24, 25, 30):
        errors.append("Use a 24, 25 or 30 timecode base.")
    for tr in pr.tracks:
        items = pr.clips_on(tr.id)
        if items and tr.id != tid:
            notes.append(f"Excluded {tr.kind} track {tr.name}: {len(items)} clips")
    clips = []
    for c in pr.clips_on(tid):
        if not c.enabled:
            notes.append("Disabled: " + c.name)
            continue
        m = pr.media.get(c.path)
        if c.kind != "video" or not m or c.seq_ref:
            errors.append(f"{c.name}: unsupported {c.kind} or missing media record")
            continue
        if c.reverse or c.speed != 1 or c.hold >= 0 or c.remap != 1 or c.keyframes.get("remap") or m.native_fps:
            errors.append(c.name + ": retime or interpreted frame rate")
        if abs(source_clock(m).fps-clock.fps) > .001:
            errors.append(c.name + ": mixed frame rates")
        if c.trans_out or (c.trans_in and (c.trans_in["type"] != "cross" or c.trans_in.get("params"))):
            errors.append(c.name + ": only plain cross dissolves between clips are supported")
        if (c.effects or c.lumetri or c.mask or c.keyframes or c.graphic_layers or c.blend != "normal" or
                (c.scale,c.rotation,c.pos_x,c.pos_y,c.opacity,c.anchor_x,c.anchor_y) != (1,0,.5,.5,1,.5,.5)):
            notes.append(c.name + ": effects, transforms and animation omitted")
        if m.offline or not os.path.isfile(c.path):
            notes.append(c.name + ": offline, using stored metadata")
        if not m.timecode:
            notes.append(c.name + ": no start timecode, assuming zero")
        else:
            try:
                source_clock(m).parse_label(m.timecode)
            except ValueError:
                errors.append(c.name + ": invalid source timecode")
        if c.path not in reels:
            stem = re.sub("[^A-Z0-9]", "", ascii_text(Path(c.path).stem).upper()) or "REEL"
            name = stem[:8]
            i = 1
            while name in reels.values() or name in {"BL","BLK","AX","BLACK"}:
                i += 1
                name = stem[:8-len(str(i))] + str(i)
            reels[c.path] = name
        clips.append(c)
    if not clips:
        errors.append("No supported video clips.")
    if errors:
        return "", errors, notes, reels

    def tc(frame):
        label = clock.label(max(0,frame))
        if int(label.split(":")[0]) >= 24 or frame < 0:
            errors.append("Timecode outside a single 24-hour day.")
        return label.replace(";", ":")

    def event(reel, src, a, b, dissolve=0):
        kind = f"D    {dissolve:03}" if dissolve else "C       "
        lines.append(f"{number:03}  {reel:<8} V     {kind} {tc(src)} {tc(src+b-a)} "
                     f"{tc(clock.start+a)} {tc(clock.start+b)}")

    number = cursor = 0
    previous = None
    for i, c in enumerate(clips):
        m = pr.media[c.path]
        start, end = clock.frame(c.start), clock.frame(c.end)
        src = clock.frame(c.in_point)
        lead = length = 0
        if c.trans_in:
            lead = clock.frame(transition_lead(c.trans_in))
            length = clock.frame(c.trans_in["dur"])
            if (not previous or clock.frame(previous.end) != start or not 1 <= length <= 999
                    or pr.transition_short(c)):
                errors.append(c.name + ": invalid dissolve or insufficient handles")
        following = clips[i+1].trans_in if i+1 < len(clips) else None
        if following:
            end -= clock.frame(transition_lead(following))
        start -= lead
        src -= lead
        if (start < cursor or end <= start or end-start < length or src < 0
                or src+end-start > clock.frame(m.duration)):
            errors.append(c.name + ": overlap, empty edit or source range outside media")
        if start > cursor:
            number += 1
            event("BL",0,cursor,start)
        number += 1
        if length and previous:
            old = pr.media[previous.path]
            outgoing = source_clock(old).start + clock.frame(previous.in_point) + start-clock.frame(previous.start)
            event(reels[previous.path],outgoing,start,start)
        event(reels[c.path], source_clock(m).start+src,start,end,length)
        lines.append("* FROM CLIP NAME: " + (ascii_text(m.name) or reels[c.path]))
        lines.append("")
        cursor, previous = end, c
    if number > 999:
        errors.append("More than 999 events. Split the sequence first.")
    header = ["TITLE: " + (ascii_text(pr.seq_name) or "Sequence"),
              "FCM: " + ("DROP FRAME" if clock.drop else "NON-DROP FRAME"), ""]
    return "" if errors else "\n".join(header + lines) + "\n", errors, notes, reels


def write(path, text):
    if not text:
        raise ValueError("Resolve compatibility errors first.")
    with Path(path).open("x", encoding="ascii", newline="\r\n") as f:
        f.write(text)
