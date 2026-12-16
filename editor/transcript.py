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
            segs.append({"s": ws[0][0], "e": ws[-1][1], "words": ws})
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
            out.append({"s": ws[0][0], "e": ws[-1][1], "words": ws})
    return out


def text_of(tr: list) -> str:
    return "\n".join(" ".join(w[2] for w in g["words"]) for g in tr)
