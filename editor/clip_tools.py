"""Source-relative synchronization. All edits are planned before mutating the project."""
from dataclasses import asdict
import numpy as np
from PyQt6.QtWidgets import (QDialog, QFormLayout, QDialogButtonBox, QComboBox,
                             QLineEdit, QMessageBox, QDoubleSpinBox, QCheckBox)
from .model import Clip, Track
from .timecode import source_clock
from . import ffmpeg_utils as fu


def samples(c):
    cmd = [fu.FFMPEG, "-v", "error", "-ss", str(c.in_point), "-i", c.path,
           "-map", f"0:a:{c.stream}", "-t", str(min(180., c.duration)), "-ac", "1",
           "-ar", "2000", "-f", "f32le", "-"]
    buf = fu.run(cmd)
    x = np.frombuffer(buf.stdout, dtype="<f4")
    if buf.returncode or x.size < 200 or x.std() < 1e-6:
        raise ValueError("No usable audio in " + c.name)
    x = x - x.mean()
    return x / np.linalg.norm(x)


def lag(x, y):
    n = 1 << (len(x) + len(y) - 1).bit_length()
    corr = np.fft.irfft(np.fft.rfft(x, n) * np.fft.rfft(y[::-1], n), n)
    peak = int(np.argmax(corr))
    if corr[peak] < .18:
        raise ValueError("No reliable audio match in the first 180 seconds.")
    return (peak - len(y) + 1) / 2000.


def offsets(pr, clips, mode, ref, index=0):
    if mode == "Audio":
        if any(c.reverse or c.speed != 1 or c.hold >= 0 or c.remap != 1 or c.keyframes.get("remap")
               for c in clips):
            raise ValueError("Audio matching requires normal speed clips.")
        x = samples(ref)
        return [0. if c is ref else lag(x, samples(c)) for c in clips]

    def point(c):
        media = pr.media[c.path]
        if mode == "In Points":
            return 0.
        if mode == "Out Points":
            return c.duration
        if mode == "Timecode":
            if not media.timecode or c.reverse or c.speed != 1:
                raise ValueError("Use normal speed clips with source timecode.")
            clock = source_clock(media)
            return -(clock.start / clock.fps + c.in_point)
        points = [c.marker_time(m["t"]) for m in media.markers]
        points = sorted(t for t in points if t is not None)
        if len(points) <= index:
            raise ValueError("This marker must be visible on every clip.")
        return points[index] - c.start
    anchor = point(ref)
    return [anchor - point(c) for c in clips]


def synchronize(s, clips, mode, ref, index=0):
    pr = s.project
    if len({c.track_id for c in clips}) != len(clips):
        raise ValueError("Select one clip per track.")
    if any(s.track_locked(c.track_id) for c in clips):
        raise ValueError("Unlock selected tracks first.")
    delta = offsets(pr, clips, mode, ref, index)
    shift = max(ref.start, -min(delta))
    starts = [round((shift + d) * pr.rate) / pr.rate for d in delta]
    for c, t in zip(clips, starts):
        if not pr.is_free(c.track_id, t, c.duration, ignore=[c.id]):
            raise ValueError("Synchronization would overwrite another clip.")
    for c, t in zip(clips, starts):
        c.start = t
    s.structure()


def merge(s, clips, mode, ref, index, name, folder, discard=False, multicam=False, master=None):
    pr = s.project
    if multicam and sum(c.kind=="video" for c in clips)<2:
        raise ValueError("Select at least two video sources.")
    delta = offsets(pr, clips, mode, ref, index)
    video, audio, items = [], [], []
    for c, d in zip(clips, delta):
        m = pr.media[c.path]
        start = round((d - min(delta)) * pr.rate) / pr.rate
        for kind, tracks in (("video", video), ("audio", audio)):
            if kind == "video" and m.kind != "video":
                continue
            if kind == "audio" and (not m.has_audio or (discard and m.kind == "video")
                                    or (multicam and c is not (master or ref))):
                continue
            tr = Track(kind, kind[0].upper() + str(len(tracks)+1))
            tracks.append(tr)
            items.append(Clip(kind, tr.id, start, c.duration, path=c.path, in_point=c.in_point))
    if not audio and not multicam:
        raise ValueError("Select audio to merge.")
    if any(m["name"] == name for m in pr.seqs):
        name = s._unique_seq_name(name)
    sid = pr.add_sequence(name, dict(width=pr.width, height=pr.height,
                          fps=pr.fps, tracks=list(map(asdict, video[::-1]+audio)),
                          clips=list(map(asdict, items))))
    pr.seq_meta(sid)["bin"] = folder
    if multicam:
        pr.seq_meta(sid)["multicam"] = True
    s.structure()
    s.sequencesChanged.emit()
    return sid


class Options(QDialog):
    def __init__(self, parent, title):
        super().__init__(parent)
        self.setWindowTitle(title)
        self.setMinimumWidth(385)
        self.form = QFormLayout(self)
        self.form.setContentsMargins(20, 20, 20, 18)
        self.form.setVerticalSpacing(12)

    def combo(self, title, values, current=""):
        box = QComboBox()
        box.addItems(values)
        box.setCurrentText(current)
        self.form.addRow(title, box)
        return box

    def ask(self):
        flags = QDialogButtonBox.StandardButton
        buttons = QDialogButtonBox(flags.Ok | flags.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        self.form.addRow(buttons)
        return self.exec()


def sync_dialog(w, panel=None, multicam=False):
    s, pr = w.s, w.s.project
    title = "Create Multi-Camera Source Sequence" if multicam else "Merge Clips" if panel else "Synchronize Clips"
    if panel:
        clips = [Clip(m.kind, "", 0., m.duration, path=m.path) for k in panel.selected_keys()
                 if (m := pr.media.get(k)) and m.kind in ("video", "audio")]
        if not multicam and sum(c.kind == "video" for c in clips) > 1:
            s.message.emit("Select at most one video and one or more audio files.", 4000)
            return
    else:
        clips = s.selected_clips()
    if len(clips) < 2 or any(c.path not in pr.media or s.is_offline(c.path) for c in clips):
        s.message.emit("Select at least two online clips.", 4000)
        return
    dlg = Options(w, title)
    if panel:
        name = QLineEdit(clips[0].name + (" - Multicam" if multicam else " - Merged"))
        dlg.form.addRow("Name", name)
    ref = dlg.combo("Reference", [f"{i+1}. {c.name}" for i,c in enumerate(clips)])
    sources = [c for c in clips if pr.media[c.path].has_audio]
    if multicam:
        master = dlg.combo("Audio Master",[c.name for c in sources] or ["No audio"])
    mode = dlg.combo("Synchronize Point", ["In Points", "Out Points", "Timecode", "Clip Marker", "Audio"])
    count = min(sum(c.marker_time(m["t"]) is not None for m in pr.media[c.path].markers) for c in clips)
    marker = dlg.combo("Clip Marker", [str(i+1) for i in range(count)])
    mode.model().item(3).setEnabled(count > 0)
    mode.model().item(2).setEnabled(all(pr.media[c.path].timecode for c in clips))
    mode.model().item(4).setEnabled(all(pr.media[c.path].has_audio for c in clips))
    marker.setEnabled(False)
    mode.currentTextChanged.connect(lambda text: marker.setEnabled(text == "Clip Marker"))
    discard = QCheckBox("Remove Audio From AV Clip")
    if panel and not multicam:
        dlg.form.addRow(discard)
    if dlg.ask():
        args = (s, clips, mode.currentText(), clips[ref.currentIndex()], marker.currentIndex())
        try:
            if panel:
                sid = merge(*args, name.text().strip() or "Merged", panel.cur_bin, discard.isChecked(), multicam,
                            sources[master.currentIndex()] if multicam and sources else None)
                s.message.emit("Drag the new sequence from Project to the Timeline.",5000)
                return sid
            synchronize(*args)
        except ValueError as ex:
            QMessageBox.warning(w, title, str(ex))

def modify(w, action, panel=None):
    s, pr = w.s, w.s.project
    panel = panel or w.active_project(False)
    keys = panel.selected_keys() if panel else [c.path for c in s.selected_clips()]
    media = [pr.media[k] for k in dict.fromkeys(keys) if k in pr.media]
    if not media or (action != "Make Offline" and len(media) != 1):
        s.message.emit("Select a source file in the Project panel.", 4000)
        return
    m = media[0]
    if action == "Make Offline":
        if QMessageBox.question(w, action, f"Make {len(media)} file(s) offline?\nMedia files remain on disk.") != QMessageBox.StandardButton.Yes:
            return
        for item in media:
            item.offline = True
        if w.source.media in media:
            w.source.stop()
            w.source.view.image = None
            for reader in (w.source.reader, w.source.scrub_reader):
                if reader:
                    reader.close()
            w.source.reader = w.source.scrub_reader = None
            w.source.scrub.set_state(0., 0.)
            w.source.loaded.emit("(no clips)")
            w.source.media = None
            w.source.view.update()
        s.check_offline()
    else:
        dlg = Options(w, action)
        if action == "Audio Channels":
            if not m.has_audio:
                return
            mode = dlg.combo("Channel Mapping", ["Stereo", "Mono", "Left Only", "Right Only", "Swap Left/Right"]
                             if m.channels >= 2 else ["Stereo", "Mono"], m.channels_mode)
            if not dlg.ask():
                return
            m.channels_mode = mode.currentText()
        elif action == "Field Options":
            mode = dlg.combo("Processing Options", ["None", "Upper Field First", "Lower Field First"], m.field_mode)
            if not dlg.ask():
                return
            m.field_mode = mode.currentText()
        else:
            if m.kind != "video":
                return
            rate = QDoubleSpinBox()
            rate.setRange(1., 240.)
            rate.setDecimals(3)
            rate.setValue(m.fps)
            dlg.form.addRow("Assume this frame rate", rate)
            native = QCheckBox(f"Use frame rate from file ({m.native_fps or m.fps:g})")
            dlg.form.addRow(native)
            native.toggled.connect(rate.setDisabled)
            if not dlg.ask():
                return
            m.native_fps = m.native_fps or m.fps
            new = m.native_fps if native.isChecked() else rate.value()
            ratio = m.fps / new
            m.duration *= ratio
            m.fps = new
            for point in m.markers:
                point["t"] *= ratio
                point["dur"] = point.get("dur", 0) * ratio
    w.stop()
    w.renderer.clear()
    s.structure()
