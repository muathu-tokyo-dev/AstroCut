"""Trạng thái phiên làm việc + các thao tác dựng dùng chung cho mọi panel."""
from __future__ import annotations

import copy
import math
import os
from uuid import uuid4
import re
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager

from PyQt6.QtCore import QObject, QTimer, pyqtSignal

from . import ffmpeg_utils as fu
from dataclasses import asdict

from .model import (BIN_SEP, DEFAULT_STILL, MIN_CLIP, TIMED_KINDS, Clip, History, MediaInfo, Project, Track,
                    bin_join, bin_leaf, bin_parent, bin_within, default_tracks, media_kind_from_ext, media_missing, new_id)


class Session(QObject):
    projectReset = pyqtSignal()
    graphicSelected = pyqtSignal(str, str)
    active_graphic = ("", "")

    def select_graphic(self, clip_id, layer_id):
        self.active_graphic = (clip_id, layer_id)
        self.graphicSelected.emit(clip_id, layer_id)

    changed = pyqtSignal()               # mọi thay đổi cần vẽ lại
    structureChanged = pyqtSignal()      # thêm/bớt track hoặc clip
    selectionChanged = pyqtSignal()
    playheadChanged = pyqtSignal(float)
    mediaAdded = pyqtSignal(object)      # MediaInfo
    batchDone = pyqtSignal()             # the end of a batch() (import, undo): views rebuild once
    mediaRemoved = pyqtSignal(str)
    message = pyqtSignal(str, int)
    toolChanged = pyqtSignal(str)
    sequencesChanged = pyqtSignal()      # a sequence was added, renamed, removed or opened
    offlineChanged = pyqtSignal()        # a media file went missing (Media Offline) or came back
    linkedSelectionChanged = pyqtSignal(bool)
    projectOpened = pyqtSignal()
    sequenceLeaving = pyqtSignal()
    sequenceEntered = pyqtSignal()
    binMoved = pyqtSignal(str, str)
    mediaRenamed = pyqtSignal(str)
    itemsChanged = pyqtSignal()          # a synthetic Project item was added or edited

    def __init__(self):
        super().__init__()
        self.project = Project()
        self.path: str | None = None
        self.saved_revision = None
        self.dirty = False
        self.history = History()
        self.recovery_id = uuid4().hex
        self.selected: list[str] = []
        self.playhead = 0.0
        self.tool = "select"
        self.snapping = True
        from .recent import settings
        self.linked_selection = str(settings().value("linked_selection", "true")).lower() not in ("false", "0")
        self.audio_version = 0
        self.clipboard: list[dict] = []
        self._playheads: dict[str, float] = {}     # playhead of each sequence while another is open
        self.closed_tabs: set[str] = set()         # sequences whose Timeline tab is closed (view state only)
        self.restoring = False                     # True while projectReset is sent for an undo / redo
        self.auto_view: dict[str, str] = {}        # audio track id -> "volume" | "pan" shown on the Timeline
        self.offline: set[str] = set()             # media paths whose file is missing (Media Offline)
        self._relinks: dict[str, str] = {}         # Link Media: new path -> old path (for undo)
        self._removed: set[str] = set()            # Remove Missing Media: paths removed (for redo)
        self._hist_timer = QTimer(self)
        self._hist_timer.setSingleShot(True)
        self._hist_timer.setInterval(500)
        self._hist_timer.timeout.connect(self.commit)
        self.batching = 0

    # ------------------------------------------------ dự án
    def reset(self, project: Project, path: str | None):
        self.project = project
        self.path = path
        from .recovery import revision
        self.saved_revision = revision(path) if path else None
        self.project_clipboard = []
        self.recovery_id = uuid4().hex
        self.projectOpened.emit()
        self.selected = []
        self.playhead = 0.0
        self._playheads = {}
        self.closed_tabs = set()
        self.mask_focus = None      # (clip id, effect id): the Program Monitor edits that effect's mask
        self.history.reset(project)
        self.dirty = False
        self.audio_version += 1
        self._relinks = {}
        self._removed = set()
        self.offline = {p for p in self.media_paths() if media_missing(p, fresh=True) or getattr(self.project.media.get(p), "offline", False)}
        self.projectReset.emit()
        self.selectionChanged.emit()
        self.playheadChanged.emit(0.0)
        self.sequencesChanged.emit()

    def commit(self, *, label: str = "", audio: bool = True):
        """Ghi lịch sử sau một thao tác hoàn chỉnh."""
        self._hist_timer.stop()
        if self.project.no_seq and self.project.clips:     # a clip landed in the hidden sequence: show it
            self.project.no_seq = False
            QTimer.singleShot(0, self.sequencesChanged.emit)
        if self.project.transcript and self.project.transcript_stale():
            from .transcript import reconcile
            reconcile(self.project)
        if self.history.push(self.project):
            if label:
                self.history.labels[self.history.index] = label
            self.dirty = True
            if audio:
                self.audio_version += 1
        self.changed.emit()

    def set_master_volume(self, db: float, commit: bool = True):
        """The open sequence's Mix (master) volume in dB. While dragging (commit False) it is heard at once
        in the live mix; the history step is written when the drag ends."""
        from .model import MIX_MAX_DB, MIX_MIN_DB
        db = round(max(MIX_MIN_DB, min(MIX_MAX_DB, float(db))), 2)
        if abs(db - self.project.master_volume) < 1e-9 and not commit:
            return
        self.project.master_volume = db
        if commit:
            self.commit()
        else:
            self.dirty = True
            self.changed.emit()

    def live(self, audio=False):
        """Thay đổi liên tục (đang kéo thanh trượt…): vẽ lại ngay, ghi lịch sử sau."""
        self.dirty = True
        if audio:
            self.audio_version += 1
        self._hist_timer.start()
        self.changed.emit()

    def structure(self):
        self.commit()
        self.structureChanged.emit()

    @contextmanager
    def batch(self):
        """Several changes in a row (an import, an undo's signals): views that rebuild on each signal may
        wait for batchDone instead (`batching` is non-zero until then)."""
        self.batching = getattr(self, "batching", 0) + 1
        try:
            yield
        finally:
            self.batching -= 1
            if not self.batching:
                self.batchDone.emit()

    def restore(self, proj: Project | None):
        if proj is None:
            return
        with self.batch():
            self._restore(proj)

    def _restore(self, proj: Project):
        # media imported after that state stays (undo never un-imports), except the new path of a Link
        # Media that is being undone: the old, offline path comes back instead
        olds = {v: k for k, v in self._relinks.items()}
        keep = {k: v for k, v in self.project.media.items()
                if k in proj.media or not ((k in self._relinks and self._relinks[k] in proj.media) or
                                           (k in olds and olds[k] in proj.media) or k in self._removed)}
        proj.media = keep | proj.media
        proj.switch(self.project.seq_id)      # undo keeps the sequence that is open (if it still exists)
        self.project = proj
        self.closed_tabs.discard(proj.seq_id)  # undo can remove the active duplicate
        self.selected = [s for s in self.selected if proj.clip(s)]
        self.dirty = True
        self.audio_version += 1
        self.offline = {p for p in self.media_paths() if media_missing(p) or getattr(self.project.media.get(p), "offline", False)}
        self.restoring = True       # undo / redo / History: the same project, not a newly opened one
        try:
            self.projectReset.emit()
        finally:
            self.restoring = False
        self.selectionChanged.emit()
        self.sequencesChanged.emit()
        self.offlineChanged.emit()

    # ------------------------------------------------ media offline / Link Media
    def media_paths(self) -> set[str]:
        """Every media file the project refers to: Project items and the clips of all sequences."""
        out = set(self.project.media)
        for c in self.project.all_clips():
            p = c.path if isinstance(c, Clip) else c.get("path", "")
            if p:
                out.add(p)
        return out

    def is_offline(self, path: str) -> bool:
        return bool(path) and (path in self.offline or media_missing(path))

    def offline_text(self, path: str) -> str:
        m = self.project.media.get(path)
        name = m.display if m is not None else os.path.basename(path)
        if m and m.offline:
            return f"Media Offline: {name}. Use Link Media to reconnect."
        return (f"Media Offline: \"{name}\" was moved, renamed or deleted (last seen at {path}). "
                "Right-click it in the Project panel > Link Media… to find it.")

    def check_offline(self) -> list[str]:
        """Look at the disk again; returns the paths that went offline since the last check."""
        off = {p for p in self.media_paths() if media_missing(p, fresh=True) or getattr(self.project.media.get(p), "offline", False)}
        gone = sorted(off - self.offline)
        if off != self.offline:
            self.offline = off
            self.audio_version += 1      # live-mix stems of those files must be rebuilt
            self.offlineChanged.emit()
            self.changed.emit()
        return gone

    def _replace_path(self, old: str, new: str):
        pr = self.project
        for c in pr.clips:
            if c.path == old:
                c.path = new
            if c.unrendered.get("path") == old:
                c.unrendered["path"] = new
            if old in c.takes:
                c.takes = [new if x == old else x for x in c.takes]
        for d in pr.packed.values():
            for c in d.get("clips", []):
                if c.get("path") == old:
                    c["path"] = new
                if c.get("unrendered", {}).get("path") == old:
                    c["unrendered"]["path"] = new
                if old in c.get("takes", []):
                    c["takes"] = [new if x == old else x for x in c["takes"]]
        for x in pr.subclips:
            if x.get("path") == old:
                x["path"] = new
        if old in pr.item_labels:
            pr.item_labels[new] = pr.item_labels.pop(old)
        if old in pr.freeform and new not in pr.freeform:
            pr.freeform[new] = pr.freeform.pop(old)

    def relink(self, old: str, new: str) -> bool:
        """Link Media: point every use of an offline file at the file found at `new`. The Project item keeps
        its name, bin and metadata; its technical data (duration, size…) is read from the new file."""
        pr = self.project
        if not new or not os.path.isfile(new):
            return False
        new = self.canon(os.path.normpath(new))
        if new == old:
            m = pr.media.get(old)
            if m and m.offline:
                m.offline = False
                self.commit()
            media_missing(new, fresh=True)
            self.check_offline()
            return True
        m = pr.media.get(old)
        info = None
        if fu.ffmpeg_ok():
            try:
                info = fu.probe(new)
            except Exception as ex:
                self.message.emit(f"Cannot use {os.path.basename(new)}: {ex}", 6000)
                return False
        if m is not None and info is not None and info.kind != m.kind:
            self.message.emit(f"{os.path.basename(new)} is {info.kind}, but {m.display} was {m.kind}.", 6000)
            return False
        if m is not None:
            pr.media.pop(old)
            if new not in pr.media:
                m.path = new
                m.offline = False
                if info is not None:
                    # A stale native tag would mask the newly linked XMP
                    # label, or leave it without the replacement file's tag.
                    if "xmp_start_timecode" in m.video_format or "xmp_start_timecode" in info.video_format:
                        m.timecode = info.timecode
                    for k in ("duration", "width", "height", "fps", "has_audio", "audio_streams", "video_format"):
                        setattr(m, k, getattr(info, k))
                if m.proxy and not os.path.isfile(m.proxy):
                    m.proxy = ""
                pr.media[new] = m
        self._replace_path(old, new)
        self._relinks[new] = old
        media_missing(new, fresh=True)
        self.offline.discard(old)
        self.audio_version += 1
        self.commit()
        self.structureChanged.emit()
        self.offlineChanged.emit()
        if m is not None and info is not None and m.duration + 1e-3 < max(
                (c.in_point + c.source_duration for c in pr.clips if c.path == new and c.kind in ("video", "audio")),
                default=0.0):
            self.message.emit(f"{m.display} is shorter than before: clips past its end show nothing.", 6000)
        return True

    def match_target(self) -> Clip | None:
        """Topmost targeted picture first, then targeted sound. A cut belongs to the incoming clip."""
        for kind in ("video", "audio"):
            for tr in self.project.tracks_of(kind):
                if not tr.targeted or (tr.hidden if kind == "video" else tr.muted):
                    continue
                for c in self.project.clips_on(tr.id):
                    if c.enabled and c.path and c.kind in ("video", "audio", "image") and c.start <= self.playhead < c.end:
                        return c
        return None

    def replace_edit(self, clips, path, source_in=0., match=None, limit=None) -> bool:
        """Replace timeline instances only. Validate the entire selection before changing any clip."""
        def reject(reason):
            self.message.emit("Replace With Clip: " + reason, 5000)
            return False

        m = self.project.media.get(path)
        if not clips or m is None:
            return reject("Select a timeline clip and a source media file.")
        if self.is_offline(path):
            return reject("The source media is offline.")
        # A split edit is one source range: a late audio start must keep its offset.
        ranges = {}
        for c in clips:
            group = c.link_id or c.id
            left, right = ranges.get(group, (c.start, c.end))
            ranges[group] = min(left, c.start), max(right, c.end)
        plan = []
        for c in clips:
            if self.track_locked(c.track_id):
                return reject("A destination track is locked.")
            if c.kind not in ("video", "audio", "image") or not c.path:
                return reject("Only media clips can be replaced.")
            if c.kind == "audio":
                if c.stream >= m.n_audio:
                    return reject("Missing audio stream. Drag Video Only to replace just the picture.")
            elif c.kind != m.kind:
                return reject("Select a source of the same media type.")
            left, right = ranges[c.link_id or c.id]
            if match is not None and not left <= self.playhead < right:
                return reject("Move the sequence playhead inside the target clip.")
            start = max(0., source_in)
            hold = -1.
            if c.kind == "image":
                start = 0.
            elif c.hold >= 0:
                hold = start = match if match is not None else start
                if not 0 <= start < (m.duration if limit is None else min(m.duration, limit)):
                    return reject("The held frame is outside the new source.")
            else:
                if match is None:
                    start += (right - c.end if c.reverse else c.start - left) * c.speed
                elif c.start <= self.playhead < c.end:
                    start = match - (c.src_time(self.playhead) - c.in_point)
                else:
                    # The other half of a J/L cut covers the playhead.
                    dt = c.end - self.playhead if c.reverse else self.playhead - c.start
                    start = match - dt * c.speed
                span = c.source_duration if c.reverse else c.remap_offset(c.duration) * c.speed
                end = min(m.duration, limit) if limit is not None else m.duration
                if start < -1e-6 or start + span > end + 1e-6 or start >= end:
                    return reject("Insufficient source media for the existing edit.")
            plan.append((c, max(0., start), hold))

        invalidated = False
        for c, start, hold in plan:
            if (c.path, c.in_point, c.hold) != (path, start, hold):
                for fx in c.effects:
                    if fx["type"] == "warp_stabilizer" and "analysis" in fx:
                        del fx["analysis"]
                        invalidated = True
            c.path, c.in_point, c.hold = path, start, hold
        self.structure()
        note = " Reanalyze Warp Stabilizer." if invalidated else ""
        self.message.emit("Replaced with " + m.display + "." + note, 4000)
        return True

    def replace_footage(self, old: str, new: str) -> bool:
        """Replace Footage: the Project item `old` (and every clip in every sequence and every subclip that
        uses it) now uses the file `new`. In / out points are clamped to the new file's duration. One undo step."""
        pr = self.project
        m = pr.media.get(old)
        if m is None or not new or not os.path.isfile(new):
            return False
        new = self.canon(os.path.normpath(new))
        if new == old:
            return False
        info = None
        if fu.ffmpeg_ok():
            try:
                info = fu.probe(new)
            except Exception as ex:
                self.message.emit(f"Cannot use {os.path.basename(new)}: {ex}", 6000)
                return False
        if info is not None and info.kind != m.kind:
            self.message.emit(f"{os.path.basename(new)} is {info.kind}, but {m.display} is {m.kind}.", 6000)
            return False
        pr.media.pop(old)
        if new in pr.media:              # the file is in the project already: its item takes over
            m = pr.media[new]
        else:
            m.path = new
            if info is not None:
                for k in ("duration", "width", "height", "fps", "has_audio", "audio_streams", "video_format"):
                    setattr(m, k, getattr(info, k))
            m.proxy = ""                 # the proxy was made from the old file
            m.poster = -1.0
            pr.media[new] = m
        self._replace_path(old, new)
        if m.kind in ("video", "audio") and m.duration > 0:
            dur = m.duration

            def clamp(inp, sd, speed):
                sp = max(1e-6, speed)
                inp = min(max(0.0, inp), max(0.0, dur - MIN_CLIP * sp))
                return inp, max(MIN_CLIP, min(sd, (dur - inp) / sp))
            for c in pr.clips:
                if c.path == new and c.kind in ("video", "audio"):
                    c.in_point, c.duration = clamp(c.in_point, c.duration, c.speed)
            for d in pr.packed.values():
                for c in d.get("clips", []):
                    if c.get("path") == new and c.get("kind") in ("video", "audio"):
                        c["in_point"], c["duration"] = clamp(c.get("in_point", 0.0), c.get("duration", 0.0),
                                                             c.get("speed", 1.0))
            for x in pr.subclips:
                if x.get("path") == new:
                    a = min(max(0.0, x.get("in", 0.0)), max(0.0, dur - MIN_CLIP))
                    x["in"], x["out"] = round(a, 4), round(max(a + MIN_CLIP, min(x.get("out", dur), dur)), 4)
        self._relinks[new] = old
        media_missing(new, fresh=True)
        self.offline.discard(old)
        self.audio_version += 1
        self.commit()
        self.structureChanged.emit()
        self.offlineChanged.emit()
        self.selectionChanged.emit()
        return True

    def remove_media(self, paths) -> int:
        """Remove Project items and every clip / subclip that uses them (all sequences); returns the number
        of clips removed. Used for offline media nobody wants back (undo restores them)."""
        ps = set(paths)
        pr = self.project
        n = sum(1 for c in pr.all_clips() if (c.path if isinstance(c, Clip) else c.get("path")) in ps)
        pr.clips = [c for c in pr.clips if c.path not in ps]
        for d in pr.packed.values():
            d["clips"] = [c for c in d.get("clips", []) if c.get("path") not in ps]
        pr.subclips = [x for x in pr.subclips if x.get("path") not in ps]
        for p in ps:
            pr.media.pop(p, None)
            pr.item_labels.pop(p, None)
            pr.freeform.pop(p, None)
        self.selected = [i for i in self.selected if pr.clip(i)]
        self.offline -= ps
        self._removed |= ps
        self.audio_version += 1
        self.structure()
        self.selectionChanged.emit()
        self.offlineChanged.emit()
        return n

    def undo(self):
        if self._hist_timer.isActive():     # a slider / scrub change not recorded yet: record it, then undo it
            self.commit()
        self.restore(self.history.undo())

    def redo(self):
        self._hist_timer.stop()
        self.restore(self.history.redo())

    # ------------------------------------------------ sequences
    def switch_sequence(self, sid: str) -> bool:
        """Open another sequence in the Timeline / Program Monitor (not an edit: no undo step)."""
        pr = self.project
        if sid == pr.seq_id or sid not in pr.sequence_ids():
            return False
        if self._hist_timer.isActive():
            self.commit()
        self.sequenceLeaving.emit()
        self._playheads[pr.seq_id] = self.playhead
        self.closed_tabs.discard(sid)
        pr.switch(sid)
        self.selected = []
        self.playhead = self._playheads.get(sid, 0.0)
        self.audio_version += 1
        self.projectReset.emit()
        self.selectionChanged.emit()
        self.playheadChanged.emit(self.playhead)
        self.sequencesChanged.emit()
        self.sequenceEntered.emit()
        return True

    def _unique_seq_name(self, base: str) -> str:
        names = {m["name"] for m in self.project.seqs}
        n = 1
        while f"{base} {n:02d}" in names:
            n += 1
        return f"{base} {n:02d}"

    def duplicate_sequences(self, ids: list[str], commit=True) -> list[str]:
        """Copy the actual edits, sharing only project assets and references to nested sequences."""
        pr = self.project
        ids = list(dict.fromkeys(ids))
        if not ids or pr.no_seq or not set(ids).issubset(pr.sequence_ids()):
            return []
        if self._hist_timer.isActive():
            self.commit()
        plans = []
        for sid in ids:
            meta = pr.seq_meta(sid)
            # seq_data packs the live sequence into new containers; inactive ones are borrowed.
            data = pr.seq_data(sid)
            if sid != pr.seq_id:
                data = copy.deepcopy(data)
            if data is None:
                return []
            tracks = {tr["id"]: new_id() for tr in data.get("tracks", [])}
            for tr in data.get("tracks", []):
                tr["id"] = tracks[tr["id"]]
            for patch in ("patch_video", "patch_audio"):
                if data.get(patch) in tracks:
                    data[patch] = tracks[data[patch]]
            # Local effect IDs must still match fx keyframes and mixer automation.
            groups, links, clip_ids = {}, {}, {}
            for clip in data.get("clips", []):
                if clip.get("track_id") not in tracks:
                    return []
                clip_ids[clip["id"]] = clip["id"] = new_id()
                clip["track_id"] = tracks[clip["track_id"]]
                matte = clip.get("track_matte") or {}
                if matte.get("track") in tracks:
                    matte["track"] = tracks[matte["track"]]
                if clip.get("follow_track"):
                    clip["follow_track"] = tracks.get(clip["follow_track"], "")
                for field, mapping in (("group_id", groups), ("link_id", links), ("sync_pair_id", links)):
                    old = clip.get(field)
                    if old:
                        if old not in mapping:
                            mapping[old] = new_id()
                        clip[field] = mapping[old]
            # Translate the stored snapshot, not current content: a stale edit must stay stale.
            signature = data.get("transcript_source", {}).get("signature", [])
            if signature and all(isinstance(row, dict) for row in signature):
                for row in signature:
                    if row.get("track") in tracks:
                        row["track"] = tracks[row["track"]]
                    if row.get("id") in clip_ids:
                        row["id"] = clip_ids[row["id"]]
                signature.sort(key=lambda row: (row.get("start",0), row.get("id","")))
            if "camera_layout" in meta:
                layout = meta["camera_layout"]
                meta = {**meta, "camera_layout": {
                    **layout, "order": [tracks[k] for k in layout["order"] if k in tracks],
                    "names": {tracks[k]: v for k, v in layout["names"].items() if k in tracks}}}
            plans.append((meta, data))
        copies = []
        for meta, data in plans:
            name = self._unique_seq_name(meta["name"] + " Copy")
            new = pr.add_sequence(name, data)
            pr.seq_meta(new)["bin"] = meta.get("bin", "")
            if meta.get("multicam"):
                pr.seq_meta(new)["multicam"]=True
                if "camera_layout" in meta:
                    pr.seq_meta(new)["camera_layout"] = meta["camera_layout"]
            self.closed_tabs.add(new)
            copies.append(new)
        if commit:
            self.commit(label="Duplicate Sequence")
            self.sequencesChanged.emit()
        return copies

    def new_sequence(self, name: str = "", width: int | None = None, height: int | None = None,
                     fps: int | None = None, settings: dict | None = None,
                     tracks: tuple[int, int] | None = None, bin_name="") -> str:
        """File > New > Sequence: an empty sequence (settings of the open one unless given), opened.
        settings: the New Sequence dialog's choices (Project.settings); tracks: (video, audio) counts."""
        pr = self.project
        tr_dicts = [asdict(t) for t in default_tracks(*(tracks or (2, 2)))]
        if pr.no_seq:       # no sequence shown: the hidden, empty open one becomes the new sequence
            pr.clear_active()
            pr.width, pr.height, pr.fps = width or pr.width, height or pr.height, fps or pr.fps
            pr.tracks = default_tracks(*(tracks or (2, 2)))
            pr.settings = dict(settings or {})
            pr.seq_meta(pr.seq_id)["name"] = name.strip() or self._unique_seq_name("Sequence")
            if bin_name in pr.bins:
                pr.seq_meta(pr.seq_id)["bin"] = bin_name
            pr.no_seq = False
            self.commit()
            self.projectReset.emit()
            self.sequencesChanged.emit()
            return pr.seq_id
        content = {"width": width or pr.width, "height": height or pr.height, "fps": fps or pr.fps,
                   "tracks": tr_dicts, "clips": [], "settings": dict(settings or {})}
        sid = pr.add_sequence(name.strip() or self._unique_seq_name("Sequence"), content)
        if bin_name in pr.bins:
            pr.seq_meta(sid)["bin"] = bin_name
        self.switch_sequence(sid)
        self.commit()
        return sid

    def _media_seq_name(self, path: str) -> str:
        m = self.project.media.get(path)
        base = os.path.splitext(m.display if m else os.path.basename(path))[0] or "Sequence"
        names = {x["name"] for x in self.project._metas()}
        name, n = base, 2
        while name in names:
            name, n = f"{base} {n}", n + 1
        return name

    def sequence_from_media(self, path: str) -> str | None:
        """New Sequence From Clip: frame size, frame rate and name of the clip, the clip placed at 0."""
        m = self.project.media.get(path) or self.ensure_media(path)
        if m is None or m.kind != "video" or m.width <= 0:
            return None
        path = m.path  # canonical
        sid = self.new_sequence(self._media_seq_name(path), m.width, m.height, max(1, round(m.fps or 30)),
                                settings={"rate": round(float(m.fps or 30), 3)}, bin_name=m.bin)
        self.place_media(path, 0.0, None)
        self.structure()
        return sid

    def clip_mismatch(self, path: str) -> MediaInfo | None:
        """The video file whose frame size / rate differs from the open, still empty sequence (None if it
        matches, is no video, or the sequence has clips already)."""
        pr = self.project
        if pr.clips:
            return None
        try:
            m = self.ensure_media(path)
        except Exception:
            return None
        if m is None or m.kind != "video" or m.width <= 0:
            return None
        same = (m.width, m.height) == (pr.width, pr.height) and abs((m.fps or 30) - pr.rate) < 0.01
        return None if same else m

    def conform_to_media(self, path: str, ask=None) -> bool:
        """The first clip put into an empty sequence. An untouched sequence (default name) takes the clip's
        name. When the clip's frame size / rate differ: ask(MediaInfo) -> True changes the sequence to match
        (Clip Mismatch Warning); without `ask` only an untouched sequence is changed."""
        pr = self.project
        meta = pr.seq_meta(pr.seq_id)
        made = pr.no_seq
        if pr.no_seq:       # media dropped into the empty Timeline: it makes the sequence (named after it)
            meta["name"] = "Sequence 01"
            pr.no_seq = False
            self.sequencesChanged.emit()
        if pr.clips or meta is None:
            return False
        untouched = bool(re.fullmatch(r"Sequence \d+", meta["name"]))
        try:
            m = self.ensure_media(path)
        except Exception:
            return False
        if m is None or m.kind != "video" or m.width <= 0:
            return False
        name = self._media_seq_name(m.path) if untouched else None
        if self.clip_mismatch(m.path) is None:
            return bool(name) and self.sequence_settings(pr.seq_id, name)
        change = untouched if (ask is None or made) else bool(ask(m))
        if not change:
            return bool(name) and self.sequence_settings(pr.seq_id, name)
        return self.sequence_settings(pr.seq_id, name, m.width, m.height, max(1, round(m.fps or 30)),
                                      settings={**pr.settings, "rate": round(float(m.fps or 30), 3)})

    def rename_sequence(self, sid: str, name: str) -> bool:
        m = self.project.seq_meta(sid)
        if m is None or not name.strip() or m["name"] == name.strip():
            return False
        m["name"] = name.strip()
        self.commit()
        self.sequencesChanged.emit()
        return True

    def sequence_settings(self, sid: str, name: str | None = None, width: int | None = None,
                          height: int | None = None, fps: int | None = None, settings: dict | None = None) -> bool:
        """Sequence > Sequence Settings: rename / resize / change the timebase of a sequence (one undo step).
        settings: the dialog's other choices (Project.settings), replacing the old ones when given."""
        pr = self.project
        m = pr.seq_meta(sid)
        d = pr.seq_data(sid)
        if m is None or d is None:
            return False
        new = {"width": int(width or d["width"]), "height": int(height or d["height"]), "fps": int(fps or d["fps"])}
        if settings is not None:
            new["settings"] = dict(settings)
        name = (name or "").strip() or m["name"]
        if name == m["name"] and all(d.get(k, {} if k == "settings" else None) == v for k, v in new.items()):
            return False
        m["name"] = name
        if sid == pr.seq_id:
            pr.width, pr.height, pr.fps = new["width"], new["height"], new["fps"]
            if settings is not None:
                pr.settings = dict(settings)
        else:   # a new dict, so render caches keyed on the stored dict see the change
            pr.packed[sid] = {**d, **new}
        self.commit()
        if sid == pr.seq_id:
            self.projectReset.emit()
        self.sequencesChanged.emit()
        return True

    def close_tab(self, sid: str) -> bool:
        """Close a sequence's Timeline tab (the sequence stays in the project). The last open tab stays."""
        pr = self.project
        open_ids = [i for i in pr.sequence_ids() if i not in self.closed_tabs]
        if sid not in open_ids or len(open_ids) < 2:
            return False
        if sid == pr.seq_id:
            k = open_ids.index(sid)
            self.switch_sequence(open_ids[k + 1] if k + 1 < len(open_ids) else open_ids[k - 1])
        self.closed_tabs.add(sid)
        self.sequencesChanged.emit()
        return True

    def delete_sequence(self, sid: str) -> bool:
        pr = self.project
        if pr.no_seq or sid not in pr.sequence_ids():
            return False
        if len(pr.sequence_ids()) < 2:
            # the last one: everything in it goes, the Timeline shows "(no sequences)" (Undo brings it back)
            pr.clear_active()
            pr.no_seq = True
            self.selected = []
            self.playhead = 0.0
            pr.freeform.pop("seq:" + sid, None)
            self.commit()
            self.projectReset.emit()
            self.selectionChanged.emit()
            self.playheadChanged.emit(0.0)
            self.sequencesChanged.emit()
            return True
        if sid in pr.used_sequences():
            self.message.emit("This sequence is nested in another sequence: delete those nested clips first.", 5000)
            return False
        if sid == pr.seq_id:
            ids = pr.sequence_ids()
            self.switch_sequence(ids[ids.index(sid) - 1] if ids.index(sid) else ids[1])
        pr.remove_sequence(sid)
        self.closed_tabs.discard(sid)
        pr.freeform.pop("seq:" + sid, None)
        self._playheads.pop(sid, None)
        self.commit()
        self.sequencesChanged.emit()
        return True

    def place_sequence(self, sid: str, t: float, track_id: str | None = None, mode: str = "overwrite") -> Clip | None:
        """Drop a sequence into the open one: a nest clip that shows it (picture and sound)."""
        pr = self.project
        if sid not in pr.sequence_ids():
            return None
        if pr.reaches(sid, pr.seq_id):
            self.message.emit("A sequence cannot be nested inside itself.", 4000)
            return None
        dur = pr.seq_duration(sid)
        if dur < MIN_CLIP:
            self.message.emit("That sequence is empty.", 3000)
            return None
        t = max(0.0, t)
        tr = pr.track(track_id) if track_id else None
        if tr is None or tr.kind != "video" or tr.locked:
            tr = self._pick_track("video", None, t, dur)
        if mode == "insert":
            self.ripple_insert_space(t, dur, [tr.id])
        else:
            self.clear_range(tr.id, t, t + dur)
        c = Clip("nest", tr.id, t, dur, seq_ref=sid, label=pr.seq_meta(sid)["name"])
        pr.clips.append(c)
        if pr.seq_meta(sid).get("multicam"):
            c.camera = 1
            from .multicam import cameras
            c.camera_id = next(iter(cameras(pr, c)), "")
        self._pair_nest(c)
        return c

    def _pair_nest(self, nest, preferred=None):
        pr = self.project
        sub = pr.nest_project(nest)
        if not sub or not any(c.kind in ("audio", "nest") for c in sub.clips):
            return
        tr = self._free_track("audio", nest.start, nest.duration, preferred)
        nest.split_audio = True
        nest.link_id = new_id()
        snd = Clip("audio", tr.id, nest.start, nest.duration, seq_ref=nest.seq_ref,
                   label=nest.label, link_id=nest.link_id)
        pr.clips.append(snd)
        return snd

    def goto_history(self, i: int):
        """History panel: go back (or forward) to state i."""
        self._hist_timer.stop()
        self.restore(self.history.goto(i))

    # ------------------------------------------------ chọn / đầu phát / công cụ
    def primary(self) -> Clip | None:
        return self.project.clip(self.selected[-1]) if self.selected else None

    def selected_clips(self) -> list[Clip]:
        return self.project.clips_by_ids(self.selected)

    def selection_ids(self, ids, linked=None, grouped=True):
        linked = self.linked_selection if linked is None else linked
        ids = [i for i in ids if i]
        clips = self.project.clips_by_ids(ids) if grouped or linked else []
        if grouped:
            gids = {c.group_id for c in clips if c.group_id}
            if gids:
                chosen = set(ids)
                extra = [c for c in self.project.clips if c.group_id in gids and c.id not in chosen]
                ids = [c.id for c in extra] + ids
                clips = extra + clips
        if linked:
            links = {c.link_id: [] for c in clips if c.link_id}
            if links:
                for c in self.project.clips:
                    if c.link_id in links:
                        links[c.link_id].append(c.id)
            more = [i for c in clips for i in links.get(c.link_id, ()) if i != c.id]
            ids = more + ids    # clip được bấm là "chính" (cuối danh sách)
        return list(dict.fromkeys(ids))

    def select(self, ids, add=False, linked=None, grouped=True):
        ids = self.selection_ids(ids, linked, grouped)
        new = ids
        if add:
            selected = set(self.selected)
            new = self.selected + [i for i in ids if i not in selected]
        if new != self.selected:
            self.selected = new
            self.selectionChanged.emit()

    def set_linked_selection(self, on: bool):
        """Timeline > Linked Selection (kept in settings)."""
        self.linked_selection = bool(on)
        from .recent import settings
        settings().setValue("linked_selection", self.linked_selection)
        self.linkedSelectionChanged.emit(self.linked_selection)

    def set_playhead(self, t: float):
        t = max(0.0, t)
        if abs(t - self.playhead) > 1e-9:
            self.playhead = t
            self.playheadChanged.emit(t)

    def set_tool(self, tool: str):
        if tool != "pen":
            self.pen_effect = None
            self.pen_graphic = None
        self.tool = tool
        self.toolChanged.emit(tool)

    def track_locked(self, track_id: str) -> bool:
        t = self.project.track(track_id)
        return bool(t and t.locked)

    # ------------------------------------------------ media
    def canon(self, path: str) -> str:
        """The key the project already uses for this file (C:/a/b.mp4 and C:\\a\\b.mp4 are one file)."""
        if path in self.project.media:
            return path
        norm = os.path.normcase(os.path.normpath(path))
        for k in self.project.media:
            if os.path.normcase(os.path.normpath(k)) == norm:
                return k
        return path

    def ensure_media(self, path: str, info=None) -> MediaInfo | None:
        """The Project item of a file, probing it the first time. `info`: an ffprobe result (or the
        exception it raised) already fetched, e.g. by import_files in parallel."""
        path = self.canon(path)
        m = self.project.media.get(path)
        if m is not None:
            return m
        if not os.path.isfile(path):
            self.message.emit(f"File not found: {path}", 6000)
            return None
        self._removed.discard(path)
        if not fu.ffmpeg_ok():
            self.message.emit("FFmpeg is not installed – cannot read media files.", 6000)
            return None
        try:
            if isinstance(info, Exception):
                raise info
            m = info if info is not None else fu.probe(path)
        except Exception as ex:
            self.message.emit(f"Skipped {os.path.basename(path)}: {ex}", 6000)
            return None
        self.project.media[path] = m
        self.mediaAdded.emit(m)
        self.dirty = True
        return m

    # ------------------------------------------------ Project panel bins (nested: "Parent/Child" paths)
    def item_keys(self) -> list[str]:
        """Every Project item key: "seq:<id>", media path, "syn:<id>", "sub:<id>"."""
        pr = self.project
        return (["seq:" + m["id"] for m in pr.visible_seqs()] + list(pr.media) +
                ["syn:" + x["id"] for x in pr.synthetics] + ["sub:" + x["id"] for x in pr.subclips])

    def paste_items(self, folder):
        """Media copies are independent Project items sharing the original source range."""
        pr = self.project
        keys = [k for k in getattr(self, "project_clipboard", []) if self.item_bin(k) is not None]
        seqs = [k[4:] for k in keys if k.startswith("seq:")]
        copies = self.duplicate_sequences(seqs, commit=False) if seqs else []
        if len(copies) != len(seqs):
            return []
        result = []
        for key in keys:
            if key.startswith("seq:"):
                new = "seq:" + copies.pop(0)
            else:
                if key in pr.media:
                    m = pr.media[key]
                    item = dict(path=key, name=m.display, **{"in": 0., "out": m.duration or 5.},
                                scene=m.scene, shot=m.shot, description=m.description, log_note=m.log_note)
                else:
                    item = copy.deepcopy(pr.synthetic(key) if key.startswith("syn:") else pr.subclip(key))
                item["id"] = new_id()
                item["name"] += " Copy"
                synthetic = key.startswith("syn:")
                (pr.synthetics if synthetic else pr.subclips).append(item)
                new = ("syn:" if synthetic else "sub:") + item["id"]
            self._set_item_bin(new, folder)
            if key in pr.item_labels:
                pr.item_labels[new] = pr.item_labels[key]
            result.append(new)
        if result:
            self.commit(label="Paste Project Items")
            self.itemsChanged.emit()
            if seqs:
                self.sequencesChanged.emit()
        return result

    def item_bin(self, key: str) -> str | None:
        """The bin a Project item is in ("" = root; a bin that no longer exists counts as the root)."""
        pr = self.project
        if key.startswith("bin:"):
            return bin_parent(key[4:]) if key[4:] in pr.bins else None
        if key.startswith("seq:"):
            d = pr.seq_meta(key[4:])
        elif key.startswith("syn:"):
            d = pr.synthetic(key)
        elif key.startswith("sub:"):
            d = pr.subclip(key)
        else:
            m = pr.media.get(key)
            return None if m is None else (m.bin if m.bin in pr.bins else "")
        if d is None:
            return None
        b = d.get("bin", "")
        return b if b in pr.bins else ""

    def _set_item_bin(self, key: str, b: str) -> bool:
        pr = self.project
        if key.startswith("seq:"):
            d = pr.seq_meta(key[4:])
        elif key.startswith("syn:"):
            d = pr.synthetic(key)
        elif key.startswith("sub:"):
            d = pr.subclip(key)
        else:
            m = pr.media.get(key)
            if m is None or m.bin == b:
                return False
            m.bin = b
            return True
        if d is None or d.get("bin", "") == b:
            return False
        d["bin"] = b
        return True

    def bin_name_ok(self, parent: str, name: str, old: str | None = None) -> str:
        """"" when `name` can be a bin in `parent`, else why not."""
        name = name.strip()
        if not name:
            return "A bin needs a name."
        if BIN_SEP in name:
            return f'A bin name cannot contain "{BIN_SEP}".'
        p = bin_join(parent, name)
        if p != old and p in self.project.bins:
            return f'There is already a bin named "{name}" here.'
        return ""

    def new_bin(self, parent: str = "", name: str | None = None, commit: bool = True) -> str | None:
        """New Bin inside `parent` ("Bin 1", "Bin 2"… when no name); one undo step. Returns its path."""
        pr = self.project
        if parent and parent not in pr.bins:
            parent = ""
        if name is None:
            k = 1
            while bin_join(parent, f"Bin {k}") in pr.bins:
                k += 1
            name = f"Bin {k}"
        if self.bin_name_ok(parent, name):
            return None
        path = bin_join(parent, name.strip())
        pr.bins.append(path)
        if commit:
            self.commit()
            self.itemsChanged.emit()
        return path

    def _rebin(self, old: str, new: str):
        """Bin `old` (and its sub-bins) becomes `new`: the list, the items in them, Freeform places/groups."""
        pr = self.project

        def mv(b):
            return new + b[len(old):] if bin_within(b, old) and b else b
        pr.bins = [mv(b) for b in pr.bins]
        for query in pr.search_bins.values():
            query["scope"] = mv(query["scope"])
        self.binMoved.emit(old, new)
        for k in self.item_keys():
            raw = (pr.media[k].bin if k in pr.media else
                   ((pr.seq_meta(k[4:]) if k.startswith("seq:") else pr.synthetic(k) if k.startswith("syn:")
                     else pr.subclip(k)) or {}).get("bin", ""))
            if raw and bin_within(raw, old):
                self._set_item_bin(k, mv(raw))
        ff = pr.freeform
        for k in [k for k in ff if k.startswith("bin:") and bin_within(k[4:], old)]:
            ff["bin:" + mv(k[4:])] = ff.pop(k)
        for g in ff.get("__groups__", []):
            g["keys"] = ["bin:" + mv(k[4:]) if k.startswith("bin:") and bin_within(k[4:], old) else k
                         for k in g["keys"]]

    def rename_bin(self, path: str, name: str) -> str | None:
        """Rename a bin (its sub-bins and items follow); one undo step. Returns the new path, None when the
        name is empty, has a "/" or is taken next to it (the reason goes to the status bar)."""
        pr = self.project
        if path not in pr.bins:
            return None
        why = self.bin_name_ok(bin_parent(path), name, old=path)
        if why:
            self.message.emit(why, 4000)
            return None
        new = bin_join(bin_parent(path), name.strip())
        if new == path:
            return path
        self._rebin(path, new)
        self.commit()
        self.itemsChanged.emit()
        return new

    def move_to_bin(self, keys, bins, target: str) -> int:
        """Move Project items (keys) and bins (paths) into the bin `target` ("" = root): one undo step.
        A bin never goes into itself or a bin inside it, nor next to one with its name. Returns how many moved."""
        pr = self.project
        if target and target not in pr.bins:
            return 0
        n = 0
        skipped = []
        for b in sorted(set(bins), key=lambda x: x.count(BIN_SEP)):
            if b not in pr.bins or bin_parent(b) == target:
                continue
            if bin_within(target, b) and target:
                skipped.append(bin_leaf(b))
                continue
            new = bin_join(target, bin_leaf(b))
            if new in pr.bins:
                skipped.append(bin_leaf(b))
                continue
            self._rebin(b, new)
            n += 1
        for k in keys:
            if not k.startswith("bin:") and self._set_item_bin(k, target):
                n += 1
        if skipped:
            self.message.emit("Not moved (a bin cannot go into itself, or the name is taken there): " +
                              ", ".join(skipped[:5]), 5000)
        if n:
            self.commit()
            self.itemsChanged.emit()
        return n

    def bin_contents(self, bins) -> dict:
        """What clearing these bins touches: {"bins", "items"} (all depths)."""
        pr = self.project
        roots = [b for b in bins if b in pr.bins]
        sub = [b for b in pr.bins if any(bin_within(b, r) for r in roots)]
        items = [k for k in self.item_keys() if any(bin_within(self.item_bin(k) or "", r) and self.item_bin(k)
                                                  for r in roots)]
        return {"bins": sub, "items": items}

    def remove_bins(self, bins) -> dict:
        """Clear bins: sub-bins go too, so do the items in them that nothing uses (media, subclips, generated
        items). Sequences and media used in a sequence are kept and moved up to where the cleared bin was.
        Files on disk are never touched. One undo step. Returns {"bins", "removed", "kept"}."""
        pr = self.project
        roots = [b for b in bins if b in pr.bins]
        roots = [b for b in roots if not any(r != b and bin_within(b, r) for r in roots)]
        if not roots:
            return {"bins": 0, "removed": 0, "kept": []}
        info = self.bin_contents(roots)
        used = {c.get("path") for sid in pr.sequence_ids() for c in (pr.seq_data(sid) or {}).get("clips", [])}
        used |= {x["path"] for x in pr.subclips if not any(bin_within(x.get("bin", ""), r) and x.get("bin")
                                                           for r in roots)}
        kept, gone_media, removed = [], [], 0

        def home(k):
            b = self.item_bin(k) or ""
            r = next(r for r in roots if bin_within(b, r))
            return bin_parent(r)
        for k in info["items"]:
            if k.startswith("seq:") or (k.startswith("syn:") and pr.synthetic_clips(k[4:])) or \
                    (k in pr.media and k in used):
                self._set_item_bin(k, home(k))
                kept.append(k)
            elif k.startswith("sub:"):
                pr.subclips = [x for x in pr.subclips if "sub:" + x["id"] != k]
                removed += 1
            elif k.startswith("syn:"):
                pr.synthetics = [x for x in pr.synthetics if "syn:" + x["id"] != k]
                pr.freeform.pop(k, None)
                removed += 1
            elif k in pr.media:
                gone_media.append(k)
        gone = set(info["bins"])
        pr.bins = [b for b in pr.bins if b not in gone]
        for b in gone:
            pr.freeform.pop("bin:" + b, None)
        if gone_media:
            self.remove_media(gone_media)       # commits (one step with the rest)
            removed += len(gone_media)
        else:
            self.commit()
        self.itemsChanged.emit()
        return {"bins": len(gone), "removed": removed, "kept": kept}

    def import_files(self, paths, bin_name: str = "") -> int:
        paths = [p for p in paths if os.path.isfile(p) and media_kind_from_ext(p)]
        # ffprobe the new files several at a time (each is a process: threads just wait for it), then add
        # them in order; the Project panel rebuilds once at the end (batch), not once per file
        new = list(dict.fromkeys(c for c in (self.canon(p) for p in paths) if c not in self.project.media))
        infos: dict = {}
        if len(new) > 1 and fu.ffmpeg_ok():
            def probe(p):
                try:
                    return fu.probe(p)
                except Exception as ex:
                    return ex
            with ThreadPoolExecutor(max_workers=min(8, len(new))) as ex:
                infos = dict(zip(new, ex.map(probe, new)))
        n = 0
        with self.batch():
            for p in paths:
                fresh = self.canon(p) not in self.project.media
                m = self.ensure_media(p, infos.get(self.canon(p)))
                if m:
                    if bin_name and fresh and bin_name in self.project.bins:
                        m.bin = bin_name
                    n += 1
        if n:
            self.message.emit(f"Imported {n} file", 3000)
        return n

    # ------------------------------------------------ đặt clip lên timeline
    def _pick_track(self, kind: str, prefer: str | None, start: float, dur: float) -> Track:
        pr = self.project
        tr = pr.track(prefer) if prefer else None
        if tr is None or not tr.accepts(kind) or tr.locked:
            cands = [t for t in pr.tracks if t.accepts(kind) and not t.locked]
            if kind in ("video", "image", "color", "adjust", "bars", "leader"):
                cands = list(reversed(cands))   # V1 trước
            tr = next((t for t in cands if pr.is_free(t.id, start, dur)), cands[0] if cands else None)
        if tr is None:
            tk = "audio" if kind == "audio" else "video"
            tr = Track(tk, f"{tk[0].upper()}{len(pr.tracks_of(tk)) + 1}")
            if tk == "audio":
                pr.tracks.append(tr)
            else:
                idx = next((i for i, x in enumerate(pr.tracks) if x.kind == "video"), len(pr.tracks))
                pr.tracks.insert(idx, tr)
        return tr

    def _audio_partner_track(self, video_track: Track) -> Track:
        pr = self.project
        vids = list(reversed(pr.tracks_of("video")))
        auds = pr.tracks_of("audio")
        i = vids.index(video_track) if video_track in vids else 0
        while len(auds) <= i:
            t = Track("audio", f"A{len(auds) + 1}")
            pr.tracks.append(t)
            auds.append(t)
        return auds[i]

    def place_media(self, path: str, t: float, track_id: str | None = None, in_point: float = 0.0,
                    out_point: float | None = None, mode: str = "overwrite", video=True, audio=True,
                    vtrack: str | None = None, atrack: str | None = None) -> list[Clip]:
        """Đặt media lên timeline. mode: overwrite (ghi đè) | insert (chèn, đẩy các clip phía sau)."""
        if self.canon(path) in self.project.media and self.is_offline(self.canon(path)):
            self.message.emit(self.offline_text(self.canon(path)), 8000)     # Media Offline: not placed
            return []
        m = self.ensure_media(path)
        if m is None:
            return []
        path = m.path if m.path in self.project.media else self.canon(path)
        pr = self.project
        if m.kind == "image":
            dur = DEFAULT_STILL
        else:
            end = m.duration if out_point is None or out_point <= in_point else out_point
            dur = max(MIN_CLIP, end - in_point)
        t = max(0.0, t)
        made: list[Clip] = []
        want_v = m.kind in ("video", "image") and video
        want_a = m.has_audio and audio
        vt = at = None
        if want_v:
            vt = pr.track(vtrack) if vtrack else None
            if vt is None:
                vt = self._pick_track("image" if m.kind == "image" else "video", track_id, t, dur)
        if want_a and atrack and pr.track(atrack) is not None:
            at = pr.track(atrack)
        elif want_a:
            tr_pref = pr.track(track_id) if track_id else None
            if vt is not None:
                at = self._audio_partner_track(vt)
            elif tr_pref is not None and tr_pref.kind == "audio":
                at = tr_pref
            else:
                at = self._pick_track("audio", None, t, dur)
        # multi-track audio (e.g. camera mic + lavalier): one clip per stream on the tracks below
        ats = [at] if at is not None else []
        if at is not None and m.n_audio > 1:
            auds = pr.tracks_of("audio")
            i = auds.index(at)
            for k in range(1, m.n_audio):
                if i + k < len(auds):
                    ats.append(auds[i + k])
                else:
                    t2 = Track("audio", f"A{len(pr.tracks_of('audio')) + 1}")
                    pr.tracks.append(t2)
                    ats.append(t2)
        targets = [x for x in [vt] + ats if x is not None]
        if mode == "insert":
            self.ripple_insert_space(t, dur, [x.id for x in targets])
        else:
            for tr in targets:
                self.clear_range(tr.id, t, t + dur)
        link = new_id() if len(targets) > 1 else ""
        if vt:
            made.append(Clip("image" if m.kind == "image" else "video", vt.id, t, dur, path=path,
                             in_point=in_point if m.kind != "image" else 0.0, link_id=link))
        for k, a_tr in enumerate(ats):
            made.append(Clip("audio", a_tr.id, t, dur, path=path, in_point=in_point, link_id=link, stream=k))
        if link:
            from .avsync import mark
            mark(made)
        pr.clips += made
        return made

    # ------------------------------------------------ synthetic items (File > New: Color Matte…)
    def add_synthetic(self, item: dict) -> dict:
        self.project.synthetics.append(item)
        self.commit()
        self.itemsChanged.emit()
        self.message.emit(f"{item['name']} added to the Project panel — drag it into a sequence.", 5000)
        return item

    def update_synthetic(self, sid: str, name: str | None = None, color: str | None = None,
                         leader: dict | None = None, commit: bool = True) -> bool:
        """Edit a synthetic item; every clip made from it (in all sequences) follows, like Premiere's
        Color Matte: change its color once and every instance changes."""
        from . import synthetic as sy
        it = self.project.synthetic(sid)
        if it is None:
            return False
        old_name = it["name"]
        if name is not None and name.strip():
            it["name"] = name.strip()
        if color is not None and it["type"] == "color":
            it["color"] = color
        if leader is not None and it["type"] == "leader":
            it["leader"] = {**it.get("leader", {}), **leader}
        for c in self.project.synthetic_clips(sid):
            obj = c if isinstance(c, Clip) else None
            get = (lambda k, o=obj: getattr(o, k)) if obj else (lambda k, d=c: d.get(k))

            def put(k, v, o=obj, d=c):
                if o is not None:
                    setattr(o, k, v)
                else:
                    d[k] = v
            if get("label") in ("", old_name):
                put("label", it["name"])
            if get("kind") == "color" and "color" in it:
                put("fill", it["color"])
            if it["type"] == "leader":
                if get("kind") == "leader":
                    put("synth", {**it["leader"], "fps": it["fps"]})
                elif get("kind") == "audio":
                    put("path", sy.audio_path(it, always=True))
        if commit:
            self.audio_version += 1
            self.commit()
            self.itemsChanged.emit()
        return True

    def place_synthetic(self, sid: str, t: float, track_id: str | None = None, mode: str = "overwrite",
                        video: bool = True, audio: bool = True, duration: float | None = None) -> list[Clip]:
        """Put a synthetic item into the open sequence (with its tone / cue blips on an audio track)."""
        from . import synthetic as sy
        pr = self.project
        it = pr.synthetic(sid)
        if it is None:
            return []
        kind = sy.TYPES[it["type"]][1]
        dur = max(MIN_CLIP, duration or it["duration"])
        t = max(0.0, t)
        vt = self._pick_track(kind, track_id, t, dur) if video else None
        apath = sy.audio_path(it)
        at = None
        if apath and audio:
            tr_pref = pr.track(track_id) if track_id else None
            if vt is not None:
                at = self._audio_partner_track(vt)
            elif tr_pref is not None and tr_pref.kind == "audio":
                at = tr_pref
            else:
                at = self._pick_track("audio", None, t, dur)
        targets = [x for x in (vt, at) if x is not None]
        if not targets:
            return []
        if mode == "insert":
            self.ripple_insert_space(t, dur, [x.id for x in targets])
        else:
            for tr in targets:
                self.clear_range(tr.id, t, t + dur)
        link = new_id() if len(targets) > 1 else ""
        made = []
        if vt is not None:
            c = Clip(kind, vt.id, t, dur, label=it["name"], syn_ref=sid, link_id=link)
            if kind == "text":
                for field in sy.text_style(c):
                    if field in it.get("style", {}):
                        setattr(c, field, copy.deepcopy(it["style"][field]))
                c.label = ""
            if kind == "color":
                c.fill = it["color"]
            if kind == "leader":
                c.synth = {**it["leader"], "fps": it["fps"]}
            made.append(c)
        if at is not None:
            made.append(Clip("audio", at.id, t, dur, path=apath, label=it["name"], syn_ref=sid, link_id=link))
        pr.clips += made
        return made

    def clear_range(self, track_id: str, a: float, b: float, ignore=(), *, link_map=None, keep_edges=False):
        """Xóa nội dung trên một track trong khoảng [a, b) (dùng cho ghi đè); `ignore`: clip ids kept."""
        pr = self.project
        minimum = 0. if link_map is not None else MIN_CLIP
        # Moving the same edit can leave sub-microsecond rounding differences.
        tolerance = 1e-6 if keep_edges else 0.
        for c in list(pr.clips):
            if c.id in ignore or c.track_id != track_id or c.end <= a + 1e-6 or c.start >= b - 1e-6:
                continue
            if c.start >= a - 1e-6 and c.end <= b + 1e-6:
                pr.clips.remove(c)
            elif c.start < a - tolerance and c.end > b + tolerance:
                right = self._split_clip(c, b, link_map)
                if link_map is None:
                    right.link_id = ""
                self._trim_end(c, a, minimum)
            elif c.start < a - tolerance:
                self._trim_end(c, a, minimum)
                if not keep_edges:
                    c.trans_out = None
            else:
                self._trim_start(c, b, minimum)
                if not keep_edges:
                    c.trans_in = None

    def _trim_end(self, c: Clip, new_end: float, minimum=MIN_CLIP):
        new_dur = max(minimum, new_end - c.start)
        if c.kind in TIMED_KINDS and c.reverse:
            # backwards: the clip's tail shows the start of its source span
            if new_dur <= c.duration:
                cut = c.remap_offset(c.duration) - c.remap_offset(new_dur)
            else:
                cut = -(new_dur - c.duration) * max(0.0, c.remap)
            c.in_point = max(0.0, c.in_point + cut * c.speed)
        c.duration = new_dur

    def _trim_start(self, c: Clip, new_start: float, minimum=MIN_CLIP):
        d = new_start - c.start
        src = c.remap_offset(d)
        c.start = new_start
        c.duration = max(minimum, c.duration - d)
        if c.kind in TIMED_KINDS and not c.reverse:      # backwards: the head is the end of the span
            c.in_point += src * c.speed
        self._shift_keys(c, -d)

    @staticmethod
    def _shift_keys(c: Clip, dt: float):
        """Translate the original curve, including keys outside In/Out and their handles.
        Synthesizing edge keys changes Bezier tangents and makes extending the trim lossy.
        """
        if c.spatial:
            c.move_spatial([(t, t + dt) for t in c.pos_times()])
        for attr, keys in c.keyframes.items():
            c.keyframes[attr] = [[k[0] + dt, *k[1:]] for k in keys]

    def ripple_tracks(self, edited=None) -> set[str]:
        """Tracks that move in a ripple edit: the edited ones plus every sync-locked track (never locked ones)."""
        pr = self.project
        if edited is None:
            return {t.id for t in pr.tracks if not t.locked}
        edited = set(edited)
        return {t.id for t in pr.tracks if not t.locked and (t.id in edited or t.sync_lock)}

    def ripple_insert_space(self, t: float, dur: float, track_ids=None, *, ignore=()):
        """Đẩy clip từ thời điểm t về sau một khoảng dur (chèn) trên track được sửa và track bật sync lock."""
        moving = self.ripple_tracks(track_ids)
        links = {}
        for c in list(self.project.clips):
            if c.id in ignore or c.track_id not in moving:
                continue
            if c.start >= t - 1e-6:
                c.start += dur
            elif c.end > t + 1e-6:
                right = self._split_clip(c, t, links)
                right.start += dur

    # ------------------------------------------------ cắt / xóa
    def _split_clip(self, c: Clip, t: float, link_map: dict | None = None) -> Clip:
        right = copy.deepcopy(c)
        right.id = new_id()
        if c.sync_pair_id:
            right.sync_pair_id = (link_map.setdefault(c.sync_pair_id, new_id())
                                  if link_map is not None else new_id())
        if c.link_id:
            if link_map is not None:
                right.link_id = link_map.setdefault(c.link_id, new_id())
            else:
                right.link_id = new_id()
        left_dur = t - c.start
        right.start = t
        right.duration = c.end - t
        if c.kind in TIMED_KINDS and c.reverse:     # backwards: the left part shows the end of the span
            cut = c.remap_offset(left_dur) * c.speed
            right.in_point = c.in_point
            c.in_point = c.in_point + max(0.0, c.source_duration - cut)
        elif c.kind in TIMED_KINDS:
            right.in_point = c.in_point + c.remap_offset(left_dur) * c.speed
        c.duration = left_dur
        self._shift_keys(right, -left_dur)
        c.trans_out = None
        c.audio_fade_out = 0.0
        right.trans_in = None
        right.audio_fade_in = 0.0
        self.project.clips.append(right)
        return right

    def razor(self, t: float, clips: list[Clip] | None = None, all_tracks=False, *, commit=True) -> int:
        pr = self.project
        if clips is None:
            if all_tracks:
                clips = [c for c in pr.clips if not self.track_locked(c.track_id)]
            else:
                sel = [c for c in self.selected_clips() if c.start < t < c.end]
                tgt = pr.targeted_ids()
                clips = sel if sel else [c for c in pr.clips
                                         if c.track_id in tgt and not self.track_locked(c.track_id)]
        link_map: dict = {}
        n = 0
        for c in list(clips):
            # Check after selection/linked expansion so a locked selection never falls back to targets.
            if self.track_locked(c.track_id):
                continue
            if c.start + MIN_CLIP <= t <= c.end - MIN_CLIP:
                self._split_clip(c, t, link_map)
                n += 1
        if n and commit:
            self.structure()
        return n

    def delete(self, ids=None, ripple=False):
        pr = self.project
        ids = list(ids if ids is not None else self.selected)
        victims = [c for c in pr.clips if c.id in ids and not self.track_locked(c.track_id)]
        if not victims:
            return
        for c in victims:
            pr.clips.remove(c)
        if ripple:
            a = min(c.start for c in victims)
            b = max(c.end for c in victims)
            tracks = {c.track_id for c in victims}
            gap = b - a
            # chỉ dồn khi khoảng trống không còn clip nào trên các track liên quan
            moving = self.ripple_tracks(tracks)
            if all(pr.is_free(tid, a, gap) for tid in moving):
                for c in pr.clips:
                    if c.start >= b - 1e-6 and c.track_id in moving:
                        c.start -= gap
        self.selected = [s for s in self.selected if pr.clip(s)]
        self.selectionChanged.emit()
        self.structure()

    def ripple_trim(self, which: str, ripple: bool = True):
        """Q / W: remove the part of the clips under the playhead before / after it and close the gap.
        ripple=False (Ctrl+Alt+Q / W): remove it and leave the gap."""
        t = self.playhead
        pr = self.project
        under = [c for c in pr.clips if c.start < t < c.end and not self.track_locked(c.track_id)]
        if not under:
            return
        if not ripple:
            for c in under:
                (self._trim_start if which == "prev" else self._trim_end)(c, t)
            self.structure()
            return
        # Use the nearest edit, not the far end of a music bed. Remove
        # exactly the same interval on every moving lane, keeping both
        # sides of clips that straddle it and the links of split A/V pairs.
        moving = self.ripple_tracks({c.track_id for c in under})
        # An edit on a moving lane still counts if the playhead is
        # in its gap. At a cut there is no interval to remove.
        edges = [x for c in pr.clips if c.track_id in moving for x in (c.start, c.end)]
        if any(abs(x - t) <= 1e-6 for x in edges):
            return
        if which == "prev":
            a, b = max(x for x in edges if x < t), t
        else:
            a, b = t, min(x for x in edges if x > t)
        links = {}
        for tid in moving:
            self.clear_range(tid, a, b, link_map=links, keep_edges=True)
        for c in pr.clips:
            if c.track_id in moving and c.start >= b - 1e-6:
                c.start -= b - a
        # Ripple trims move an edit, whereas overwrite removes an edge.
        # Only shorten transitions when the remaining material cannot fit.
        from .transitions import bounded_duration
        fps = pr.fps
        for clip in pr.clips:
            if clip.track_id not in moving or clip.kind == "audio":
                continue
            if abs(clip.end - a) < 1e-6 and clip.trans_out:
                data = clip.trans_out
                if data["dur"] > clip.duration + 1e-6:
                    clip.trans_out = dict(data, dur=max(1, int(clip.duration*fps+1e-6))/fps)
            if abs(clip.start - a) < 1e-6 and clip.trans_in:
                data = clip.trans_in
                prev, _ = pr.neighbors(clip)
                ratio = max(0., min(1., data.get("before", .5)))
                limit = bounded_duration(clip, prev, math.ceil(data["dur"]*fps), fps, ratio)
                if limit < data["dur"] - 1e-6:
                    clip.trans_in = dict(data, dur=limit)
        self.set_playhead(a)
        self._after_range_edit()

    def close_gap_at(self, track_id: str, t: float):
        pr = self.project
        clips = pr.clips_on(track_id)
        prev_end = max((c.end for c in clips if c.end <= t + 1e-6), default=0.0)
        nxt = min((c.start for c in clips if c.start >= t - 1e-6), default=None)
        if nxt is None or nxt - prev_end < 1e-4:
            return
        gap = nxt - prev_end
        moving = self.ripple_tracks({track_id})
        if not all(pr.is_free(tid, prev_end, gap) for tid in moving):
            self.message.emit("Can't close the gap: a sync-locked track has clips in that range.", 4000)
            return
        for c in pr.clips:
            if c.start >= nxt - 1e-6 and c.track_id in moving:
                c.start -= gap
        self.structure()

    # ------------------------------------------------ lift / extract (Program monitor)
    def _io_range(self):
        pr = self.project
        a, b = pr.in_point, pr.out_point
        if a < 0 and b < 0:
            return None
        a = max(0.0, a)
        b = b if b >= 0 else pr.duration()
        return (a, b) if b - a > 1e-4 else None

    def lift(self) -> bool:
        """Remove the In–Out range from targeted tracks, leaving a gap."""
        rng = self._io_range()
        if rng is None:
            self.message.emit("Mark In and Out first (I / O) to lift a range.", 4000)
            return False
        a, b = rng
        tracks = [t for t in self.project.tracks if t.targeted and not t.locked]
        for tr in tracks:
            self.clear_range(tr.id, a, b)
        self._after_range_edit()
        return True

    def extract(self, *, transcript_updated=False) -> bool:
        """Remove the In–Out range from targeted tracks and close the gap (sync-locked tracks follow)."""
        rng = self._io_range()
        if rng is None:
            self.message.emit("Mark In and Out first (I / O) to extract a range.", 4000)
            return False
        a, b = rng
        pr = self.project
        edited = [t.id for t in pr.tracks if t.targeted and not t.locked]
        moving = self.ripple_tracks(edited)
        for tid in moving:            # sync-locked tracks lose the range too, or they'd drift out of sync
            self.clear_range(tid, a, b)
        gap = b - a
        for c in pr.clips:
            if c.track_id in moving and c.start >= b - 1e-6:
                c.start -= gap
        pr.in_point = pr.out_point = -1.0
        self.set_playhead(a)
        if transcript_updated:
            pr.mark_transcribed(pr.transcript_source.get("captions", False))
        self._after_range_edit()
        return True

    def text_cut(self, a: float, b: float, ripple: bool = True) -> bool:
        """Text-Based Editing: remove [a, b] from the sequence (Extract when ripple, else Lift) and from the
        transcript, as one undo step."""
        from . import transcript as tx
        pr = self.project
        if b - a <= 1e-4:
            return False
        synced = bool(pr.transcript) and not pr.transcript_stale()
        old = (pr.transcript, pr.in_point, pr.out_point)
        pr.in_point, pr.out_point = a, b
        pr.transcript = tx.cut(pr.transcript, a, b, ripple)
        if ripple:
            if not self.extract(transcript_updated=synced):
                pr.transcript, pr.in_point, pr.out_point = old
                return False
            return True
        for tr in [t for t in pr.tracks if t.targeted and not t.locked]:      # Lift, one undo step
            self.clear_range(tr.id, a, b)
        pr.in_point = pr.out_point = -1.0
        if synced:
            pr.mark_transcribed(pr.transcript_source.get("captions", False))
        self._after_range_edit()
        return True

    def _after_range_edit(self):
        self.selected = [s for s in self.selected if self.project.clip(s)]
        self.selectionChanged.emit()
        self.structure()

    # ------------------------------------------------ sao chép
    def transfer_plan(self, clips, grabbed, dest, track):
        """Map actual source tracks by kind and lane, never by ID across sequences."""
        pr = self.project
        if not clips or not track or track.locked or grabbed not in clips:
            return None
        anchor = pr.track(grabbed.track_id)
        if not anchor or track.kind != anchor.kind:
            return None

        def lanes(project, kind):
            order = project.tracks_of(kind)
            return order[::-1] if kind == "video" else order

        if self.linked_selection and any(
                self.track_locked(x.track_id) for clip in clips for x in pr.linked(clip)):
            return None
        shift = lanes(dest, track.kind).index(track) - lanes(pr, anchor.kind).index(anchor)
        plan = []
        begin = min(c.start for c in clips)
        for c in clips:
            source = pr.track(c.track_id)
            if not source or source.locked or c.track_matte:
                return None
            if c.seq_ref and pr.reaches(c.seq_ref, dest.seq_id):
                return None
            targets = lanes(dest, source.kind)
            idx = lanes(pr, source.kind).index(source) + (shift if source.kind == anchor.kind else 0)
            if not 0 <= idx < len(targets) or targets[idx].locked:
                return None
            plan.append(dict(asdict(c), start=c.start-begin, track_id=targets[idx].id))
        return plan

    def transfer_clips(self, sid, plan, time, insert=False):
        """Activate only after validation. Keep the source and clipboard intact."""
        dest = self.project.packed.get(sid)
        if not dest or not plan:
            return
        unlocked = {t["id"] for t in dest["tracks"] if not t.get("locked")}
        if any(d["track_id"] not in unlocked for d in plan):
            return
        if self.switch_sequence(sid):
            items = [(d, self.project.track(d["track_id"])) for d in plan]
            self._paste_items(items, time, insert, 0)

    def copy_selection(self):
        from dataclasses import asdict
        clips = self.selected_clips()
        if not clips:
            return
        t0 = min(c.start for c in clips)
        self.clipboard = [dict(asdict(c), start=c.start - t0) for c in clips]
        self.message.emit(f"Copied {len(clips)} clip", 2000)

    def _paste_dest(self, kinds) -> dict:
        """Source track id -> destination track for a paste (Premiere 2021, before 22.5): per kind the
        lowest copied track lands on the lowest targeted unlocked track, the others keep their spacing;
        with nothing targeted the clip goes back to its own track. Locked or missing tracks get None."""
        pr = self.project
        out = {}
        for kind in kinds:
            # bottom-up: V1 first (video is stored top-first), A1 first
            order = list(reversed(pr.tracks_of(kind))) if kind == "video" else pr.tracks_of(kind)
            index = {t.id: i for i, t in enumerate(order)}
            used = sorted(index[tid] for tid in {d["track_id"] for d in self.clipboard} if tid in index)
            targets = [i for i, t in enumerate(order) if t.targeted and not t.locked]
            offset = (targets[0] - used[0]) if targets and used and kind != "caption" else 0
            for tid, i in index.items():
                j = i + offset
                dest = order[j] if 0 <= j < len(order) else None
                out[tid] = None if dest is None or dest.locked else dest
        return out

    def paste(self, insert: bool = False):
        """Paste (overwrite) or Paste Insert at the playhead onto the targeted tracks; never onto locked ones."""
        if not self.clipboard:
            return
        pr = self.project
        dest = self._paste_dest({d["kind"] if d["kind"] in ("audio", "caption") else "video"
                                 for d in self.clipboard} | {"video", "audio", "caption"})
        items, skipped = [], 0
        for d in self.clipboard:
            tr = dest.get(d["track_id"], "missing")
            if tr is None:
                skipped += 1
                continue
            items.append((d, tr))
        if not items:
            self.message.emit("Paste: the destination tracks are locked", 3000)
            return
        for d, tr in items:
            matte = d.get("track_matte") or {}
            if matte and (tr == "missing" or tr.id != d["track_id"] or
                          not pr.track(matte.get("track")) or
                          any(x["track_id"] == matte["track"] and dest.get(x["track_id"]) != pr.track(matte["track"])
                              for x in self.clipboard)):
                self.message.emit("Paste on the original tracks or remove Track Matte Key first.", 5000)
                return
        self._paste_items(items, self.playhead, insert, skipped)

    def _paste_items(self, items, t, insert, skipped):
        pr = self.project
        link_map: dict = {}
        new_ids = []
        dur = max(d["start"] + d["duration"] for d, _ in items)
        if insert:
            self.ripple_insert_space(t, dur, {tr.id for _, tr in items if tr != "missing"})
        else:
            for d, tr in items:
                if tr != "missing":
                    self.clear_range(tr.id, t + d["start"], t + d["start"] + d["duration"])
        for d, tr in items:
            c = Clip(**{k: copy.deepcopy(v) for k, v in d.items()})
            c.id = new_id()
            c.start = t + d["start"]
            if c.link_id:
                c.link_id = link_map.setdefault(c.link_id, new_id())
            if c.sync_pair_id:
                c.sync_pair_id = link_map.setdefault(c.sync_pair_id, new_id())
            if c.group_id:
                c.group_id = link_map.setdefault("g" + c.group_id, new_id())
            if tr == "missing":
                c.track_id = self._pick_track(c.kind, None, c.start, c.duration).id
            else:
                c.track_id = tr.id
            pr.clips.append(c)
            new_ids.append(c.id)
        if skipped:
            self.message.emit(f"Paste: {skipped} clip(s) skipped on locked tracks", 3000)
        self.select(new_ids, linked=False)
        self.set_playhead(t + dur)
        self.structure()

    # ------------------------------------------------ graphics layers (Essential Graphics > Layers)
    GRAPHIC_KINDS = ("text", "shape")

    def graphic_layers(self, t: float | None = None) -> list:
        """Text / shape clips under time t, top of the stack first (video tracks are stored top-first)."""
        t = self.playhead if t is None else t
        pr = self.project
        order = {tr.id: i for i, tr in enumerate(pr.tracks) if tr.kind == "video"}
        out = [c for c in pr.clips if c.kind in self.GRAPHIC_KINDS and c.track_id in order
               and c.start <= t + 1e-6 and t < c.end - 1e-6]
        return sorted(out, key=lambda c: order[c.track_id])

    def add_track(self, kind: str) -> Track:
        """A new empty track (no commit): video goes on top of the video tracks, audio under the audio ones."""
        pr = self.project
        n = len(pr.tracks_of(kind)) + 1
        tr = Track(kind, {"video": f"V{n}", "audio": f"A{n}"}.get(kind, f"Captions {n}"))
        if kind == "audio":
            pr.tracks.append(tr)
        elif kind == "caption":
            pr.tracks.insert(0, tr)
        else:
            idx = next((i for i, x in enumerate(pr.tracks) if x.kind == "video"), 0)
            pr.tracks.insert(idx, tr)
            self._renumber_video_tracks()
        return tr

    def remove_empty_track(self, track_id: str) -> bool:
        """Drop a track again if nothing is on it (the temporary track shown while dragging past the last one)."""
        pr = self.project
        tr = pr.track(track_id)
        if tr is None or any(c.track_id == track_id or c.track_matte.get("track")==track_id for c in pr.clips):
            return False
        pr.tracks.remove(tr)
        if tr.kind == "video":
            self._renumber_video_tracks()
        return True

    def _renumber_video_tracks(self):
        vids = self.project.tracks_of("video")
        for i, tr in enumerate(vids):
            if re.fullmatch(r"V\d+", tr.name or ""):
                tr.name = f"V{len(vids) - i}"

    def move_layer(self, cid: str, up: bool, t: float | None = None) -> bool:
        """Move a graphic one step up / down the layer stack at time t (no commit).
        Swaps tracks with the neighbouring layer when both fit; otherwise moves the clip to the first free
        video track past that layer, adding a track there if needed."""
        pr = self.project
        c = pr.clip(cid)
        layers = self.graphic_layers(t)
        if c is None or c not in layers:
            return False
        i = layers.index(c)
        j = i - 1 if up else i + 1
        if not 0 <= j < len(layers):
            return False
        o = layers[j]
        ct, ot = pr.track(c.track_id), pr.track(o.track_id)
        if ct.locked:
            self.message.emit("That layer's track is locked.", 3000)
            return False
        both = (c.id, o.id)
        if not ot.locked and pr.is_free(ot.id, c.start, c.duration, both) and pr.is_free(ct.id, o.start, o.duration, both):
            c.track_id, o.track_id = ot.id, ct.id
            return True
        vids = pr.tracks_of("video")
        k = vids.index(ot)
        beyond = list(reversed(vids[:k])) if up else vids[k + 1:]     # nearest first
        for tr in beyond:
            if not tr.locked and pr.is_free(tr.id, c.start, c.duration, (c.id,)):
                c.track_id = tr.id
                return True
        tr = Track("video", "V0")
        at = pr.tracks.index(ot) + (0 if up else 1)
        pr.tracks.insert(at, tr)
        self._renumber_video_tracks()
        c.track_id = tr.id
        return True

    def toggle_enabled(self, clips=None):
        clips = self.selected_clips() if clips is None else clips
        if not clips:
            return
        on = not all(c.enabled for c in clips)
        for c in clips:
            c.enabled = on
        self.commit()

    def set_take(self, clip_id: str, i: int) -> bool:
        """Voice-over takes: play take ``i`` of the clip (from its start, as long as that take, but not
        over the next clip on the track). One undo step "Take"."""
        c = self.project.clip(clip_id)
        if c is None or not (0 <= i < len(c.takes)) or c.takes[i] == c.path:
            return False
        path = c.takes[i]
        m = self.project.media.get(path)
        if m is None:
            from .ffmpeg_utils import probe
            try:
                m = probe(path)
            except Exception:
                return False
            self.project.media[path] = m
        nxt = min((x.start for x in self.project.clips if x.track_id == c.track_id and x.id != c.id
                   and x.start >= c.start + 1e-6), default=None)
        dur = max(0.05, m.duration)
        if nxt is not None:
            dur = min(dur, nxt - c.start)
        c.path, c.in_point, c.duration, c.stream = path, 0.0, dur, 0
        c.keyframes = {}
        self.structure()
        return True

    # ------------------------------------------------ clip menu (Premiere's): attributes, label, frame hold…
    REMOVABLE = {"motion": ("pos_x", "pos_y", "scale", "rotation", "anchor_x", "anchor_y"),
                 "opacity": ("opacity", "blend", "mask"), "remap": ("remap",), "volume": ("volume",),
                 "pan": ("pan",), "gain": ("gain",), "lumetri": ("lumetri",), "effects": ("effects",)}

    def speed_duration(self, ids, speed: float, duration: float, ripple: bool = True, reverse: bool = False,
                       keep_pitch: bool = True, interp: str = "sampling") -> int:
        """Clip Speed / Duration (one undo step). Timed clips (video / audio / nest) keep their source span:
        duration = span / speed; others take the duration. Ripple Edit moves the clips after them on their
        track; without it a longer clip stops at the next one."""
        pr = self.project
        cs = self._clips_of(ids)
        sel = {c.id for c in cs}
        for c in cs:
            old_end = c.end
            if c.kind in TIMED_KINDS:
                span = c.source_duration
                c.speed = max(0.01, float(speed))
                c.duration = max(MIN_CLIP, span / c.speed)
                c.reverse, c.keep_pitch = bool(reverse), bool(keep_pitch)
                if c.kind == "video":
                    c.interp = interp
            else:
                c.duration = max(MIN_CLIP, float(duration))
            delta = c.end - old_end
            if ripple and abs(delta) > 1e-6:
                for x in pr.clips:
                    if x.id not in sel and x.track_id == c.track_id and x.start >= old_end - 1e-4:
                        x.start += delta
            else:
                nxt = min((x.start for x in pr.clips_on(c.track_id) if x.id != c.id and x.start >= old_end - 1e-4),
                          default=None)
                if nxt is not None and c.end > nxt:
                    c.duration = nxt - c.start
        if cs:
            self.audio_version += 1
            self.structure()
        return len(cs)

    def cut_selection(self):
        """Edit > Cut (Ctrl+X): copy the selected clips, then clear them."""
        if self.selected_clips():
            self.copy_selection()
            self.delete()

    def remove_attributes(self, what, ids=None) -> int:
        """Remove Attributes: back to defaults (with their keyframes) for the groups in `what`
        (REMOVABLE keys). Returns the number of clips changed."""
        defaults = Clip("video", "", 0.0, 1.0)
        n = 0
        for c in self._clips_of(ids):
            before = asdict(c)
            for g in what:
                for attr in self.REMOVABLE.get(g, ()):
                    setattr(c, attr, copy.deepcopy(getattr(defaults, attr)))
                    c.keyframes.pop(attr, None)
            n += asdict(c) != before
        if n:
            self.structure()
        return n

    def _clips_of(self, ids=None) -> list[Clip]:
        pr = self.project
        ids = list(ids) if ids is not None else list(self.selected)
        return [c for c in pr.clips if c.id in ids and not self.track_locked(c.track_id)]

    def set_label(self, name: str, ids=None) -> int:
        cs = self._clips_of(ids)
        for c in cs:
            c.color_label = name
        if cs:
            self.commit()
        return len(cs)

    def set_clip_flag(self, attr: str, value, ids=None, kinds=("video",)) -> int:
        """Time Interpolation (interp), Scale to Frame Size (fit)… on the selected clips (one undo step)."""
        cs = [c for c in self._clips_of(ids) if c.kind in kinds]
        for c in cs:
            setattr(c, attr, value)
        if cs:
            self.structure()
        return len(cs)

    def set_to_frame_size(self, ids=None) -> int:
        """Set to Frame Size: Scale to Frame Size off, Scale set so the picture fits the frame."""
        pr = self.project
        cs = [c for c in self._clips_of(ids) if c.kind in ("video", "image") and pr.media.get(c.path)]
        for c in cs:
            m = pr.media[c.path]
            c.fit = False
            c.keyframes.pop("scale", None)
            c.scale = round(min(pr.width / max(1, m.width), pr.height / max(1, m.height)), 4)
        if cs:
            self.structure()
        return len(cs)

    def frame_hold(self, c: Clip, at: float | None) -> bool:
        """Frame Hold Options: the clip shows source time `at` all along (None = play normally)."""
        if c.kind != "video":
            return False
        c.hold = -1.0 if at is None else max(0.0, float(at))
        self.structure()
        return True

    def add_frame_hold(self, t: float | None = None, ids=None) -> list[Clip]:
        """Add Frame Hold: the selected video clips are cut at the playhead; from there on they hold that
        frame (to their end)."""
        t = self.playhead if t is None else t
        made = []
        for c in [c for c in self._clips_of(ids) if c.kind == "video" and c.start <= t < c.end]:
            src = c.src_time(t)
            part = c if t - c.start < MIN_CLIP else self._split_clip(c, t, {})
            part.hold = src
            made.append(part)
        if made:
            self.structure()
        return made

    def insert_frame_hold(self, t: float | None = None, dur: float = 2.0, ids=None) -> list[Clip]:
        """Insert Frame Hold Segment: the selected video clips are cut at the playhead and a `dur` long hold of
        that frame is put in between; everything after moves later (ripple, sync-locked tracks too)."""
        t = self.playhead if t is None else t
        pr = self.project
        cs = [c for c in self._clips_of(ids) if c.kind == "video" and c.start + MIN_CLIP <= t < c.end - MIN_CLIP]
        if not cs:
            return []
        holds = [(c, c.src_time(t)) for c in cs]
        self.ripple_insert_space(t, dur, list({c.track_id for c in cs}))
        made = []
        for c, src in holds:
            h = copy.deepcopy(c)
            h.id, h.link_id, h.group_id, h.sync_pair_id = new_id(), "", "", ""
            h.start, h.duration, h.hold, h.keyframes = t, dur, src, {}
            h.trans_in = h.trans_out = None
            pr.clips.append(h)
            made.append(h)
        self.structure()
        return made

    def audio_gain(self, mode: str, db: float, ids=None, peaks: dict | None = None) -> int:
        """Audio Gain: mode "set" (gain = db), "adjust" (gain += db), "max_peak" (the loudest selected clip's
        peak goes to db, all clips get the same change), "all_peaks" (each clip's peak goes to db).
        peaks: clip id -> peak dBFS at gain 0 (measured with ffmpeg_utils.peak_db when missing)."""
        cs = [c for c in self._clips_of(ids) if c.kind in ("audio", "video")]
        if not cs:
            return 0
        if mode in ("max_peak", "all_peaks"):
            peaks = dict(peaks or {})
            for c in cs:
                if c.id not in peaks:
                    peaks[c.id] = fu.peak_db(c.path, c.in_point, c.source_duration, c.stream)
            known = {k: v for k, v in peaks.items() if v is not None}
            if not known:
                self.message.emit("Could not measure the audio peak.", 4000)
                return 0
            top = max(known[c.id] for c in cs if c.id in known)
        for c in cs:
            if mode == "set":
                g = db
            elif mode == "adjust":
                g = c.gain + db
            elif mode == "max_peak":
                g = db - top
            else:
                p = peaks.get(c.id)
                if p is None:
                    continue
                g = db - p
            c.gain = round(max(-96.0, min(96.0, g)), 2)
        self.audio_version += 1
        self.structure()
        return len(cs)

    def scene_edit_detection(self, ids=None, cuts: bool = True, markers: bool = False,
                             threshold: float = 0.3) -> int:
        """Scene Edit Detection: find the picture changes in the selected video clips and add an edit
        (and / or a source marker) at each. Returns how many were found."""
        pr = self.project
        found = []
        for c in [c for c in self._clips_of(ids) if c.kind == "video" and c.hold < 0 and not c.reverse
                  and not c.keyframes.get("remap")]:
            for s in fu.scene_cuts(c.path, c.in_point, c.source_duration, threshold):
                t = c.start + (s - c.in_point) / max(1e-6, c.speed * max(1e-6, c.remap))
                if c.start + MIN_CLIP < t < c.end - MIN_CLIP:
                    found.append((c, round(t, 4), s))
        return self.apply_scenes(found,cuts,markers)

    def apply_scenes(self, found, cuts, markers, subclips=False):
        pr = self.project
        if subclips and found:
            name = "Scenes"
            i = 1
            while name in pr.bins:
                i += 1
                name = f"Scenes {i}"
            folder = self.new_bin(name=name,commit=False)
            for cid in dict.fromkeys(c.id for c,_,_ in found):
                c = pr.clip(cid)
                points = [c.in_point] + sorted(x for clip,_,x in found if clip.id==cid) + [c.in_point+c.source_duration]
                for a,b in zip(points,points[1:]):
                    item = self.make_subclip(c.path,a,b,commit=False)
                    if item:
                        item["bin"]=folder
        for c, t, source in sorted(found, key=lambda x: -x[1]):
            if cuts:
                cur = next((x for x in pr.clips if x.track_id == c.track_id and x.start < t < x.end), None)
                if cur is not None:
                    self.razor(t, [cur] + [x for x in pr.clips if cur.link_id and x.link_id == cur.link_id
                                           and x.id != cur.id], commit=False)
            if markers and c.path in pr.media:
                points = pr.media[c.path].markers
                if not any(abs(m["t"] - source) < 1e-3 for m in points):
                    points.append(dict(t=source, name="Scene", color="#5ec75e", dur=0., comment=""))
                    points.sort(key=lambda m: m["t"])
        if found:
            self.structure()
        return len(found)

    def make_subsequence(self, name: str = "") -> str | None:
        """Make Subsequence: a new sequence holding copies of the selected clips (the timeline is unchanged)."""
        pr = self.project
        clips = self.selected_clips()
        if not clips:
            return None
        t0 = min(c.start for c in clips)
        used = {c.track_id for c in clips}
        inner = []
        for c in clips:
            d = asdict(c)
            d["start"] = round(c.start - t0, 6)
            d["group_id"] = ""
            inner.append(d)
        name = name.strip() or self._unique_seq_name(f"{pr.seq_name} Sub")
        sid = pr.add_sequence(name, {"width": pr.width, "height": pr.height, "fps": pr.fps,
                                     "tracks": [asdict(t) for t in pr.tracks if t.id in used], "clips": inner,
                                     "settings": dict(pr.settings)})
        self.commit()
        self.sequencesChanged.emit()
        return sid

    def paste_attributes(self):
        if not self.clipboard:
            return
        # A linked selection carries both a picture and its sound.
        # Every Clip has default fields of both kinds, so using just
        # the clicked clip would silently reset the other component.
        sources = {item["kind"] == "audio": item for item in self.clipboard}
        vis = ("scale", "rotation", "opacity", "pos_x", "pos_y", "anchor_x", "anchor_y", "blend", "mask", "lumetri",
               "effects", "keyframes")
        aud = ("volume", "pan", "role", "denoise", "enhance", "duck", "duck_amount", "dehum", "deess", "reverb",
               "rumble", "dereverb", "dyn_gate", "dyn_comp", "dyn_limit",
               "reverb_type", "eq")
        from .stabilize import check_pasted_motion, source_range
        analyze = False
        for c in self.selected_clips():
            src = sources.get(c.kind == "audio")
            if not src or self.track_locked(c.track_id):
                continue
            for k in (aud if c.kind == "audio" else vis):
                if k in src:
                    setattr(c, k, copy.deepcopy(src[k]))
            if c.kind == "audio":
                for k in ("volume", "pan"):
                    if k in src["keyframes"]:
                        c.keyframes[k] = copy.deepcopy(src["keyframes"][k])
                    else:
                        c.keyframes.pop(k, None)
            elif "effects" in src:
                for effect in c.effects:
                    analyze |= check_pasted_motion(effect, source_range(src), c)
        self.commit()
        if analyze:
            self.message.emit("Warp Stabilizer: click Analyze for the new source range.", 5000)

    # ------------------------------------------------ liên kết
    def link_selected(self):
        clips = self.selected_clips()
        if len(clips) < 2:
            return
        lid = new_id()
        for c in clips:
            c.link_id = lid
            c.sync_pair_id = ""
        from .avsync import mark
        mark(clips)
        self.commit()

    def unlink_selected(self):
        for c in self.selected_clips():
            if c.link_id:
                c.sync_pair_id = c.link_id
            c.link_id = ""
            c.sync_origin = None
        self.commit()

    # ------------------------------------------------ group / subclip / nest (Clip menu)
    def group_selected(self) -> bool:
        clips = self.selected_clips()
        if len(clips) < 2:
            self.message.emit("Select two or more clips to group.", 3000)
            return False
        gid = new_id()
        for c in clips:
            c.group_id = gid
        self.commit()
        return True

    def ungroup_selected(self) -> bool:
        clips = [c for c in self.selected_clips() if c.group_id]
        if not clips:
            return False
        gids = {c.group_id for c in clips}
        for c in self.project.clips:
            if c.group_id in gids:
                c.group_id = ""
        self.commit()
        return True

    def make_subclip(self, path: str, a: float, b: float, name: str = "", *, commit=True) -> dict | None:
        """Save a range of a media file as its own Project item."""
        m = self.project.media.get(path)
        if m is None or m.kind == "image" or b - a < MIN_CLIP:
            return None
        base = os.path.splitext(m.name)[0]
        n = sum(1 for x in self.project.subclips if x["path"] == path) + 1
        sc = {"id": new_id(), "name": name.strip() or f"{base}.Subclip {n:03d}", "path": path,
              "in": round(max(0.0, a), 4), "out": round(min(m.duration, b), 4), "bin": m.bin}
        self.project.subclips.append(sc)
        if commit:
            self.commit()
        return sc

    def _free_track(self, kind: str, start: float, dur: float, prefer: str | None = None) -> Track:
        """A track for `kind` with room at [start, start + dur): `prefer` if free, else any, else a new one."""
        pr = self.project
        tr = pr.track(prefer) if prefer else None
        if tr is not None and tr.accepts(kind) and not tr.locked and pr.is_free(tr.id, start, dur):
            return tr
        tk = "audio" if kind == "audio" else ("caption" if tr is not None and tr.kind == "caption" else "video")
        cands = [t for t in pr.tracks if t.kind == tk and not t.locked]
        if tk == "video":
            cands.reverse()                 # V1 first
        for t in cands:
            if pr.is_free(t.id, start, dur):
                return t
        t = Track(tk, f"{tk[0].upper()}{len(pr.tracks_of(tk)) + 1}" if tk != "caption" else "Captions")
        if tk == "audio":
            pr.tracks.append(t)
        else:
            idx = next((i for i, x in enumerate(pr.tracks) if x.kind == "video"), len(pr.tracks))
            pr.tracks.insert(idx, t)
        self._renumber_video_tracks()
        return t

    def nest_selected(self, name: str = "") -> Clip | None:
        """Clip > Nest: replace the selected clips with one nested-sequence clip (its picture and its sound)."""
        pr = self.project
        clips = [c for c in self.selected_clips() if not self.track_locked(c.track_id)]
        visual = [c for c in clips if c.kind != "audio" and pr.track(c.track_id).kind == "video"]
        if not visual:
            self.message.emit("Nest needs at least one video or graphic clip.", 4000)
            return None
        t0 = min(c.start for c in clips)
        t1 = max(c.end for c in clips)
        used = {c.track_id for c in clips}
        ids = {c.id for c in clips}
        for c in pr.clips:
            matte = c.track_matte.get("track")
            if matte and (c.id in ids or matte in used):
                if c.id not in ids or matte not in used or any(x.id not in ids for x in pr.clips_on(matte)):
                    self.message.emit("Nest the keyed clips and their entire matte track together.",5000)
                    return None
        tracks = [asdict(t) for t in pr.tracks if t.id in used]
        # One source track can keep its processing on the parent. For several,
        # preserve every child strip and route the mix to a clean parent track.
        rows = [row for row in tracks if row["kind"] == "audio"]
        if len(rows) == 1:
            rows[0].update(volume=1., pan=0., effects=[], automation={}, send_db=-96., sends={}, output_bus="",
                           muted=False, solo=False)
        else:
            for row in rows:
                for keys in row["automation"].values():
                    for key in keys:
                        key[0] -= t0
        inner = []
        for c in clips:
            d = asdict(c)
            d["start"] = round(c.start - t0, 6)
            d["group_id"] = ""
            inner.append(d)
        # the nest goes on the lowest video track of the selection (the one nearest V1)
        order = [t.id for t in pr.tracks]
        home = max((c.track_id for c in visual), key=order.index)
        pr.clips = [c for c in pr.clips if c.id not in ids]
        tr = self._free_track("video", t0, t1 - t0, home)
        name = name.strip() or self._unique_seq_name("Nested Sequence")
        sid = pr.add_sequence(name, {"width": pr.width, "height": pr.height, "fps": pr.fps,
                                     "tracks": tracks, "clips": inner,
                                     "submixes": copy.deepcopy(pr.submixes), "submix_db": pr.submix_db})
        nest = Clip("nest", tr.id, t0, t1 - t0, label=name, seq_ref=sid)
        pr.clips.append(nest)
        home_audio = next((c.track_id for c in clips if c.kind == "audio"), None)
        if len(rows) > 1:
            bus = self.add_track("audio")
            bus.solo = any(row["solo"] for row in rows)
            home_audio = bus.id
        snd = self._pair_nest(nest, home_audio)
        self.select(([snd.id] if snd else []) + [nest.id], linked=False)
        self.structure()
        self.sequencesChanged.emit()
        return nest

    def unnest(self, nest: Clip | None = None) -> list[Clip]:
        """Put a nest's clips back on the timeline (the part the nest clip shows). Its own effects are dropped."""
        pr = self.project
        nest = nest or self.primary()
        if nest and nest.kind == "audio" and nest.seq_ref and nest.link_id:
            nest = next((c for c in pr.clips if c.link_id == nest.link_id and c.kind == "nest"), None)
        if nest is None or nest.kind != "nest":
            return []
        if abs(nest.speed - 1) > 1e-6 or nest.remap != 1.0 or "remap" in nest.keyframes:
            self.message.emit("Set the nested clip's speed to 100% (no Time Remapping) before un-nesting.", 5000)
            return []
        sub = pr.nest_project(nest)
        if not sub or nest.track_matte or any(c.track_matte for c in sub.clips):
            self.message.emit("Check the nested sequence and remove Track Matte Key before unnesting.",5000)
            return []
        a, b = nest.in_point, nest.in_point + nest.duration
        shift = nest.start - a
        pr.clips = [c for c in pr.clips if c.id != nest.id and not (
            nest.link_id and c.link_id == nest.link_id and c.seq_ref == nest.seq_ref and c.kind == "audio")]
        made, link_map = [], {}
        for c in sorted(sub.clips, key=lambda x: x.start):
            if c.end <= a + 1e-6 or c.start >= b - 1e-6:
                continue
            c = copy.deepcopy(c)
            if c.start < a:
                self._trim_start(c, a)
            if c.end > b:
                self._trim_end(c, b)
            c.start += shift
            c.id = new_id()
            if c.link_id:
                c.link_id = link_map.setdefault(c.link_id, new_id())
            if c.sync_pair_id:
                c.sync_pair_id = link_map.setdefault(c.sync_pair_id, new_id())
            itr = sub.track(c.track_id)
            prefer = c.track_id if pr.track(c.track_id) else None
            kind = "audio" if c.kind == "audio" else c.kind
            if prefer is None and itr is not None and itr.kind == "caption":
                prefer = next((t.id for t in pr.tracks if t.kind == "caption"), None)
            c.track_id = self._free_track(kind, c.start, c.duration, prefer).id
            pr.clips.append(c)
            made.append(c)
        self.select([c.id for c in made], linked=False, grouped=False)
        self.structure()
        return made

    # ------------------------------------------------ marker
    def add_marker(self, name: str = ""):
        t = round(self.playhead, 3)
        if any(abs(m["t"] - t) < 1e-3 for m in self.project.markers):
            return
        self.project.markers.append({"t": t, "name": name or f"Marker {len(self.project.markers) + 1}",
                                     "color": "#5ec75e", "dur": 0.0, "comment": ""})
        self.project.markers.sort(key=lambda m: m["t"])
        self.commit()
