"""Source-relative synchronization. All edits are planned before mutating the project."""
from dataclasses import asdict
from copy import deepcopy
import subprocess
from PyQt6.QtCore import QThread, pyqtSignal
from PyQt6.QtWidgets import QLabel, QProgressBar, QPushButton, QTreeWidget, QTreeWidgetItem
import numpy as np
from PyQt6.QtWidgets import (QDialog, QFormLayout, QDialogButtonBox, QComboBox,
                             QLineEdit, QMessageBox, QDoubleSpinBox, QCheckBox)
from .model import Clip, Track
from .timecode import source_clock
from . import ffmpeg_utils as fu


def samples(c, start=0., length=180., channel=0, cancelled=lambda: False):
    duration = min(180., length, c.duration - start)
    if start < 0 or duration < .1:
        raise ValueError("Choose a range inside every clip.")
    cmd = [fu.FFMPEG, "-nostdin", "-v", "error", "-ss", str(c.in_point + start), "-i", c.path,
           "-map", f"0:a:{c.stream}", "-t", str(duration)]
    if channel:
        cmd += ["-af", f"pan=mono|c0=c{channel - 1}"]
    cmd += ["-ac", "1", "-ar", "2000", "-f", "f32le", "-"]
    with subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                          creationflags=fu.NO_WINDOW) as proc:
        while True:
            if cancelled():
                proc.kill()
                proc.communicate()
                raise InterruptedError()
            try:
                data, _ = proc.communicate(timeout=.1)
                break
            except subprocess.TimeoutExpired:
                continue
    x = np.frombuffer(data, dtype="<f4")
    if proc.returncode or x.size < 200 or not np.isfinite(x).all() or x.std() < 1e-6:
        raise ValueError(f"No usable audio in {c.name}. Try another range or channel.")
    x = x - x.mean()
    return x / np.linalg.norm(x)


def match(x, y):
    n = 1 << (len(x) + len(y) - 1).bit_length()
    corr = np.fft.irfft(np.fft.rfft(x, n) * np.fft.rfft(y[::-1], n), n)[:len(x) + len(y) - 1]
    peak = int(np.argmax(corr))
    best = corr[peak]
    if best < .18:
        raise ValueError("No reliable audio match. Try another range or channel.")
    # Compare distinct events, excluding the central 20 ms on either side.
    corr[max(0, peak - 40):peak + 41] = 0
    return (peak - len(y) + 1) / 2000., bool(corr.max() >= .95 * best)


def lag(x, y):
    return match(x, y)[0]


def analyze(clips, ref, start=0., length=180., channel=0, cancelled=lambda: False,
            progress=lambda n: None):
    if any(c.reverse or c.speed != 1 or c.hold >= 0 or c.remap != 1 or c.keyframes.get("remap")
           for c in clips):
        raise ValueError("Audio matching requires normal speed clips.")
    x = samples(ref, start, length, channel, cancelled)
    progress(1)
    delta, ambiguous = [], []
    done = 1
    for c in clips:
        if cancelled():
            raise InterruptedError()
        if c is ref:
            delta.append(0.)
            continue
        d, uncertain = match(x, samples(c, start, length, channel, cancelled))
        delta.append(d)
        if uncertain:
            ambiguous.append(c.name)
        done += 1
        progress(done)
    return delta, ambiguous


def offsets(pr, clips, mode, ref, index=0, *, start=0., length=180., channel=0):
    if mode == "Audio":
        return analyze(clips, ref, start, length, channel)[0]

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


def synchronize(s, clips, mode, ref, index=0, *, delta=None):
    pr = s.project
    if len({c.track_id for c in clips}) != len(clips):
        raise ValueError("Select one clip per track.")
    if any(s.track_locked(c.track_id) for c in clips):
        raise ValueError("Unlock selected tracks first.")
    if delta is None:
        delta = offsets(pr, clips, mode, ref, index)
    shift = max(ref.start, -min(delta))
    starts = [round((shift + d) * pr.rate) / pr.rate for d in delta]
    for c, t in zip(clips, starts):
        if not pr.is_free(c.track_id, t, c.duration, ignore=[c.id]):
            raise ValueError("Synchronization would overwrite another clip.")
    for c, t in zip(clips, starts):
        c.start = t
    from .avsync import mark
    for link in {c.link_id for c in clips if c.link_id}:
        pair=[c for c in pr.clips if c.link_id==link]
        if all(c in clips for c in pair):
            mark(pair)
    s.structure()


def merge(s, clips, mode, ref, index, name, folder, discard=False, multicam=False, master=None, *, delta=None):
    pr = s.project
    if multicam and sum(c.kind=="video" for c in clips)<2:
        raise ValueError("Select at least two video sources.")
    if delta is None:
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


class AudioAnalysis(QThread):
    progress = pyqtSignal(int)

    def __init__(self, clips, ref, start, length, channel):
        super().__init__()
        self.args = (*deepcopy((clips, ref)), start, length, channel)
        self.result = None
        self.error = ""

    def run(self):
        try:
            self.result = analyze(*self.args, self.isInterruptionRequested, self.progress.emit)
        except InterruptedError:
            pass
        except Exception as ex:
            self.error = str(ex)


class AudioReview(Options):
    """Review results in the Qt event loop. The worker only sees copied clips."""
    def __init__(self, parent, session, clips, ref):
        super().__init__(parent, "Synchronize Audio")
        self.s, self.clips, self.ref = session, clips, ref
        self.project = session.project
        self.seq = self.project.seq_id
        self.version = session.history.index
        self.snapshot = deepcopy(clips)
        self.worker = self.delta = None
        self.closing = self.stale = False
        self.setMinimumWidth(490)
        reference = QLabel()
        reference.setText(ref.name)
        reference.setWordWrap(True)
        self.form.addRow("Reference", reference)
        channels = min(self.project.media[c.path].channels for c in clips)
        self.channel = self.combo("Track Channel", ["Mix Down"] + [str(i+1) for i in range(channels)])
        duration = min(c.duration for c in clips)
        self.start, self.length = QDoubleSpinBox(), QDoubleSpinBox()
        for label, box, lo, hi in (("Start from Clip In", self.start, 0., max(0., duration - .1)),
                                   ("Duration", self.length, .1, min(180., duration))):
            box.setRange(lo, hi)
            box.setSuffix(" s")
            self.form.addRow(label, box)
        self.length.setValue(min(180., duration))
        self.start.valueChanged.connect(lambda v: self.length.setMaximum(min(180., duration - v)))
        self.preview = QTreeWidget()
        self.preview.setHeaderLabels(["Clip", "Offset from Reference"])
        self.preview.setRootIsDecorated(False)
        self.preview.setColumnWidth(0, 255)
        self.preview.setMaximumHeight(160)
        self.form.addRow(self.preview)
        self.bar = QProgressBar()
        self.bar.setRange(0, len(clips))
        self.form.addRow(self.bar)
        self.status = QLabel("Choose a range, then click Analyze.")
        self.status.setWordWrap(True)
        self.form.addRow(self.status)
        self.confirm = QCheckBox("Use these offsets despite multiple matches")
        self.confirm.hide()
        self.form.addRow(self.confirm)
        buttons = QDialogButtonBox()
        self.run_button = buttons.addButton("Analyze", QDialogButtonBox.ButtonRole.ActionRole)
        self.apply = buttons.addButton("Apply", QDialogButtonBox.ButtonRole.ApplyRole)
        buttons.addButton(QDialogButtonBox.StandardButton.Cancel)
        self.form.addRow(buttons)
        self.run_button.clicked.connect(self.begin)
        self.apply.clicked.connect(self.accept)
        buttons.rejected.connect(self.reject)
        self.confirm.toggled.connect(self.apply.setEnabled)
        self.start.valueChanged.connect(self.reset)
        self.length.valueChanged.connect(self.reset)
        self.channel.currentIndexChanged.connect(self.reset)
        self.apply.setEnabled(False)
        session.projectReset.connect(self.invalidate)
        session.sequencesChanged.connect(self.invalidate)
        session.structureChanged.connect(self.invalidate)
        session.offlineChanged.connect(self.invalidate)

    def reset(self):
        self.delta = None
        self.preview.clear()
        self.bar.setValue(0)
        self.confirm.setChecked(False)
        self.confirm.hide()
        self.apply.setEnabled(False)
        if not self.stale:
            self.status.setText("Click Analyze to preview offsets.")

    def invalidate(self):
        self.stale = True
        if self.worker:
            self.worker.requestInterruption()
        self.reset()
        self.run_button.setEnabled(False)
        self.status.setText("Project changed. Close and reopen Synchronize.")

    def valid(self):
        if (self.stale or self.s.project is not self.project or self.s.project.seq_id != self.seq
                or self.s.history.index != self.version or self.clips != self.snapshot
                or any(c.track_id and self.project.clip(c.id) is not c for c in self.clips)):
            self.invalidate()
            return False
        return True

    def busy(self, running):
        for control in (self.start, self.length, self.channel, self.run_button):
            control.setEnabled(not running and not self.stale)

    def begin(self):
        if self.worker or not self.valid():
            return
        self.reset()
        self.busy(True)
        self.status.setText("Analyzing audio…")
        self.worker = AudioAnalysis(self.clips, self.ref, self.start.value(), self.length.value(),
                                    self.channel.currentIndex())
        self.worker.progress.connect(self.bar.setValue)
        self.worker.finished.connect(self.finished_analysis)
        self.worker.start()

    def finished_analysis(self):
        job, self.worker = self.worker, None
        if self.closing:
            super().reject()
            return
        self.busy(False)
        if not self.valid():
            return
        if job.result is None:
            self.status.setText(job.error or "Analysis canceled.")
            return
        self.delta, ambiguous = job.result
        for c, d in zip(self.clips, self.delta):
            QTreeWidgetItem(self.preview, [c.name, f"{d:+.3f} s  ({round(d*self.project.rate):+d} frames)"])
        self.confirm.setVisible(bool(ambiguous))
        self.apply.setEnabled(not ambiguous)
        self.status.setText("Multiple matches for " + ", ".join(ambiguous) if ambiguous
                            else "Review the offsets before applying.")

    def accept(self):
        if self.delta is not None and self.apply.isEnabled() and self.valid():
            super().accept()

    def reject(self):
        if self.worker:
            self.closing = True
            self.status.setText("Canceling…")
            self.worker.requestInterruption()
        else:
            super().reject()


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
        delta = None
        if args[2] == "Audio":
            review = AudioReview(w, s, clips, args[3])
            accepted = review.exec()
            if accepted and review.valid():
                delta = review.delta
            review.deleteLater()
            if delta is None:
                return
        try:
            if panel:
                sid = merge(*args, name.text().strip() or "Merged", panel.cur_bin, discard.isChecked(), multicam,
                            sources[master.currentIndex()] if multicam and sources else None, delta=delta)
                s.message.emit("Drag the new sequence from Project to the Timeline.",5000)
                return sid
            synchronize(*args, delta=delta)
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
