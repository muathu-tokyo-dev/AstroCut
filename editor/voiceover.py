"""Voice-over recording from the default microphone into an audio track (Qt Multimedia, WAV)."""
from __future__ import annotations

import os
import time

from PyQt6.QtCore import QObject, QUrl, pyqtSignal


class MicRecorder(QObject):
    """Thin wrapper over QMediaRecorder so the editor (and tests) only see start/stop + signals."""
    stopped = pyqtSignal(str)        # file written
    failed = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._rec = None
        self._session = None
        self._path = ""

    @staticmethod
    def available() -> bool:
        from PyQt6.QtMultimedia import QMediaDevices
        return bool(QMediaDevices.audioInputs())

    def start(self, path: str):
        from PyQt6.QtMultimedia import QAudioInput, QMediaCaptureSession, QMediaFormat, QMediaRecorder
        self._path = path
        self._session = QMediaCaptureSession(self)
        self._input = QAudioInput(self)
        self._session.setAudioInput(self._input)
        self._rec = QMediaRecorder(self)
        self._session.setRecorder(self._rec)
        fmt = QMediaFormat()
        fmt.setFileFormat(QMediaFormat.FileFormat.Wave)
        fmt.setAudioCodec(QMediaFormat.AudioCodec.Wave)
        self._rec.setMediaFormat(fmt)
        self._rec.setQuality(QMediaRecorder.Quality.HighQuality)
        self._rec.setOutputLocation(QUrl.fromLocalFile(path))
        self._rec.recorderStateChanged.connect(self._state)
        self._rec.errorOccurred.connect(lambda _e, msg: self.failed.emit(msg or "Recording failed"))
        self._rec.record()

    def stop(self):
        if self._rec is not None:
            self._rec.stop()

    def _state(self, st):
        from PyQt6.QtMultimedia import QMediaRecorder
        if st == QMediaRecorder.RecorderState.StoppedState and self._rec is not None:
            loc = self._rec.actualLocation().toLocalFile() or self._path
            self._rec = None
            self.stopped.emit(loc)


class VoiceOver(QObject):
    """Records while the timeline plays, then places the take on the chosen audio track."""
    stateChanged = pyqtSignal(bool, str)     # recording?, track id

    def __init__(self, window, recorder_factory=MicRecorder):
        super().__init__(window)
        self.w = window
        self.factory = recorder_factory
        self.rec = None
        self.track_id = ""
        self.start_t = 0.0

    @property
    def recording(self) -> bool:
        return self.rec is not None

    def folder(self) -> str:
        s = self.w.s
        if s.path:
            base = os.path.dirname(s.path)
        else:
            from .home import projects_root
            base = projects_root()
        d = os.path.join(base, "Voice-over")
        os.makedirs(d, exist_ok=True)
        return d

    def toggle(self, track_id: str):
        if self.recording:
            self.stop()
            return
        tr = self.w.s.project.track(track_id)
        if tr is None or tr.kind != "audio":
            return
        if tr.locked:
            self.w.statusBar().showMessage("Unlock the track to record a voice-over.", 4000)
            return
        if self.factory is MicRecorder and not MicRecorder.available():
            self.w.statusBar().showMessage("No microphone found.", 5000)
            return
        n = len([f for f in os.listdir(self.folder()) if f.lower().endswith(".wav")]) + 1
        path = os.path.join(self.folder(), f"Voice-over {n:02d} {time.strftime('%H%M%S')}.wav")
        self.track_id = track_id
        self.start_t = self.w.s.playhead
        self.rec = self.factory(self)
        self.rec.stopped.connect(self._finished)
        self.rec.failed.connect(self._failed)
        self.rec.start(path)
        if not (self.w.playing or self.w._mixing):
            self.w.toggle_play()            # play the cut while you talk (nothing to play on an empty timeline)
        self.stateChanged.emit(True, track_id)
        self.w.statusBar().showMessage(f"● Recording voice-over on {tr.name} — click the mic again to stop.")

    def stop(self):
        if self.rec is None:
            return
        if self.w.playing or self.w._mixing:
            self.w.stop()
        self.rec.stop()

    def _failed(self, msg):
        self.rec = None
        self.stateChanged.emit(False, self.track_id)
        self.w.statusBar().showMessage(f"Voice-over failed: {msg}", 6000)

    def _finished(self, path):
        self.rec = None
        self.stateChanged.emit(False, self.track_id)
        if not path or not os.path.exists(path) or os.path.getsize(path) < 100:
            self.w.statusBar().showMessage("Voice-over: nothing was recorded.", 5000)
            return
        s = self.w.s
        made = s.place_media(path, self.start_t, None, video=False, audio=True, atrack=self.track_id)
        if made:
            for c in made:
                c.role = "dialogue"
            s.select([c.id for c in made], linked=False)
            s.structure()
            self.w.statusBar().showMessage(f"Voice-over added: {os.path.basename(path)}", 5000)
