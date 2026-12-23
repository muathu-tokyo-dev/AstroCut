"""Voice-over recording from the default microphone into an audio track (Qt Multimedia, WAV)."""
from __future__ import annotations

import math
import struct
import os
import time

from PyQt6.QtCore import QElapsedTimer, QObject, QTimer, pyqtSignal
from PyQt6.QtWidgets import QDialog, QDialogButtonBox, QFormLayout, QLabel, QSpinBox

from . import recent

LEAD_MAX = 5
LATENCY_AUTO = -1       # "Latency compensation (ms)" setting: measure it from the recorder
LATENCY_MAX = 1000      # ms


def settings_values() -> tuple[int, int]:
    """(countdown seconds, pre-roll seconds) from the app settings."""
    st = recent.settings()

    def get(key, default):
        try:
            return max(0, min(LEAD_MAX, int(st.value(key, default))))
        except (TypeError, ValueError):
            return default
    return get("vo_countdown", 3), get("vo_preroll", 0)


def save_settings(countdown: int, preroll: int) -> None:
    st = recent.settings()
    st.setValue("vo_countdown", max(0, min(LEAD_MAX, int(countdown))))
    st.setValue("vo_preroll", max(0, min(LEAD_MAX, int(preroll))))
    st.sync()


def latency_setting() -> int:
    """Latency compensation in ms, or LATENCY_AUTO (the default: what the recorder measured)."""
    try:
        v = int(recent.settings().value("vo_latency", LATENCY_AUTO))
    except (TypeError, ValueError):
        return LATENCY_AUTO
    return LATENCY_AUTO if v < 0 else min(LATENCY_MAX, v)


def save_latency(ms: int) -> None:
    st = recent.settings()
    st.setValue("vo_latency", LATENCY_AUTO if int(ms) < 0 else min(LATENCY_MAX, int(ms)))
    st.sync()


class SettingsDialog(QDialog):
    """Voice-over Record Settings: countdown before recording, pre-roll playback before the punch-in."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Voice-over Record Settings")
        f = QFormLayout(self)
        cd, pre = settings_values()
        self.countdown = QSpinBox()
        self.countdown.setRange(0, LEAD_MAX)
        self.countdown.setSuffix(" s")
        self.countdown.setValue(cd)
        self.preroll = QSpinBox()
        self.preroll.setRange(0, LEAD_MAX)
        self.preroll.setSuffix(" s")
        self.preroll.setValue(pre)
        self.latency = QSpinBox()
        self.latency.setRange(LATENCY_AUTO, LATENCY_MAX)
        self.latency.setSingleStep(10)
        self.latency.setSpecialValueText("Auto")       # shown at the minimum (-1)
        self.latency.setSuffix(" ms")
        self.latency.setValue(latency_setting())
        f.addRow("Countdown", self.countdown)
        f.addRow("Pre-roll", self.preroll)
        f.addRow("Latency compensation (ms)", self.latency)
        note = QLabel("Countdown: 3-2-1 in the Program Monitor before recording starts.\n"
                      "Pre-roll: the timeline starts playing this much before the playhead so you hear\n"
                      "your cue; recording (and the new clip) still start at the playhead.\n"
                      "Latency compensation: the microphone starts a little late; the take is moved later\n"
                      "by this much so it lines up with the picture. Auto = measured for each take.")
        note.setObjectName("Dim")
        f.addRow(note)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        f.addRow(bb)

    def accept(self):
        save_settings(self.countdown.value(), self.preroll.value())
        save_latency(self.latency.value())
        super().accept()


class MicRecorder(QObject):
    """Capture unprocessed interleaved samples delivered by the default input.
    `latency` (s, None until known): how long after the record request the first sound was captured,
    measured from the recorder's own duration: at a moment `now` (ms since the request) the file holds
    `duration` ms, so recording began at now - duration. The smallest estimate of the first 2 s is kept."""
    stopped = pyqtSignal(str)        # file written
    failed = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.latency = None
        self._clock = QElapsedTimer()
        self._rec = None
        self._device = self._file = None
        self._path = ""
        self._poll = QTimer(self)
        self._poll.setInterval(30)
        self._poll.timeout.connect(self._check)

    @staticmethod
    def available() -> bool:
        from PyQt6.QtMultimedia import QMediaDevices
        return bool(QMediaDevices.audioInputs())

    def start(self, path: str):
        from PyQt6.QtMultimedia import QAudioSource, QMediaDevices
        device = QMediaDevices.defaultAudioInput()
        if device.isNull():
            self.failed.emit("No default recording device.")
            return
        fmt = device.preferredFormat()
        # Use a capture session if the native input cannot supply direct PCM.
        self._fallback = None
        if not fmt.isValid() or fmt.channelCount() > 2:
            self._wave(path)
            return
        self._retry = True
        try:
            self._capture(path, QAudioSource(device, fmt, self), fmt)
        except (RuntimeError, TypeError, ValueError) as exc:
            if self._rec is not None:
                self._finish(str(exc))
            else:
                self._wave(path)

    def _wave(self, path):
        self._retry = False
        if os.path.exists(path):
            path = path[:-4] + "-" + str(time.time_ns()) + ".wav"
        self._fallback = alt = _WaveRecorder(self)
        alt.failed.connect(self.failed.emit)
        alt.failed.connect(alt.deleteLater)
        alt.stopped.connect(alt.deleteLater)

        def done(location):
            self.latency = alt.latency
            self.stopped.emit(location)
        alt.stopped.connect(done)
        try:
            alt.start(path)
        except (OSError, RuntimeError, TypeError, ValueError) as exc:
            self.failed.emit(str(exc))

    def _capture(self, path, source, fmt):
        from PyQt6.QtMultimedia import QAudioFormat
        self._rec, self._path = source, path
        self._size = 0
        self._frame, self._rate = fmt.bytesPerFrame(), fmt.sampleRate()
        self._channels = fmt.channelCount()
        self._float = fmt.sampleFormat() == QAudioFormat.SampleFormat.Float
        self.latency = None
        try:
            if not fmt.isValid() or self._channels > 2:
                raise ValueError("Select a mono or stereo input in Windows Sound settings.")
            self._file = open(path, "xb")
            self._file.write(self._header())
            source.setBufferSize(self._frame * self._rate)
            self._clock.start()
            self._device = source.start()
            if self._device is None:
                raise OSError("Could not start the recording device.")
            self._device.readyRead.connect(self._check)
            self._poll.start()
            self._check()
        except (OSError, ValueError, RuntimeError) as exc:
            self._finish(str(exc))

    def _header(self):
        # Preserve the device format, including IEEE float. No volume,
        # resampling, silence threshold, channel mix or noise suppression.
        n = self._size
        fmt = struct.pack("<HHIIHH", 3 if self._float else 1, self._channels,
                          self._rate, self._rate*self._frame, self._frame,
                          self._frame*8//self._channels)
        fact = b""
        if self._float:
            fmt += bytes(2)
            fact = struct.pack("<4sII", b"fact", 4, n//self._frame)
        chunks = struct.pack("<4sI", b"fmt ", len(fmt)) + fmt + fact + struct.pack("<4sI", b"data", n)
        return struct.pack("<4sI4s", b"RIFF", 4+len(chunks)+n+(n & 1), b"WAVE") + chunks

    def _drain(self):
        if self._device is None:
            return
        data = bytes(self._device.readAll())
        if not data:
            return
        if self._size + len(data) > 0xffffffff - 64:
            raise OSError("WAV size limit reached. Start a new take.")
        if self._file.write(data) != len(data):
            raise OSError("Short write while recording.")
        self._size += len(data)
        self.note_duration(1000 * self._size / (self._frame*self._rate))

    def note_duration(self, dur_ms, now_ms=None):
        """A duration reading of the file being recorded (ms); `now_ms` = ms since the request (tests)."""
        if dur_ms is None or dur_ms <= 0 or not (self._clock.isValid() or now_ms is not None):
            return
        now = float(self._clock.elapsed() if now_ms is None else now_ms)
        if now > 2000 and self.latency is not None:
            return
        est = max(0.0, min(LATENCY_MAX, now - float(dur_ms))) / 1000.0
        self.latency = est if self.latency is None else min(self.latency, est)

    def stop(self):
        self._retry = False
        if getattr(self, "_fallback", None):
            self._fallback.stop()
            return
        if self._rec is not None:
            self._check()
            self._finish()

    def _check(self):
        if self._rec is None:
            return
        from PyQt6.QtMultimedia import QAudio as QtAudio
        try:
            self._drain()
            if (self._rec.error() not in (QtAudio.Error.NoError, QtAudio.Error.UnderrunError)
                    or self._rec.state() == QtAudio.State.StoppedState
                    or (not self._size and self._clock.elapsed() > 1400)):
                self._finish("Audio input interrupted. Check the device and the partial WAV.")
        except (OSError, RuntimeError) as exc:
            self._finish(str(exc))

    def _finish(self, error=""):
        if self._rec is None:
            return
        self._poll.stop()
        source, self._rec = self._rec, None
        self._device = None
        source.stop()
        source.deleteLater()
        if self._file is not None:
            file, self._file = self._file, None
            try:
                with file:
                    if self._size & 1:
                        file.write(bytes(1))
                    file.seek(0)
                    file.write(self._header())
                if self._size % self._frame and not error:
                    error = "Incomplete sample at end of recording."
            except OSError as exc:
                error = str(exc)
        if not self._size and getattr(self, "_retry", False):
            self._wave(self._path)
            return
        if error or not self._size:
            self.failed.emit(error or "No audio samples received.")
        else:
            self.stopped.emit(self._path)


class _WaveRecorder(QObject):
    """Thin wrapper over QMediaRecorder so the editor (and tests) only see start/stop + signals.
    `latency` (s, None until known): how long after the record request the first sound was captured,
    measured from the recorder's own duration: at a moment `now` (ms since the request) the file holds
    `duration` ms, so recording began at now - duration. The smallest estimate of the first 2 s is kept."""
    stopped = pyqtSignal(str)        # file written
    failed = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.latency = None
        self._clock = QElapsedTimer()
        self._rec = None
        self._session = None
        self._path = ""
        self._poll = None
        self._stopping = False

    def start(self, path: str):
        from PyQt6.QtMultimedia import QAudioInput, QMediaCaptureSession, QMediaFormat, QMediaRecorder
        from PyQt6.QtCore import QUrl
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
        try:
            self._rec.durationChanged.connect(self.note_duration)      # qint64: connects (unlike enums)
        except Exception:
            pass                                                        # _check polls it anyway
        # PyQt6 cannot connect QMediaRecorder's enum-typed signals (recorderStateChanged / errorOccurred:
        # "connect() failed ... unislot()"), so the state is polled instead.
        self._stopping = False
        if self._poll is None:
            self._poll = QTimer(self)
            self._poll.setInterval(50)
            self._poll.timeout.connect(self._check)
        self.latency = None
        self._clock.start()
        self._rec.record()
        self._poll.start()

    note_duration = MicRecorder.note_duration

    def stop(self):
        if self._rec is not None:
            self._stopping = True
            self._rec.stop()

    def _check(self):
        from PyQt6.QtMultimedia import QMediaRecorder
        rec = self._rec
        if rec is None:
            self._poll.stop()
            return
        self.note_duration(rec.duration())
        if rec.error() != QMediaRecorder.Error.NoError:
            self._poll.stop()
            self._rec = None
            self.failed.emit(rec.errorString() or "Recording failed")
            return
        if not self._stopping and self._clock.elapsed() > 2000 and rec.recorderState() == QMediaRecorder.RecorderState.StoppedState:
            self._poll.stop()
            self._rec = None
            self.failed.emit("Input stopped. Check the default microphone and Windows microphone privacy settings.")
            return
        if self._stopping and rec.recorderState() == QMediaRecorder.RecorderState.StoppedState:
            self._poll.stop()
            loc = rec.actualLocation().toLocalFile() or self._path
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
        self.last_latency = 0.0         # s the last take was moved later (mic start latency)
        self._lead = None               # countdown / pre-roll in progress: {"path", "lead", "pre", "cd"}
        self._clock = QElapsedTimer()
        self._timer = QTimer(self)
        self._timer.setInterval(30)
        self._timer.timeout.connect(self._tick)

    @property
    def recording(self) -> bool:
        return self.rec is not None

    @property
    def arming(self) -> bool:
        return self._lead is not None

    def _overlay(self, text: str):
        view = getattr(getattr(self.w, "program", None), "view", None)
        if view is not None and getattr(view, "overlay_text", None) != text:
            view.overlay_text = text
            view.update()

    def cancel(self):
        if self._lead is None:
            return
        self._lead = None
        self._timer.stop()
        self._overlay("")
        if self.w.playing or self.w._mixing:
            self.w.stop()
        self.w.s.set_playhead(self.start_t)
        self.stateChanged.emit(False, self.track_id)
        self.w.statusBar().showMessage("Voice-over cancelled.", 3000)

    def _tick(self):
        d = self._lead
        if d is None:
            return
        e = self._clock.elapsed() / 1000.0
        left = d["lead"] - e
        if d["pre"] > 0 and not d["playing"] and e >= d["lead"] - d["pre"]:
            d["playing"] = True                  # pre-roll: play from before the punch-in
            self.w.s.set_playhead(max(0.0, self.start_t - d["pre"]))
            if not (self.w.playing or self.w._mixing):
                self.w.toggle_play()
        if left > 0:
            self._overlay(str(math.ceil(left - 1e-6)) if left <= d["cd"] + 1e-6 else "")
            return
        self._timer.stop()
        self._lead = None
        self._overlay("")
        self._begin(d["path"])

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
        if self.arming:
            self.cancel()
            return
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
            self._failed("No microphone found. Check Windows Sound input settings.")
            return
        try:
            folder = self.folder()
            n = sum(f.lower().endswith(".wav") for f in os.listdir(folder)) + 1
        except OSError as exc:
            self._failed(str(exc))
            return
        path = os.path.join(folder, f"Voice-over {n:02d} {time.strftime('%H%M%S')}.wav")
        self.track_id = track_id
        if self.w.playing or self.w._mixing:
            self.w.stop()
        self.start_t = self.w.s.playhead
        cd, pre = settings_values()
        pre = min(pre, self.start_t)           # cannot play before the sequence start
        lead = max(cd, pre)
        if lead <= 0:
            self._begin(path)
            return
        self._lead = {"path": path, "lead": float(lead), "pre": float(pre), "cd": float(cd), "playing": False}
        self._clock.start()
        self._timer.start()
        self.stateChanged.emit(True, track_id)
        self.w.statusBar().showMessage(f"Voice-over on {tr.name}: recording starts in {lead} s "
                                       f"(click the mic again to cancel).")
        self._tick()

    def _begin(self, path: str):
        tr = self.w.s.project.track(self.track_id)
        self.rec = self.factory(self)
        self.rec.stopped.connect(self._finished)
        self.rec.failed.connect(self._failed)
        try:
            self.rec.start(path)
        except (OSError, RuntimeError, TypeError, ValueError) as exc:
            self._failed(str(exc))
            return
        if self.rec is None:  # device or file setup failed synchronously
            return
        if not (self.w.playing or self.w._mixing):
            self.w.s.set_playhead(self.start_t)
            self.w.toggle_play()            # play the cut while you talk (nothing to play on an empty timeline)
        self.stateChanged.emit(True, self.track_id)
        self.w.statusBar().showMessage(f"● Recording voice-over on {tr.name if tr else ''} — "
                                       f"click the mic again to stop.")

    def stop(self):
        if self._lead is not None:
            self.cancel()
            return
        if self.rec is None:
            return
        if self.w.playing or self.w._mixing:
            self.w.stop()
        self.rec.stop()

    def _failed(self, msg):
        self.rec = None
        if self.w.playing or self.w._mixing:
            self.w.stop()
        from PyQt6.QtWidgets import QToolTip
        view = self.w.program.view
        QToolTip.showText(view.mapToGlobal(view.rect().center()), "Voice-over failed: " + str(msg), view)
        self.stateChanged.emit(False, self.track_id)
        self.w.statusBar().showMessage(f"Voice-over failed: {msg}", 6000)

    def compensation(self, rec=None) -> float:
        """Seconds to move the take later: the setting, or (Auto) what the recorder measured (0 if nothing)."""
        ms = latency_setting()
        if ms != LATENCY_AUTO:
            return ms / 1000.0
        lat = getattr(rec, "latency", None)
        try:
            return max(0.0, min(LATENCY_MAX / 1000.0, float(lat))) if lat is not None else 0.0
        except (TypeError, ValueError):
            return 0.0

    def _finished(self, path):
        rec = self.rec or self.sender()
        self.rec = None
        self.last_latency = self.compensation(rec)
        self.stateChanged.emit(False, self.track_id)
        if not path or not os.path.exists(path) or os.path.getsize(path) < 100:
            self.w.statusBar().showMessage("Voice-over: nothing was recorded.", 5000)
            return
        s = self.w.s
        # a take recorded over an earlier voice-over clip (same track, starting under it) stacks with it;
        # earlier takes were moved later by their own latency, so a punch-in a little before one counts
        tol = 1e-3 + (self.last_latency + 0.1 if self.last_latency > 0 else 0.0)
        prev = next((c for c in s.project.clips if c.track_id == self.track_id and c.kind == "audio"
                     and c.start - tol <= self.start_t < c.end - 1e-3
                     and (c.takes or os.path.dirname(os.path.abspath(c.path)) == os.path.abspath(self.folder()))),
                    None)
        takes = (list(prev.takes) or [prev.path]) if prev is not None else []
        prev_end = prev.end if prev is not None else 0.0
        # the mic starts late: the first sound of the file was heard `last_latency` after the punch-in
        at = round(self.start_t + self.last_latency, 4)
        made = s.place_media(path, at, None, video=False, audio=True, atrack=self.track_id)
        if made and prev is not None:
            # the new take replaces the old one entirely: drop what is left of it (a shorter take
            # would otherwise leave the old take's tail behind as a separate clip)
            ids = {c.id for c in made}
            s.project.clips = [c for c in s.project.clips if c.id in ids or not (
                c.track_id == self.track_id and c.path == prev.path
                and c.start >= self.start_t - tol and c.end <= prev_end + 1e-3)]
        if made:
            for c in made:
                c.role = "dialogue"
                c.raw_voice = True
                if takes:
                    c.takes = takes + [path]
            s.select([c.id for c in made], linked=False)
            s.structure()
            lat = f" (latency {self.last_latency * 1000:.0f} ms compensated)" if self.last_latency > 0 else ""
            self.w.statusBar().showMessage(f"Voice-over added: {os.path.basename(path)}{lat}", 5000)
