"""Xuất video (Export Media) + hàng đợi xuất chạy nền giống Media Encoder."""
from __future__ import annotations

import math
import os
import subprocess
import time

from PyQt6.QtCore import QThread, Qt, QUrl, pyqtSignal
from PyQt6.QtGui import QDesktopServices, QPixmap
from PyQt6.QtWidgets import (QCheckBox, QComboBox, QDialog, QFileDialog, QFormLayout, QHBoxLayout, QLabel,
                             QLineEdit, QProgressBar, QPushButton, QScrollArea, QToolButton, QVBoxLayout, QWidget)

from .. import ffmpeg_utils as fu
from .. import tempfiles, theme
from ..model import Project, make_srt
from ..render import Renderer
from ..timeline import fmt_tc

def _rate_text(r: float) -> str:
    return f"{r:.3f}".rstrip("0").rstrip(".") if abs(r - round(r)) > 1e-6 else f"{r:g}"


def _aspect(w: int, h: int) -> str:
    a, b = w, h
    while b:
        a, b = b, a % b
    return f"{w // a}:{h // a}" if a and w // a < 100 else f"{w / max(1, h):.2f}:1"


def _size_text(n: int) -> str:
    if n >= 1 << 30:
        return f"≈ {n / (1 << 30):.2f} GB"
    if n >= 1 << 20:
        return f"≈ {n / (1 << 20):.0f} MB"
    return f"≈ {max(1, n // 1024)} KB"


PRESETS = [
    ("Match Sequence", None),
    ("YouTube 1080p HD (1920×1080)", (1920, 1080)),
    ("YouTube 2160p 4K (3840×2160)", (3840, 2160)),
    ("YouTube 720p HD (1280×720)", (1280, 720)),
    ("Vertical – Shorts / TikTok (1080×1920)", (1080, 1920)),
    ("Square – Instagram (1080×1080)", (1080, 1080)),
]


class ExportJob(QThread):
    progress = pyqtSignal(float, str)
    done = pyqtSignal(bool, str)

    def __init__(self, project_dict: dict, settings: dict):
        super().__init__()
        self.pd = project_dict
        self.st = settings
        self.cancelled = False

    def cancel(self):
        self.cancelled = True

    def run(self):
        st = self.st
        pr = Project.from_dict(self.pd)
        work = tempfiles.make("export")
        out = st["out"]
        fmt = st["format"]
        a, b = st["range"]
        try:
            audio = fmt in ("mp3", "wav") or (fmt != "gif" and st.get("audio", True))
            wav = os.path.join(work, "mix.wav") if audio else ""
            if audio:
                self.progress.emit(0.0, "Mixing audio…")
                r = fu.run(fu.build_audio_mix_command(pr, wav, work, start=a, end=b,
                                                      loudnorm=-14.0 if st.get("loudnorm") else None))
                if r.returncode != 0:
                    raise RuntimeError("Audio mix error:\n" + r.stderr.decode("utf-8", "ignore")[-800:])
            if fmt in ("mp3", "wav"):
                self.progress.emit(0.5, "Encoding audio…")
                r = fu.run(fu.encode_command(fmt, 0, 0, pr.fps, out, wav, arate=st.get("arate", 48000)))
                if r.returncode != 0:
                    raise RuntimeError(r.stderr.decode("utf-8", "ignore")[-800:])
                self.done.emit(True, out)
                return
            W, H = st["size"]
            fps = float(st.get("fps") or pr.rate)        # Frame Rate: the sequence's (exact) or another one
            n = max(1, int(math.ceil((b - a) * fps - 1e-6)))
            cmd = fu.encode_command(fmt, W, H, fps, out, wav, crf=st["crf"], preset=st["preset"], hw=st["hw"] or "",
                                    abitrate=st.get("abitrate", 320), arate=st.get("arate", 48000))
            err_path = os.path.join(work, "encoder_log.txt")
            errf = open(err_path, "wb")     # a file, not a pipe: an encoder that prints a lot can never block
            pix = fu.input_pix_fmt(fmt)
            # a pipe holding a few frames: the encoder works while the next frame is drawn
            proc = fu.popen_in(cmd, max(16 << 20, W * H * 4 * 3), stderr=errf, stdout=subprocess.DEVNULL)
            rend = Renderer(export=True)
            t_start = time.time()
            try:
                for i in range(n):
                    if self.cancelled:
                        raise InterruptedError()
                    t = a + i / fps
                    _, arr = rend.render(pr, t, W, H)
                    proc.stdin.write(fu.frame_bytes(arr, pix))
                    if i % 5 == 0:
                        el = time.time() - t_start
                        eta = el / (i + 1) * (n - i - 1)
                        self.progress.emit((i + 1) / n, f"Frame {i + 1}/{n} • about {int(eta // 60)}:{int(eta % 60):02d}")
                proc.stdin.close()
                code = proc.wait()
            finally:
                rend.clear()
                if proc.poll() is None:
                    proc.kill()
                    proc.wait()
                try:
                    proc.stdin.close()      # cancelled / failed: drop the buffered frames (the encoder is gone)
                except OSError:
                    pass
                errf.close()
            if code != 0:
                with open(err_path, "rb") as f:
                    err = f.read().decode("utf-8", "ignore")
                raise RuntimeError("FFmpeg error:\n" + err[-1000:])
            if st.get("srt"):
                caps = sorted((c for c in pr.clips if pr.track(c.track_id) and pr.track(c.track_id).kind == "caption"),
                              key=lambda c: c.start)
                items = [(max(0.0, c.start - a), c.end - a, c.text) for c in caps if c.end > a and c.start < b]
                if items:
                    with open(os.path.splitext(out)[0] + ".srt", "w", encoding="utf-8") as f:
                        f.write(make_srt(items))
            self.done.emit(True, out)
        except InterruptedError:
            try:
                os.remove(out)
            except OSError:
                pass
            self.done.emit(False, "Cancelled")
        except BrokenPipeError:
            self.done.emit(False, "FFmpeg stopped unexpectedly (check the encoder / disk).")
        except Exception as ex:
            self.done.emit(False, str(ex))
        finally:
            tempfiles.remove(work)


class ExportDialog(QDialog):
    queued = pyqtSignal(dict)

    def __init__(self, project: Project, default_dir: str, base: str, preview: QPixmap | None, parent=None):
        super().__init__(parent)
        self.pr = project
        self.setWindowTitle("Export Settings")
        self.setMinimumWidth(900)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(16, 14, 16, 14)
        outer.setSpacing(12)
        h = QHBoxLayout()
        h.setSpacing(18)
        outer.addLayout(h, 1)

        # ---- left: output preview + summary
        prev_col = QVBoxLayout()
        prev_col.setSpacing(8)
        h.addLayout(prev_col, 5)
        tab = QLabel("Output")
        tab.setObjectName("PanelTitleLabel")
        prev_col.addWidget(tab, 0, Qt.AlignmentFlag.AlignLeft)
        prev = QLabel()
        prev.setAlignment(Qt.AlignmentFlag.AlignCenter)
        prev.setStyleSheet("background:#111111; border-radius:4px;")
        prev.setMinimumSize(380, 214)
        if preview is not None:
            prev.setPixmap(preview.scaled(420, 420, Qt.AspectRatioMode.KeepAspectRatio,
                                          Qt.TransformationMode.SmoothTransformation))
        prev_col.addWidget(prev)
        sum_title = QLabel("Summary")
        sum_title.setObjectName("SectionTitle")
        prev_col.addSpacing(4)
        prev_col.addWidget(sum_title)
        self.summary = QLabel("")
        self.summary.setObjectName("Dim")
        self.summary.setWordWrap(True)
        prev_col.addWidget(self.summary)
        prev_col.addStretch(1)

        # ---- right: settings
        left = QVBoxLayout()
        left.setSpacing(8)
        h.addLayout(left, 6)
        head = QLabel("Export Settings")
        head.setObjectName("SectionTitle")
        left.addWidget(head)
        f = QFormLayout()
        f.setLabelAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        f.setHorizontalSpacing(12)
        f.setVerticalSpacing(8)
        left.addLayout(f)
        self.fmt = QComboBox()
        for k, (name, ext) in fu.FORMATS.items():
            self.fmt.addItem(name, k)
        f.addRow("Format", self.fmt)
        self.preset = QComboBox()
        for name, size in PRESETS:
            self.preset.addItem(name, size)
        f.addRow("Preset", self.preset)
        row = QHBoxLayout()
        self.path = QLineEdit(os.path.join(default_dir, base + ".mp4"))
        b = QToolButton()
        b.setIcon(theme.icon("folder", 18, "#c0c0c0"))
        b.setToolTip("Choose where to save")
        b.setFixedSize(30, 28)
        b.clicked.connect(self._browse)
        row.addWidget(self.path)
        row.addWidget(b)
        f.addRow("Output Name", row)
        self.range = QComboBox()
        self.range.addItem("Entire Sequence", "all")
        if project.in_point >= 0 or project.out_point >= 0:
            self.range.addItem("Sequence In/Out", "io")
            self.range.setCurrentIndex(1)
        f.addRow("Source Range", self.range)
        self.quality = QComboBox()
        for name, crf in (("Maximum", 16), ("High – recommended for YouTube", 19), ("Medium", 23), ("Low", 28)):
            self.quality.addItem(name, crf)
        self.quality.setCurrentIndex(1)
        f.addRow("Quality", self.quality)
        self.speed = QComboBox()
        for name, pr_ in (("Fast", "veryfast"), ("Balanced", "medium"), ("Slow – best compression", "slow")):
            self.speed.addItem(name, pr_)
        self.speed.setCurrentIndex(1)
        f.addRow("Encoding Speed", self.speed)
        self.fps = QComboBox()
        self.fps.addItem(f"Match Sequence ({_rate_text(project.rate)} fps)", 0.0)
        for r in (23.976, 24.0, 25.0, 29.97, 30.0, 50.0, 59.94, 60.0):
            self.fps.addItem(f"{_rate_text(r)} fps", r)
        f.addRow("Frame Rate", self.fps)
        self.hw = QComboBox()
        self.hw.addItem("Software Encoding (CPU)", "")
        for enc in fu.available_encoders():      # only the ones that really work here
            if enc.startswith("h264_"):
                self.hw.addItem({"nvenc": "NVIDIA NVENC", "qsv": "Intel Quick Sync", "amf": "AMD AMF"}[enc.split("_")[1]]
                                + " (GPU)", enc)
        if self.hw.count() > 1:     # like Premiere: hardware encoding when the computer has it (about 2× faster)
            self.hw.setCurrentIndex(1)
        f.addRow("Hardware Encoding", self.hw)
        self.abitrate = QComboBox()
        for k in (128, 192, 256, 320):
            self.abitrate.addItem(f"AAC {k} kbps", k)
        self.abitrate.setCurrentIndex(3)
        f.addRow("Audio Bitrate", self.abitrate)
        self.arate = QComboBox()
        for k in (48000, 44100):
            self.arate.addItem(f"{k} Hz", k)
        sr = int(project.settings.get("sample_rate", 48000))
        self.arate.setCurrentIndex(max(0, self.arate.findData(sr)))
        f.addRow("Sample Rate", self.arate)
        self.audio = QCheckBox("Export Audio (off: video only, no sound track)")
        self.audio.setChecked(True)
        f.addRow("", self.audio)
        self.loud = QCheckBox("Normalize loudness to −14 LUFS (YouTube standard)")
        f.addRow("", self.loud)
        self.srt = QCheckBox("Export a sidecar .srt file (from the caption track)")
        self.srt.setChecked(True)
        f.addRow("", self.srt)
        left.addStretch(1)

        line = QWidget()
        line.setFixedHeight(1)
        line.setStyleSheet("background:#343434;")
        outer.addWidget(line)
        btns = QHBoxLayout()
        btns.addStretch(1)
        cancel = QPushButton("Cancel")
        cancel.setMinimumWidth(90)
        cancel.clicked.connect(self.reject)
        go = QPushButton("Export")
        go.setObjectName("Primary")
        go.setMinimumWidth(110)
        go.setDefault(True)
        go.clicked.connect(self._go)
        btns.addWidget(cancel)
        btns.addWidget(go)
        outer.addLayout(btns)
        for w in (self.fmt, self.preset, self.range, self.hw, self.quality, self.fps, self.abitrate, self.arate,
                  self.speed):
            w.currentIndexChanged.connect(self._update)
        self.audio.toggled.connect(self._update)
        self._update()

    def _size(self):
        size = self.preset.currentData()
        W, H = size if size else (self.pr.width, self.pr.height)
        return W // 2 * 2, H // 2 * 2

    def _range(self):
        d = self.pr.duration()
        if self.range.currentData() == "io":
            a = max(0.0, self.pr.in_point)
            b = self.pr.out_point if self.pr.out_point > a else d
            return a, min(b, d) if d > a else b
        return 0.0, d

    def _update(self):
        fmt = self.fmt.currentData()
        ext = fu.FORMATS[fmt][1]
        p = os.path.splitext(self.path.text())[0] + ext
        self.path.setText(p)
        video = fmt not in ("mp3", "wav")
        for w in (self.preset, self.quality, self.speed, self.fps):
            w.setEnabled(video)
        self.hw.setEnabled(fmt in ("mp4_h264", "mp4_hevc"))
        self.speed.setEnabled(video and not (self.hw.isEnabled() and self.hw.currentData()))
        self.audio.setEnabled(fmt in ("mp4_h264", "mp4_hevc", "mov_prores"))
        sound = fmt in ("mp3", "wav") or (self.audio.isEnabled() and self.audio.isChecked())
        self.abitrate.setEnabled(fmt in ("mp4_h264", "mp4_hevc") and sound)
        self.arate.setEnabled(sound)
        self.loud.setEnabled(sound)
        a, b = self._range()
        W, H = self._size()
        fps = self._fps()
        dur = max(0.0, b - a)
        hw = self.hw.currentData() if self.hw.isEnabled() else ""
        codec = {"mp4_h264": "H.264", "mp4_hevc": "H.265 (HEVC)", "mov_prores": "Apple ProRes 422 HQ",
                 "gif": "GIF"}.get(fmt, "")
        enc = (" — " + self.hw.currentText().replace(" (GPU)", "") + " hardware") if hw else (
            " — software" if fmt in ("mp4_h264", "mp4_hevc") else "")
        audio = {"mp3": "MP3 320 kbps", "wav": "Uncompressed PCM 16 bit", "mov_prores": "Uncompressed PCM 16 bit",
                 "gif": "none"}.get(fmt, f"AAC {self.abitrate.currentData()} kbps")
        size = fu.estimate_size(fmt, W, H, fps, dur, self.quality.currentData(),
                                self.abitrate.currentData() if sound else 0)
        lines = [f"Output: {os.path.basename(p)}"]
        if video:
            lines.append(f"Video: {W}×{H} ({_aspect(W, H)}), {_rate_text(fps)} fps, Progressive, {codec}{enc}"
                         + (f", quality {self.quality.currentText().split(' –')[0]}" if fmt != "gif" else ""))
        if not sound:
            audio = "none"
        lines.append(f"Audio: {audio}" + ("" if audio == "none" else f", {self.arate.currentData()} Hz, Stereo"))
        lines.append(f"Source: {self.range.currentText()}, duration {fmt_tc(dur, self.pr.fps)}")
        lines.append(f"Estimated File Size: {_size_text(size)}" + (" (depends on the picture)"
                                                                  if fmt in ("mp4_h264", "mp4_hevc", "gif") else ""))
        lines.append("You can keep editing while exporting.")
        self.summary.setText("\n".join(lines))
        self.estimated = size

    def _fps(self) -> float:
        return float(self.fps.currentData() or self.pr.rate)

    def _browse(self):
        fmt = self.fmt.currentData()
        ext = fu.FORMATS[fmt][1]
        p, _ = QFileDialog.getSaveFileName(self, "Save As", self.path.text(), f"*{ext}")
        if p:
            if not p.lower().endswith(ext):
                p += ext
            self.path.setText(p)

    def _go(self):
        out = self.path.text().strip()
        if not out:
            return
        os.makedirs(os.path.dirname(os.path.abspath(out)) or ".", exist_ok=True)
        fmt = self.fmt.currentData()
        hw = self.hw.currentData() if fmt in ("mp4_h264", "mp4_hevc") else ""
        if hw and fmt == "mp4_hevc":
            hw = hw.replace("h264", "hevc")
        elif hw and fmt == "mp4_h264":
            hw = hw.replace("hevc", "h264")
        a, b = self._range()
        if b - a <= 0:
            return
        self.queued.emit({"out": out, "format": fmt, "size": self._size(), "crf": self.quality.currentData(),
                          "preset": self.speed.currentData(), "hw": hw, "range": (a, b),
                          "loudnorm": self.loud.isChecked(), "srt": self.srt.isChecked(), "fps": self._fps(),
                          "abitrate": self.abitrate.currentData(), "arate": self.arate.currentData(),
                          "audio": fmt in ("mp3", "wav") or (self.audio.isEnabled() and self.audio.isChecked())})
        self.accept()


class ExportQueue(QScrollArea):
    """Hàng đợi xuất (giống Adobe Media Encoder): chạy nền, xem tiến độ, hủy."""
    status = pyqtSignal(str)

    def __init__(self):
        super().__init__()
        self.setWidgetResizable(True)
        self.body = QWidget()
        self.v = QVBoxLayout(self.body)
        self.v.setContentsMargins(6, 6, 6, 6)
        self.empty = QLabel("No exports yet.\nPress Ctrl+M to export media.")
        self.empty.setObjectName("Dim")
        self.empty.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.v.addWidget(self.empty)
        self.v.addStretch(1)
        self.setWidget(self.body)
        self.jobs: list[ExportJob] = []
        self.pending: list[tuple] = []

    def add(self, project: Project, settings: dict):
        self.empty.hide()
        row = QWidget()
        row.setObjectName("QueueRow")
        row.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        row.setStyleSheet("#QueueRow { background:#2a2a2a; border-radius:4px; } QWidget { background: transparent; }")
        rl = QVBoxLayout(row)
        rl.setContentsMargins(10, 8, 10, 8)
        top = QHBoxLayout()
        name = QLabel(f"<b>{os.path.basename(settings['out'])}</b>")
        top.addWidget(name, 1)
        cancel = QToolButton()
        cancel.setText("✕")
        cancel.setToolTip("Cancel")
        top.addWidget(cancel)
        rl.addLayout(top)
        bar = QProgressBar()
        bar.setRange(0, 1000)
        rl.addWidget(bar)
        info = QLabel("Waiting…")
        info.setObjectName("Dim")
        info.setWordWrap(True)
        rl.addWidget(info)
        openb = QPushButton("Open Folder")
        openb.hide()
        openb.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.dirname(settings["out"]))))
        rl.addWidget(openb)
        self.v.insertWidget(self.v.count() - 1, row)
        job = ExportJob(project.to_dict(), settings)
        job.progress.connect(lambda f, t: (bar.setValue(int(f * 1000)), info.setText(t)))

        def finished(ok, msg):
            cancel.setEnabled(False)
            if ok:
                bar.setValue(1000)
                info.setText("✔ Done")
                openb.show()
                self.status.emit(f"Export complete: {os.path.basename(msg)}")
            else:
                info.setText("✖ " + msg)
                self.status.emit("Export failed: " + msg.splitlines()[0] if msg else "")
            self._next()
        job.done.connect(finished)
        cancel.clicked.connect(job.cancel)
        self.jobs.append(job)
        self.pending.append(job)
        if not any(j.isRunning() for j in self.jobs):
            self._next()

    def _next(self):
        while self.pending:
            job = self.pending.pop(0)
            if not job.cancelled:
                job.start()
                return

    def busy(self) -> bool:
        return any(j.isRunning() for j in self.jobs)

    def cancel_all(self):
        for j in self.jobs:
            j.cancel()
        for j in self.jobs:
            j.wait(3000)
