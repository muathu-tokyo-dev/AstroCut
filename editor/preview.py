"""Video preview files. One SQLite file per sequence, independently replaceable lossless frames."""
from __future__ import annotations

from bisect import bisect_right
import hashlib
import json
import math
import os
from pathlib import Path
import shutil
import sqlite3
import time

import cv2
from PyQt6.QtCore import QThread, pyqtSignal
from PyQt6.QtGui import QImage

from .model import Project, asdict, transition_lead
from .render import Renderer, image_view, visible_span


def digest(value):
    data = json.dumps(value, sort_keys=True, separators=(",", ":"), default=str).encode()
    return hashlib.blake2b(data, digest_size=16).hexdigest()


def stamp(path):
    try:
        st = os.stat(path)
        return st.st_size, st.st_mtime_ns
    except (OSError, ValueError):
        return None


def size(pr):
    # Match the Program Monitor's full playback raster. Never upscale smaller preview settings.
    scale = min(1., 960 / max(pr.width, pr.height),
                (pr.settings.get("preview_w") or pr.width) / pr.width,
                (pr.settings.get("preview_h") or pr.height) / pr.height)
    return tuple(max(2, int(n * scale) // 2 * 2) for n in (pr.width, pr.height))


def clip_key(pr, c, files, seen):
    state = asdict(c)
    for name in ("trans_in", "trans_out", "label", "group_id", "link_id", "color_label"):
        state.pop(name, None)
    from .lut_refs import references, fingerprint
    tables = {ref.path for ref in references(c, pr.seq_id) if ref.active}
    for path in (c.path, *tables):
        if path:
            if path not in files:
                files[path] = stamp(path)
            state.setdefault("dependencies", {})[path] = files[path]
            if path in tables:
                state.setdefault("tables", {})[path] = fingerprint(path, files[path])
    media = pr.media.get(c.path)
    if media:
        state["source"] = media.width, media.height, media.fps, media.duration, media.offline, media.field_mode, media.native_fps, media.video_format
    if c.kind == "nest" and c.seq_ref not in seen:
        sub = pr.nest_project(c)
        if sub:
            from .track_matte import sources
            if ids:=sources(sub):
                state["matte_ids"]=sorted(ids)
            state["child"] = (sub.width, sub.height, sub.rate, sub.settings, [
                (asdict(x), clip_key(sub, x, files, seen | {c.seq_ref}))
                for tr in sub.visual_tracks_bottom_up() if not tr.hidden
                for x in sub.clips_on(tr.id) if x.enabled])
    return digest(state)


def clip_cost(c):
    """Estimate CPU work, independently of whether a preview exists."""
    cost = sum((c.has_lumetri(), bool(c.mask), c.blend != "normal",
                abs(c.remap - 1.) > 1e-6 or "remap" in c.keyframes, abs(c.speed - 1.) > 1e-6))
    if c.kind in ("adjust", "nest") or any(e.get("on", True) for e in c.effects):
        cost += 3
    return cost


def spans(pr, files=None):
    """Sweep visible layer boundaries. Only hash state when reading/writing previews."""
    events = {}
    def add(a, b, cost, key, layer):
        a, b = round(a, 6), round(b, 6)
        if b <= a:
            return
        i = len(items)
        items.append(key)
        events.setdefault(a, []).append((i, cost, layer, True))
        events.setdefault(b, []).append((i, -cost, -layer, False))

    items = []
    base = (pr.width, pr.height, pr.clock.fps, size(pr),
            {k: v for k, v in pr.settings.items() if k.startswith(("preview_", "max_"))
             or k in ("linear_color", "color_space", "fields", "par", "sdr709")})
    from .track_matte import sources
    matte_ids=sources(pr)
    if matte_ids:
        base += (sorted(matte_ids),)
    for tr in pr.visual_tracks_bottom_up():
        if tr.hidden:
            continue
        find = pr.neighbor_finder(tr.id)
        for c in pr.clips_on(tr.id):
            if not c.enabled or c.kind == "audio":
                continue
            prev, nxt = find(c)
            a, b = visible_span(pr, c, (prev, nxt))
            key = clip_key(pr, c, files, {pr.seq_id}) if files is not None else None
            add(a, b, clip_cost(c), key, 1)
            if c.trans_in:
                add(a, min(b, a + c.trans_in["dur"]), 3, (c.id, "in", c.trans_in, bool(prev), 2), 0)
            if nxt and nxt.trans_in:
                x = c.end - transition_lead(nxt.trans_in)
                add(max(a, x), b, 3, (c.id, "pair", nxt.trans_in, 2), 0)
            elif c.trans_out:
                add(max(a, b - c.trans_out["dur"]), b, 3, (c.id, "out", c.trans_out, 2), 0)
    active = set()
    cost = layers = 0
    cuts = sorted(events)
    for a, b in zip(cuts, cuts[1:]):
        for i, dc, dn, enter in events[a]:
            cost += dc
            layers += dn
            (active.add if enter else active.discard)(i)
        if layers:
            key = digest((base, [items[i] for i in sorted(active)])) if files is not None else None
            yield a, b, 2 if cost + max(0, layers - 2) >= 3 else 1, key


def append_bar(out, a, b, level):
    if a >= b:
        return
    if out and out[-1][2] == level and abs(out[-1][1] - a) < 1e-6:
        out[-1] = out[-1][0], b, level
    else:
        out.append((a, b, level))


def render_segments(pr):
    bars = []
    for a, b, level, _ in spans(pr):
        append_bar(bars, a, b, level)
    return bars


def bounds(pr):
    fps = pr.clock.fps
    end = math.ceil(pr.duration() * fps - 1e-6)
    return max(0, pr.clock.frame(pr.in_point)), min(end, pr.clock.frame(pr.out_point)) if pr.out_point >= 0 else end


def connect(path):
    db = sqlite3.connect(path, timeout=1)
    try:
        db.execute("PRAGMA auto_vacuum=FULL")
        db.execute("CREATE TABLE IF NOT EXISTS frames (n INTEGER PRIMARY KEY, signature TEXT, image BLOB)")
        db.execute("CREATE TABLE IF NOT EXISTS export_frames (n INTEGER PRIMARY KEY, signature TEXT, image BLOB, checksum TEXT)")
        return db
    except sqlite3.Error:
        db.close()
        raise


def playback_frame(pr, t):
    # Continuous playback holds the current frame up to the next boundary.
    return math.floor(t * pr.clock.fps + 1e-7)


class FrameRanges:
    """Ordered, non-overlapping half-open runs with O(log runs) frame lookup."""
    def __init__(self):
        self.starts = []
        self.runs = []
        self.count = 0

    def add(self, start, end, key):
        self.starts.append(start)
        self.runs.append((start, end, key))
        self.count += end - start

    def __len__(self):
        return self.count

    def __iter__(self):
        for a, b, _ in self.runs:
            yield from range(a, b)

    def __contains__(self, n):
        i = bisect_right(self.starts, n) - 1
        return i >= 0 and n < self.runs[i][1]

    def __getitem__(self, n):
        if n not in self:
            raise KeyError(n)
        return self.runs[bisect_right(self.starts, n) - 1][2]


class PreviewCache:
    def __init__(self, session, tmp):
        self.s, self.tmp = session, Path(tmp)
        self.path = None
        self.db = None
        self.index_stamp = None
        self.stored = []
        self.hits = 0
        self.error = ""
        self.invalidate()

    def invalidate(self):
        self.bars = None
        self.valid = FrameRanges()
        self.files = {}

    def close(self):
        if self.db is not None:
            self.db.close()
        self.db = None
        self.index_stamp = None
        self.stored = []
        self.path = None
        self.invalidate()

    def location(self, sid=None):
        ini = os.environ.get("ASTROCUT_SETTINGS")
        root = Path(ini).parent if ini else Path(os.environ.get("LOCALAPPDATA", self.tmp)) / "AstroCut"
        if not self.s.path:
            root = self.tmp
        name = digest((os.path.normcase(os.path.abspath(self.s.path or ".")), sid or self.s.project.seq_id))
        return root / "Video Previews" / ("v1-" + name + ".sqlite")

    def saved_as(self, path):
        # A first Save should keep previews of all open and packed sequences.
        if self.s.path == path:
            return
        old = {sid: self.location(sid) for sid in self.s.project.sequence_ids()}
        self.close()
        self.s.path = path
        for sid, src in old.items():
            dst = self.location(sid)
            if src == dst or not src.is_file() or dst.exists():
                continue
            try:
                dst.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(src, dst)
            except OSError:
                pass  # Saving a project never depends on its regenerable cache.

    def refresh(self, force=False):
        pr = self.s.project
        path = self.location()
        if path != self.path:
            self.close()
            self.path = path
        if not force and self.bars is not None:
            return
        self.invalidate()
        self.error = ""
        self.bars = []
        self.runs = []
        fps = pr.clock.fps
        current = stamp(path)
        if current != self.index_stamp or force:
            self.stored = []
            self.index_stamp = current
            try:
                if current is not None:
                    if self.db is None:
                        self.db = connect(path)
                    for n, key in self.db.execute("SELECT n, signature FROM frames ORDER BY n"):
                        if self.stored and self.stored[-1][1:] == (n, key):
                            self.stored[-1] = self.stored[-1][0], n + 1, key
                        else:
                            self.stored.append((n, n + 1, key))
                elif self.db is not None:
                    self.db.close()
                    self.db = None
            except (OSError, sqlite3.Error) as exc:
                self.stored = []
                self.error = str(exc)
                if self.db is not None:
                    self.db.close()
                    self.db = None
                if getattr(exc, "sqlite_errorcode", None) in (sqlite3.SQLITE_CORRUPT, sqlite3.SQLITE_NOTADB):
                    # Preserve the damaged file for diagnosis. The next render builds a new cache.
                    try:
                        path.rename(path.with_suffix(f".{time.time_ns()}.corrupt"))
                        self.error = ""
                    except OSError as rename_error:
                        self.error = str(rename_error)
        index = 0
        for a, b, level, key in spans(pr, self.files if self.stored or force else None):
            start = max(0, math.ceil(a * fps - 1e-4))
            end = math.ceil(b * fps - 1e-4)
            if start >= end:
                continue
            while index < len(self.stored):
                left, right, signature = self.stored[index]
                if left >= end:
                    break
                if right <= end:
                    index += 1
                if right > start and signature == key:
                    left = max(start, left)
                    if left > start:
                        self.runs.append((start, left, level, key))
                        append_bar(self.bars, start / fps, left / fps, level)
                    start = min(right, end)
                    if start > left:
                        self.valid.add(left, start, key)
                        append_bar(self.bars, left / fps, start / fps, 0)
                if right > end:
                    break
            if start < end:
                self.runs.append((start, end, level, key))
                append_bar(self.bars, start / fps, end / fps, level)

    def changed_files(self):
        return ((self.path is not None and self.index_stamp != stamp(self.path)) or
                any(stamp(p) != sig for p, sig in self.files.items()))

    def plan(self, effects=False, selection=False):
        self.refresh(True)
        pr = self.s.project
        a, b = bounds(pr)
        regions = [(a, b)]
        if selection:
            regions = []
            for c in sorted(self.s.selected_clips(), key=lambda clip: clip.start):
                if c.kind == "audio" or not c.enabled or pr.track(c.track_id).hidden:
                    continue
                left, right = pr.clock.frame(c.start), pr.clock.frame(c.end)
                if regions and left <= regions[-1][1]:
                    regions[-1] = regions[-1][0], max(regions[-1][1], right)
                else:
                    regions.append((left, right))
            if not regions:
                return [], 0, 0
            a, b = regions[0][0], regions[-1][1]
        pending = []
        index = 0
        for i, j, level, key in self.runs:
            if effects and level != 2:
                continue
            while index < len(regions) and regions[index][1] <= i:
                index += 1
            k = index
            while k < len(regions) and regions[k][0] < j:
                left, right = regions[k]
                if max(left, i) < min(right, j):
                    pending.append((max(left, i), min(right, j), key))
                k += 1
        return pending, a, b

    def delete(self, marked):
        self.refresh()
        if self.db is None:
            return 0
        with self.db:
            if marked:
                count = self.db.execute("DELETE FROM frames WHERE n >= ? AND n < ?", bounds(self.s.project)).rowcount
            else:
                count = self.db.execute("DELETE FROM frames").rowcount
            if marked:
                count += self.db.execute("DELETE FROM export_frames WHERE n >= ? AND n < ?", bounds(self.s.project)).rowcount
            else:
                count += self.db.execute("DELETE FROM export_frames").rowcount
        self.refresh(True)
        return count

    def read(self, t, w, h):
        if self.bars is None:
            self.refresh()
        n = playback_frame(self.s.project, t)
        if n not in self.valid:
            return None
        try:
            row = self.db.execute("SELECT image FROM frames WHERE n=? AND signature=?", (n, self.valid[n])).fetchone()
            img = QImage.fromData(row[0], "PNG") if row else QImage()
            if not img.isNull():
                if img.width() != w or img.height() != h:
                    img = img.scaled(w, h)
                img = img.convertToFormat(QImage.Format.Format_RGB32)
                self.hits += 1
                return img, image_view(img)
            if row:
                with self.db:
                    self.db.execute("DELETE FROM frames WHERE n=? AND signature=?", (n, self.valid[n]))
        except sqlite3.Error as exc:
            self.error = str(exc)
        self.index_stamp = None
        self.invalidate()
        return None


class PreviewJob(QThread):
    progress = pyqtSignal(int, int, float)

    def __init__(self, project, path, runs, full=False):
        super().__init__()
        self.full = full
        self.project = Project.from_dict(project.to_dict())
        self.path, self.runs = path, runs
        self.total = sum(b - a for a, b, _ in runs)
        self.count = 0
        self.error = ""
        self.cancelled = False

    def run(self):
        db = None
        renderer = Renderer(export=self.full)
        started = time.monotonic()
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            db = connect(self.path)
            w, h = size(self.project)
            if self.full:
                from .export_previews import signature
                w,h = self.project.width, self.project.height
                export_key, files = signature(self.project)
            fps = self.project.clock.fps
            for part, (a, b, key) in enumerate(self.runs, 1):
                for n in range(a, b):
                    if self.isInterruptionRequested():
                        self.cancelled = True
                        db.commit()
                        return
                    if self.count % 12 == 0 and shutil.disk_usage(self.path.parent).free < 512 * 1024**2:
                        raise OSError("Not enough free space for video previews.")
                    img, arr = renderer.render(self.project, n / fps, w, h)
                    ok, png = cv2.imencode(".png", arr, [cv2.IMWRITE_PNG_COMPRESSION, 1])
                    if not ok:
                        raise OSError("Could not encode the preview frame.")
                    if self.full:
                        if any(stamp(p)!=old for p,old in files.items()):
                            raise OSError("Sources changed during rendering.")
                        db.execute("INSERT OR REPLACE INTO export_frames VALUES (?, ?, ?, ?)",
                                   (n, export_key, png.tobytes(), hashlib.sha256(png).hexdigest()))
                    else:
                        db.execute("INSERT OR REPLACE INTO frames VALUES (?, ?, ?)", (n, key, png.tobytes()))
                    self.count += 1
                    if self.count % 12 == 0:
                        db.commit()
                    self.progress.emit(part, self.count, time.monotonic() - started)
            db.commit()
        except Exception as exc:
            self.error = str(exc) or type(exc).__name__
        finally:
            if db is not None:
                db.close()
            renderer.clear()
