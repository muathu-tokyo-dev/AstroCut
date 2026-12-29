"""Timeline > audio track header > Voice Over Cleanup."""
from pathlib import Path
import shutil
from tempfile import TemporaryDirectory
from uuid import uuid4

from PyQt6.QtCore import Qt, QThread, QUrl, QTimer, pyqtSignal
from PyQt6.QtMultimedia import QAudioOutput, QMediaPlayer
from PyQt6.QtWidgets import (QComboBox, QDialog, QFileDialog, QHBoxLayout, QLabel, QListWidget,
                             QMessageBox, QPushButton, QSlider, QVBoxLayout)

from . import vo_cleanup as vo


class Analysis(QThread):
    progress = pyqtSignal(str)

    def __init__(self, parent, *args):
        super().__init__(parent)
        self.args = args
        self.analysis = None
        self.error = ""

    def check(self):
        if self.isInterruptionRequested():
            raise InterruptedError

    def run(self):
        try:
            self.analysis = vo.analyze(*self.args, self.progress.emit, self.check)
        except InterruptedError:
            pass
        except Exception as exc:
            self.error = str(exc)[:500] or type(exc).__name__


def clock(seconds):
    minutes, sec = divmod(round(seconds*10), 600)
    return f"{minutes:02d}:{sec/10:04.1f}"


def copy_new(source, destination):
    # Never overwrite existing media, including symlinks to original recordings.
    with source.open("rb") as src, destination.open("xb") as dst:
        try:
            shutil.copyfileobj(src, dst, 1024*1024)
            dst.flush()
        except Exception:
            dst.close()
            destination.unlink(missing_ok=True)
            raise


class CleanupDialog(QDialog):
    def __init__(self, parent, session, tid, work):
        super().__init__(parent)
        self.setWindowTitle("Voice Over Cleanup")
        self.setMinimumWidth(550)
        self.session, self.tid, self.work = session, tid, work
        self.job = self.analysis = None
        self.original = True
        self.player = QMediaPlayer(self)
        self.output = QAudioOutput(self)
        self.player.setAudioOutput(self.output)
        layout = QVBoxLayout(self)
        layout.setSpacing(10)
        layout.addWidget(QLabel(f"Voice track  ·  {session.project.track(tid).name}"))
        options = QHBoxLayout()
        self.language = QComboBox()
        for label, code in [("Vietnamese", "vi"), ("English", "en"), ("Auto-detect", None)]:
            self.language.addItem(label, code)
        self.model = QComboBox()
        for label, size in [("Whisper small", "small"), ("Whisper medium", "medium"),
                            ("Whisper large-v3", "large-v3"), ("Long pauses only", None)]:
            self.model.addItem(label, size)
        self.model.setCurrentIndex(1)
        self.clean = QPushButton("Auto Clean")
        self.clean.setDefault(True)
        self.clean.clicked.connect(self.start)
        for widget in (self.language, self.model, self.clean):
            options.addWidget(widget)
        layout.addLayout(options)
        info = QLabel("Local analysis · First use downloads the selected model.\n"
                      "Only use a dedicated voice track. Later words may move earlier relative to video.")
        info.setWordWrap(True)
        layout.addWidget(info)
        self.status = QLabel("Find long pauses, isolated fillers, restarts and repeated takes.")
        self.status.setWordWrap(True)
        self.status.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.status)
        self.listing = QListWidget()
        self.listing.setAccessibleName("Edits in the original recording")
        self.listing.itemActivated.connect(self.audition)
        layout.addWidget(self.listing)
        controls = QHBoxLayout()
        self.before = QPushButton("Original")
        self.after = QPushButton("Cleaned")
        self.pause = QPushButton("Pause")
        self.before.clicked.connect(lambda: self.play(True))
        self.after.clicked.connect(lambda: self.play(False))
        self.pause.clicked.connect(self.player.pause)
        self.slider = QSlider(Qt.Orientation.Horizontal)
        self.slider.setAccessibleName("Preview position")
        self.slider.sliderMoved.connect(self.player.setPosition)
        self.time = QLabel("00:00.0")
        for widget in (self.before, self.after, self.pause, self.slider, self.time):
            controls.addWidget(widget)
        layout.addLayout(controls)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.update_time)
        self.timer.start(100)
        layout.addWidget(QLabel("Apply adds a WAV on VO Cleaned and mutes the original. Undo restores the mix."))
        buttons = QHBoxLayout()
        self.cancel = QPushButton("Cancel")
        self.cancel.clicked.connect(self.reject)
        self.export = QPushButton("Export WAV…")
        self.export.clicked.connect(self.export_wav)
        self.apply = QPushButton("Apply")
        self.apply.clicked.connect(self.apply_result)
        buttons.addWidget(self.cancel)
        buttons.addStretch()
        buttons.addWidget(self.export)
        buttons.addWidget(self.apply)
        layout.addLayout(buttons)
        self.enable_preview(False)
        self.model.currentIndexChanged.connect(self.invalidate)
        self.language.currentIndexChanged.connect(self.invalidate)

    def enable_preview(self, ready):
        for widget in (self.before, self.after, self.pause, self.slider, self.export, self.apply):
            widget.setEnabled(ready)

    def invalidate(self):
        self.player.setSource(QUrl())
        self.listing.clear()
        self.analysis = None
        self.enable_preview(False)
        self.language.setEnabled(bool(self.model.currentData()))
        self.status.setText("Ready to analyze.")

    def start(self):
        self.invalidate()
        try:
            self.source = vo.isolate(self.session.project, self.tid)
        except (OSError, ValueError) as exc:
            self.status.setText(str(exc))
            return
        self.version = (self.session.project, self.session.audio_version)
        for widget in (self.clean, self.model, self.language):
            widget.setEnabled(False)
        self.job = Analysis(self, self.source, self.work, self.language.currentData(), self.model.currentData())
        self.job.progress.connect(self.status.setText)
        self.job.finished.connect(self.finished_job)
        self.job.start()

    def finished_job(self):
        job, self.job = self.job, None
        job.deleteLater()
        if not self.cancel.isEnabled():
            self.reject()
            return
        self.model.setEnabled(True)
        self.language.setEnabled(bool(self.model.currentData()))
        self.clean.setEnabled(True)
        if job.error or not job.analysis:
            self.status.setText(job.error or "Analysis stopped.")
            return
        self.analysis = job.analysis
        edits, before, after, count = self.analysis
        speech = sum(e.reason != "Pause" for e in edits)
        detail = f"{count} words recognized" if count else "Pauses only"
        self.status.setText(f"{clock(before/vo.RATE)}  →  {clock(after/vo.RATE)}   ·   {detail}\n"
                            f"{speech} speech edits   ·   {len(edits)-speech} pauses shortened   ·   "
                            "Double-click an edit to hear the original.")
        for e in edits:
            self.listing.addItem(f"{clock(e.start/vo.RATE)} – {clock(e.end/vo.RATE)}    {e.reason}")
        self.enable_preview(True)
        self.apply.setEnabled(bool(edits))
        self.original = True
        self.player.setSource(QUrl.fromLocalFile(str(self.work/"Original.wav")))
        self.slider.setRange(0, before//48)

    def update_time(self):
        if self.analysis and not self.slider.isSliderDown():
            self.slider.setValue(self.player.position())
            self.time.setText(clock(self.player.position()/1000))

    def audition(self, item):
        e = self.analysis[0][self.listing.row(item)]
        self.play(True, max(0, e.start-vo.RATE))

    def play(self, original, position=None):
        if position is None:
            position = self.player.position()*48
            if original != self.original:
                removed = 0
                for e in self.analysis[0]:
                    left = e.start-removed
                    if position < left:
                        break
                    fade = vo.FADE if e.start and e.end <= self.analysis[1]-vo.BIN else 0
                    delta = e.end-e.start+fade
                    position = position+delta if original else max(left, position-delta)
                    if not original:
                        removed += delta
        self.original = original
        duration = self.analysis[1 if original else 2]
        self.slider.setRange(0, duration//48)
        path = self.work/("Original.wav" if original else "Cleaned.wav")
        self.player.setSource(QUrl.fromLocalFile(str(path)))
        self.player.setPosition(position//48 if position < duration-480 else 0)
        self.player.play()

    def export_wav(self):
        path, _ = QFileDialog.getSaveFileName(self, "Export to a new WAV", "VO Cleaned.wav", "WAV (*.wav)")
        if not path:
            return
        dest = Path(path)
        if dest.suffix.lower() != ".wav":
            dest = Path(path+".wav")
        try:
            copy_new(self.work/"Cleaned.wav", dest)
            self.status.setText(f"Saved {dest}")
        except FileExistsError:
            self.status.setText("Choose a new filename to keep existing media safe.")
        except OSError as exc:
            self.status.setText(str(exc))

    def apply_result(self):
        p, version = self.version
        if p is not self.session.project or version != self.session.audio_version:
            self.invalidate()
            self.status.setText("Timeline changed. Analyze the track again.")
            return
        root = Path(self.session.path).parent if self.session.path else Path.home()/"Music"/"AstroCut"
        dest = root/"Voice Overs"/f"VO Cleaned {uuid4().hex[:12]}.wav"
        try:
            dest.parent.mkdir(parents=True, exist_ok=True)
            copy_new(self.work/"Cleaned.wav", dest)
            vo.apply_track(self.session, self.tid, self.source[1], dest)
        except Exception as exc:
            self.status.setText(str(exc))
            return
        self.accept()

    def done(self, code):
        if self.job is not None:
            self.job.requestInterruption()
            self.cancel.setEnabled(False)
            self.status.setText("Stopping after the current operation…")
            return
        self.timer.stop()
        self.player.setSource(QUrl())
        super().done(code)


def open_cleanup(timeline, tid):
    window = timeline.window()
    voice = getattr(window, "voice", None)
    if voice and (voice.recording or voice.arming):
        QMessageBox.information(timeline, "Voice Over Cleanup", "Finish recording first.")
        return
    if hasattr(window, "stop"):
        window.stop()
    with TemporaryDirectory(prefix="AstroCut-VO-", ignore_cleanup_errors=True) as folder:
        dialog = CleanupDialog(timeline, timeline.s, tid, Path(folder))
        dialog.exec()
        dialog.deleteLater()
