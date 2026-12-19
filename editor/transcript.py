"""Sequence transcript for Text-Based Editing.

Project.transcript = [{"s": start, "e": end, "words": [[s, e, "word"], ...]}, ...] in sequence seconds.
Word times come from Whisper (word_timestamps) or are estimated from a segment / caption.
"""
from __future__ import annotations

import bisect


def estimate_words(s: float, e: float, text: str) -> list:
    """Spread a segment's duration over its words, in proportion to their length."""
    words = text.split()
    if not words:
        return []
    total = sum(len(w) + 1 for w in words)
    out, t = [], s
    for w in words:
        d = (e - s) * (len(w) + 1) / total
        out.append([round(t, 4), round(t + d, 4), w])
        t += d
    out[-1][1] = round(e, 4)
    return out


def from_segments(subs) -> list:
    """subs: (start, end, text[, words]) where words = [(s, e, w), ...] or None."""
    segs = []
    for item in subs:
        s, e, text = float(item[0]), float(item[1]), str(item[2])
        words = item[3] if len(item) > 3 else None
        ws = [[round(float(a), 4), round(float(b), 4), str(w).strip()] for a, b, w in (words or []) if str(w).strip()]
        if not ws:
            ws = estimate_words(s, e, text)
        if ws:
            segs.append({"s": ws[0][0], "e": ws[-1][1], "words": ws, "estimated": not bool(words)})
    segs.sort(key=lambda g: g["s"])
    return segs


def from_captions(clips) -> list:
    return from_segments([(c.start, c.end, c.text) for c in sorted(clips, key=lambda c: c.start) if c.text.strip()])


def flat(tr: list) -> list:
    """[(segment index, word index, s, e, word), ...] in time order."""
    return [(i, j, w[0], w[1], w[2]) for i, g in enumerate(tr) for j, w in enumerate(g["words"])]


def word_at(tr: list, t: float):
    """(segment index, word index) of the word playing at t, or None."""
    f = flat(tr)
    starts = [x[2] for x in f]
    k = bisect.bisect_right(starts, t) - 1
    if 0 <= k < len(f) and f[k][2] <= t < f[k][3] + 1e-6:
        return f[k][0], f[k][1]
    return None


def cut(tr: list, a: float, b: float, ripple: bool) -> list:
    """Transcript after removing [a, b] from the sequence: words mostly inside go away; with ripple,
    later words move left by the gap (Extract), otherwise they stay (Lift)."""
    gap = b - a
    out = []
    for g in tr:
        ws = []
        for s, e, w in g["words"]:
            mid = (s + e) / 2
            if a - 1e-6 <= mid <= b + 1e-6:
                continue
            if ripple and s >= b - 1e-6:
                s, e = s - gap, e - gap
            elif ripple and e > b:                       # straddles the end: keep its tail
                s, e = a, e - gap
            elif e > a and s < a:                        # straddles the start: trim to the cut
                e = a
            ws.append([round(s, 4), round(e, 4), w])
        if ws:
            out.append({**g,"s": ws[0][0], "e": ws[-1][1], "words": ws})
    return out


def text_of(tr: list) -> str:
    return "\n".join(" ".join(w[2] for w in g["words"]) for g in tr)


def sources(pr, captions=False):
    """Small JSON-safe edit list. Keep the source clock even when razor changes clip IDs."""
    import hashlib
    import json

    def child_stamp(data, seen):
        if not data:
            return ""
        nested = [child_stamp(pr.seq_data(sid), seen | {sid}) for row in data.get("clips", [])
                  if (sid := row.get("seq_ref")) and sid not in seen]
        return hashlib.sha256(json.dumps([data, nested], sort_keys=True, default=str).encode()).hexdigest()

    kinds = {t.id:t.kind for t in pr.tracks}
    rows = []
    for c in pr.clips:
        if not c.enabled or (kinds.get(c.track_id) != "caption" if captions else
                             c.kind not in ("video","audio","nest")):
            continue
        stamp = child_stamp(pr.nest_source(c), {c.seq_ref,pr.seq_id}) if c.seq_ref or c.nested else ""
        rows.append(dict(id=c.id, track=c.track_id, kind=c.kind, path=c.text if captions else c.path,
                         seq=c.seq_ref, child=stamp, start=c.start, end=c.end, offset=c.in_point,
                         speed=c.speed, reverse=c.reverse, hold=c.hold, remap=c.remap,
                         keys=[list(k) for k in c.keyframes.get("remap", [])]))
    return sorted(rows, key=lambda r:(r["start"],r["id"]))


def reconcile(pr):
    """Map word midpoints through simple edits only. Ambiguity leaves the entire original intact."""
    src = pr.transcript_source
    old = src.get("signature", [])
    if not old or not isinstance(old[0], dict):
        return
    now = sources(pr, src["captions"])
    def review(row, why):
        src["review"] = [row["start"], row["end"], why]

    def lane(rows):
        return [r for r in rows if r["kind"]=="audio"] or rows

    def same(a,b):
        return all(a[k]==b[k] for k in ("track","kind","path","seq","child"))

    def finish(r):
        return r["offset"]+r["end"]-r["start"]

    before, after = lane(old), lane(now)
    for rows in (before,after):
        for i,r in enumerate(rows):
            if r["speed"]!=1 or r["reverse"] or r["hold"]>=0 or r["remap"]!=1 or r["keys"]:
                return review(r,"Time mapping changed")
            if i and r["start"] < rows[i-1]["end"]-1e-6:
                return review(r,"Overlapping speech sources")
    for r in now:
        if any(a["id"]==r["id"] and not same(a,r) for a in old):
            return review(r,"Source changed")
        matches = [a for a in old if same(a,r)]
        if not any(a["offset"]<=r["offset"]+1e-6 and finish(a)>=finish(r)-1e-6 for a in matches):
            return review(r,"New source, caption or nested content")
    if not after or (src["captions"] and len(after)<len(before)):
        return review(before[0],"Source removed")
    result = []
    for g in pr.transcript:
        groups = {}
        for start,end,word in g["words"]:
            mid = (start+end)/2
            a = next((r for r in before if r["start"]<=mid<r["end"]),None)
            if not a:
                return review(dict(start=start,end=end),"No unique source for word")
            anchor = a["offset"] + mid-a["start"]
            for r in after:
                if not same(a,r) or not r["offset"]<=anchor<finish(r):
                    continue
                parents = [b for b in before if same(b,r) and b["offset"]<=anchor<finish(b)]
                if len(parents)>1:
                    if r["id"] not in {b["id"] for b in parents}:
                        return review(r,"Repeated source range")
                    if r["id"]!=a["id"]:
                        continue
                delta = r["start"]-r["offset"]+a["offset"]-a["start"]
                groups.setdefault(r["id"],[]).append([round(max(r["start"], start+delta),6),
                                                      round(min(r["end"], end+delta),6),word])
        for ws in groups.values():
            result.append({**g,"s":ws[0][0],"e":ws[-1][1],"words":ws})
    pr.transcript = sorted(result,key=lambda g:g["s"])
    pr.mark_transcribed(src["captions"])
