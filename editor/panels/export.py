"""Xuất video (Export Media) + hàng đợi xuất chạy nền giống Media Encoder."""
from __future__ import annotations

import math
import os
import subprocess
import uuid
import time

import numpy as np
from PyQt6.QtCore import QThread, Qt, QUrl, pyqtSignal
from PyQt6.QtGui import QColor, QDesktopServices, QImage
from PyQt6.QtWidgets import (QDialog, QHBoxLayout, QLabel, QApplication, QHeaderView, QTreeWidget,
                             QTreeWidgetItem, QProgressBar, QPushButton, QScrollArea, QToolButton, QVBoxLayout,
                             QWidget)

from .. import export_settings as es
from ..export_layers import ExportLayers
from .. import queue_store as store
from ..output_verify import FullCheck, versions
from copy import deepcopy
from PyQt6.QtWidgets import QMessageBox
from .. import ffmpeg_utils as fu
from .. import tempfiles
from ..export_qc import QualityCheck
from ..model import Project, make_srt
from ..render import Renderer, image_view
from ..timecode import exact_rate


def loud_target(st: dict):
    """Loudness Normalization target in LUFS, or None. True (older settings) means −14 LUFS."""
    v = st.get("loudnorm")
    if v is True:
        return -14.0
    if isinstance(v, (int, float)) and not isinstance(v, bool):
        return float(v)
    return None


def _qimage(arr: np.ndarray) -> QImage:
    """A QImage holding its own copy of a BGRA array."""
    h, w = arr.shape[:2]
    img = QImage(w, h, QImage.Format.Format_RGB32)
    image_view(img)[:] = arr
    return img


class FramePlan:
    """How one output picture is made from the sequence (shared by export and the dialog's preview)."""

    def __init__(self, pr: Project, st: dict, W: int, H: int):
        if "caption_files" in st and pr.tracks_of("caption"):
            from copy import copy
            pr = copy(pr)
            pr.tracks = [copy(t) if t.kind == "caption" else t for t in pr.tracks]
            for tr in pr.tracks_of("caption"):
                tr.hidden = st["captions"] != "burn" or tr.id != st.get("caption_track")
        self.pr, self.W, self.H = pr, W, H
        from ..export_previews import Reader
        self.cache = Reader(pr,st,(W,H)) if st.get("preview_file") else None
        self.crop = tuple(st.get("crop") or (0, 0, 0, 0))
        self.mode = st.get("scaling", "fit")
        if self.mode == "match":
            self.mode = "fit"
        self.alpha_only = bool(st.get("alpha_only"))
        self.keep_alpha = st.get("format") == "mov_prores" and int(st.get("prores", 3)) == 4
        self.transparent = self.alpha_only or self.keep_alpha
        mrq = bool(st.get("mrq"))
        self.direct = es.direct(pr.width, pr.height, self.crop, W, H, self.mode) and not (
            mrq and (W < pr.width or H < pr.height))
        self.rw, self.rh, _ = es.render_size(pr.width, pr.height, self.crop, W, H, self.mode, mrq)
        fx = st.get("effects") or {}
        self.fx = fx
        self.reference = es.reference_track(fx)
        if self.reference is not None and self.reference not in {tr.id for tr in pr.tracks_of("video")}:
            raise ValueError("Choose a valid reference video track for source overlays.")
        self.lut = (fx.get("lut") or {}) if (fx.get("lut") or {}).get("on") else None
        self.overlays = any((fx.get(k) or {}).get("on") for k in ("image", "name", "timecode"))
        self.ctx = {"seq_name": pr.seq_name, "out_name": os.path.basename(st.get("out", "")), "clock": pr.clock,
                    "start": st.get("range", (0.0, 0.0))[0]}
        self.plain = self.direct and not (self.lut or self.overlays or self.transparent)

    def picture(self, rend: Renderer, t: float) -> np.ndarray:
        """The output picture at sequence time t (BGRA, W×H). The plain case returns the renderer's canvas."""
        pr, W, H = self.pr, self.W, self.H
        if self.cache and rend.export:
            cached = self.cache.read(t)
            if cached is not None:
                return cached
        if self.direct:
            img, arr = rend.render(pr, t, W, H, transparent=self.transparent)
        else:
            img, arr = rend.render(pr, t, self.rw, self.rh, transparent=self.transparent)
        if self.transparent:
            converted = img.convertToFormat(QImage.Format.Format_ARGB32)
            arr = image_view(converted).copy()
        if self.plain:
            self._keep = img      # arr views this image's pixels: it must outlive the call
            return arr
        # Overlay painting already copies pixels into its own QImage. Only
        # in-place filters need a private direct-render buffer before that.
        if self.direct:
            out = arr.copy() if self.lut or self.alpha_only or not self.overlays else arr
        else:
            out = es.compose(arr, pr.width, pr.height, self.crop, W, H, self.mode)
        if self.alpha_only:
            out[:, :, :3] = out[:, :, 3:4]
            out[:, :, 3] = 255
        elif self.lut:
            es.apply_lut(out, self.lut.get("path", ""), self.lut.get("intensity", 100) / 100)
        if self.overlays:
            # Direct output can still borrow img's pixels. Keep that owner alive
            # until the copy into the separate overlay image has completed.
            overlay = QImage(W, H, QImage.Format.Format_ARGB32 if self.keep_alpha else QImage.Format.Format_RGB32)
            view = image_view(overlay)
            view[:] = out
            if self.reference is not None:
                self.ctx["labels"] = es.source_labels(pr, rend, self.reference, t)
            es.draw_effects(overlay, self.fx, self.ctx, t)
            out = np.array(view)
            if not self.keep_alpha:
                out[:, :, 3] = 255
        return out


class EncoderFailure(RuntimeError):
    """Only failures at the encoder boundary qualify for a software retry."""


class ExportJob(QThread):
    progress = pyqtSignal(float, str)
    done = pyqtSignal(bool, str)

    def __init__(self, project_dict: dict, settings: dict):
        super().__init__()
        self.pd = deepcopy(project_dict)
        self.preview_report = ""
        self.st = deepcopy(settings)
        self.attempts = []
        self.timings = {}
        self.cancelled = False
        self._gpu_future = self._gpu_pool = None
        self._direct = False

    def take_gpu(self):
        if self._gpu_future is None:
            return None
        future, self._gpu_future = self._gpu_future, None
        return future.result()

    def cancel(self):
        self.cancelled = True

    def _opts(self, st: dict, video: bool) -> dict:
        o = {"video": video, "metadata": st.get("metadata") or {}}
        for k in ("rate", "profile", "level", "keyint", "channels", "bits", "prores"):
            if st.get(k) not in (None, "", 0):
                o[k] = st[k]
        if st.get("comments"):
            o["metadata"] = dict(o["metadata"], comment=st["comments"])
        return o

    def run(self):
        st = deepcopy(self.st)
        pr = Project.from_dict(deepcopy(self.pd))
        started = self.render_started = time.monotonic()
        work = tempfiles.make("export")
        final = st["out"]
        fmt = st["format"]
        a, b = st["range"]
        tmp = es.temp_output(final)
        pairs = [(tmp, final)]
        legacy = "captions" not in st          # Batch / older settings: captions drawn, .srt when asked
        captions = st.get("captions") or ("sidecar" if st.get("srt") else "none")
        try:
            sidecars = es.caption_plan(pr, st)
            if getattr(self,"sources",None) is not None:
                self.progress.emit(0.,"Verifying queued sources…")
                now=store.fingerprints(store.dependencies(pr,st),lambda:self.cancelled)
                changes=store.changes(self.sources,now)
                if changes:
                    self.changed_sources=True
                    raise ValueError("\n".join(changes))
            video = fmt in es.VIDEO_FORMATS and st.get("video", True) is not False
            audio = fmt in es.AUDIO_ONLY or (fmt != "gif" and st.get("audio", True))
            self.review_paths = {}
            if st.get("use_proxies"):
                from .media_links import review_sources
                if not video:
                    raise ValueError("Proxy review requires video.")
                self.review_paths, _ = review_sources(pr)
            if not video and not audio:
                raise RuntimeError("Nothing to export: turn on Export Video or Export Audio.")
            if video and (st.get("hdr") or st.get("bit_depth", 8) != 8):
                if (st.get("bit_depth") != 10 or fmt != "mp4_hevc" or not st.get("hw")
                        or (st.get("rate") and st["rate"][0] == "vbr2")):
                    raise ValueError("Main10 requires single-pass hardware HEVC.")
            if video and st.get("hw") and not fu.LINUX and not os.getenv("ASTROCUT_CPU_RUNNER"):
                from .. import gpu_export
                self._direct = gpu_export.request(st, pr)
                if (audio and self._direct and not st.get("use_proxies")
                        and not (st.get("rate") and st["rate"][0] == "vbr2")
                        and st.get("interp", "sampling") == "sampling"):
                    # Initialize both device and encoder while FFmpeg prepares the audio mix.
                    from concurrent.futures import ThreadPoolExecutor
                    self._gpu_pool = ThreadPoolExecutor(1)
                    rate = exact_rate(float(st.get("fps") or pr.rate))
                    self._gpu_future = self._gpu_pool.submit(gpu_export.Prepared, st, rate, self._opts(st, video))
            if video and not self._direct and st.get("bit_depth") == 10:
                raise ValueError("Main10 requires GPU Rendering.")
            wav = os.path.join(work, "mix.wav") if audio else ""
            if audio:
                if st.get("channels") == 6 and fmt == "mp3":
                    raise ValueError("MP3 supports mono or stereo only.")
                self.progress.emit(0.0, "Mixing audio…")
                r = fu.run(fu.build_audio_mix_command(pr, wav, work, start=a, end=b, loudnorm=loud_target(st), channels=st.get("channels", 2)))
                if r.returncode != 0:
                    raise RuntimeError("Audio mix error:\n" + r.stderr.decode("utf-8", "ignore")[-800:])
                if self.cancelled:
                    raise InterruptedError()
            self.timings["prepare"] = time.monotonic()-started
            opts = self._opts(st, video)
            if not video:
                self.progress.emit(0.5, "Encoding audio…")
                r = fu.run(fu.encode_command(fmt, 0, 0, pr.fps, tmp, wav, abitrate=st.get("abitrate", 320),
                                             arate=st.get("arate", 48000), opts=opts if "captions" in st else None))
                if r.returncode != 0:
                    raise RuntimeError(r.stderr.decode("utf-8", "ignore")[-800:])
            else:
                if not legacy and captions != "burn":
                    es.hide_captions(pr)
                for attempt in range(2):
                    if self.cancelled:
                        raise InterruptedError()
                    active = dict(st, hw="") if attempt else st
                    backend = active.get("hw") or {"mp4_h264":"libx264", "mp4_hevc":"libx265",
                                                   "mov_prores":"prores_ks"}.get(fmt, fmt)
                    row = dict(backend=backend, status="failed", previews=0, seconds=0.)
                    self.attempts.append(row)
                    before = time.monotonic()
                    try:
                        self._encode(pr, active, fmt, a, b, wav, tmp, work, deepcopy(opts))
                        row["status"] = "encoded"
                        break
                    except (EncoderFailure, BrokenPipeError) as ex:
                        if self.cancelled:
                            row["status"] = "cancelled"
                            raise InterruptedError() from ex
                        if not active.get("hw"):
                            raise
                        if not self._can_retry(active):
                            raise EncoderFailure(f"{backend} failed. Retry or choose Software Encoding.\n{ex}") from ex
                        self.progress.emit(0., f"{backend} failed. Retrying from the start in software…")
                        es.discard(tmp)
                        tmp = es.temp_output(final)
                        pairs[0] = (tmp, final)
                    except InterruptedError:
                        row["status"] = "cancelled"
                        raise
                    finally:
                        row["seconds"] = time.monotonic()-before
            finish_start = time.monotonic()
            for path, items in sidecars:
                temp = es.temp_output(path)
                pairs.append((temp, path))
                with open(temp, "x", encoding="utf-8") as f:
                    f.write(make_srt(items))
            if self.cancelled:
                raise InterruptedError()
            dests = es.finalize(pairs, bool(st.get("replace")), srt=store.sidecar(st))
            self.timings.update(finalize=time.monotonic()-finish_start, total=time.monotonic()-started)
            if self.preview_report:
                self.progress.emit(1., self.preview_report)
            self.done.emit(True, dests[0])
        except InterruptedError:
            self.done.emit(False, "Cancelled")
        except BrokenPipeError:
            self.done.emit(False, "FFmpeg stopped unexpectedly (check the encoder / disk).")
        except Exception as ex:
            self.done.emit(False, str(ex))
        finally:
            es.discard(*(p for p, _ in pairs))          # never the destination: it is only touched by finalize
            tempfiles.remove(work)
            if self._gpu_pool:
                self._gpu_pool.shutdown(wait=True)
                if self._gpu_future and self._gpu_future.exception() is None:
                    self.take_gpu().close()

    @staticmethod
    def _can_retry(st):
        codec = {"mp4_h264": "h264_", "mp4_hevc": "hevc_"}.get(st["format"])
        return (st.get("encoder_mode") == "auto" and codec and st.get("hw") in fu.HW_ENCODERS
                and st["hw"].startswith(codec) and st.get("bit_depth", 8) == 8
                and st.get("pix_fmt", "yuv420p") == "yuv420p"
                and (not st.get("rate") or st["rate"][0] != "vbr2"))

    def encoder_summary(self):
        if not self.attempts:
            return ""
        def summary(r):
            detail = " · D3D11" if r.get("pipeline") == "D3D11" else ""
            if r.get("pipeline") == "OpenGL":
                detail = " · OpenGL"
            if r.get("gpu_fallback"):
                detail = " · Standard rendering (" + r["gpu_fallback"] + ")"
            return (f"{r['backend']} ({r['status']}, {r['seconds']:.2f}s, "
                    f"{r['previews']} previews){detail}")
        return " · " + " → ".join(map(summary, self.attempts))

    def _encode(self, pr, st, fmt, a, b, wav, tmp, work, opts):
        W, H = st["size"]
        fps = exact_rate(float(st.get("fps") or pr.rate))  # Frame Rate: the sequence's (exact) or another one
        seq_fps = pr.clock.fps
        interp = st.get("interp", "sampling")
        optical = interp == "optical" and abs(fps - seq_fps) > 1e-6 and fmt != "gif"
        in_fps = seq_fps if optical else fps
        vf = []
        if optical:
            vf.append(f"minterpolate=fps={fu.rate_arg(fps)}:mi_mode=mci")
        lim = (st.get("effects") or {}).get("limiter") or {}
        if lim.get("on"):
            vf.append(es.limiter_filter(lim))
        from ..video_format import output
        filters, tags, order = output(pr,fmt,fps,st.get("hw"),H)
        vf.extend(filters)
        if vf:
            opts["vf"] = vf
        n = es.frame_count(a, b, in_fps)
        plan = FramePlan(pr, st, W, H)
        layers = ExportLayers(plan.pr)
        rate = st.get("rate")
        passes = [1, 2] if rate and rate[0] == "vbr2" and fmt in es.BITRATE_FORMATS else [0]
        log = os.path.join(work, "pass")
        pix = "bgra" if tags else fu.input_pix_fmt(fmt)
        opts["input_pixels"] = pix
        if wav and not optical:
            opts["bounded_mix"] = True
        for k, p in enumerate(passes):
            o = dict(opts, **({"pass": (p, log)} if p else {}))
            cmd = fu.encode_command(fmt, W, H, in_fps, tmp, wav, crf=st.get("crf", 19), preset=st.get("preset", "medium"),
                                    hw=st.get("hw") or "", abitrate=st.get("abitrate", 320),
                                    arate=st.get("arate", 48000), opts=o)
            if tags:
                cmd[-1:-1] = tags
            if p != 1 and fmt in ("mp4_h264", "mp4_hevc", "mov_prores"):
                tc = st.get("start_tc") or ""
                if not tc and fps == pr.clock.fps and (pr.clock.start or pr.clock.drop or a > 0):
                    tc = pr.clock.label(pr.clock.start + pr.clock.frame(a))
                if tc:
                    cmd[-1:-1] = ["-timecode", tc]
            err_path = os.path.join(work, f"encoder_log{k}.txt")
            if not p and st.get("hw") and not fu.LINUX and not os.getenv("ASTROCUT_CPU_RUNNER"):
                from .. import gpu_export
                if self._direct:
                    row = self.attempts[-1]
                    if gpu_export.eligible(st, plan, vf, tags, order):
                        try:
                            times = es.seq_frame_times(a, b, in_fps, seq_fps, interp)
                            row["gpu_seconds"] = gpu_export.encode(
                                self, plan, layers, times, n, (W, H), fps, cmd, work, err_path)
                            row["pipeline"] = "D3D11"
                            break
                        except InterruptedError:
                            raise
                        except Exception as exc:
                            # Never splice two render paths. The ordinary encoder
                            # truncates only this job's unpublished temporary file.
                            row["gpu_fallback"] = str(exc)[:180] or type(exc).__name__
                            if self.cancelled:
                                raise InterruptedError() from exc
                            if st.get("bit_depth") == 10:
                                raise ValueError(f"Main10 export stopped. {exc}") from exc
                            if gpu_export.hdr_source(plan.pr, st):
                                raise ValueError(f"HDR conversion stopped. {exc}") from exc
                            self.progress.emit(0., "Restarting with standard rendering…")
                    else:
                        if st.get("bit_depth") == 10:
                            raise ValueError("Incompatible Main10 settings. Use direct frame sampling without output filters.")
                        if gpu_export.hdr_source(plan.pr, st):
                            raise ValueError("Incompatible HDR conversion settings.")
                        row["gpu_fallback"] = "Incompatible export settings"
            errf = open(err_path, "wb")     # a file, not a pipe: an encoder that prints a lot can never block
            # a pipe holding a few frames: the encoder works while the next frame is drawn
            proc = fu.popen_in(cmd, max(16 << 20, W * H * 4 * 3), stderr=errf, stdout=subprocess.DEVNULL,
                               cwd=work)
            rend = Renderer(export=True)
            if fu.LINUX:
                rend.egl_mode = st.get("gpu_mode", "auto")
            rend.review_paths = self.review_paths
            rend.export_layers = layers
            t_start = time.time()
            label = f"Pass {k + 1} of {len(passes)} • " if len(passes) > 1 else ""
            try:
                times = es.seq_frame_times(a, b, in_fps, seq_fps, "sampling" if optical else interp)
                for i, (t0, t1, w) in enumerate(times):
                    if self.cancelled:
                        raise InterruptedError()
                    arr = plan.picture(rend, t0)
                    if fu.LINUX and rend.stats.get("egl"):
                        self.attempts[-1]["pipeline"] = "OpenGL"
                    if fu.LINUX and rend.egl_failed:
                        self.attempts[-1]["gpu_fallback"] = rend.egl_failed
                    if w > 1e-3:
                        first = np.array(arr)
                        arr = es.frame_blend(first, plan.picture(rend, t1), w)
                    if order:
                        arr = arr.copy()
                        later = plan.picture(rend,t0+.5/fps)
                        second = 1 if order=="tff" else 0
                        arr[second::2] = later[second::2]
                    proc.stdin.write(fu.frame_bytes(arr, pix))
                    if i % 5 == 0:
                        el = time.time() - t_start
                        eta = el / (i + 1) * (n - i - 1)
                        self.progress.emit((k + (i + 1) / n) / len(passes),
                                           f"{label}Frame {i + 1}/{n} • about {int(eta // 60)}:{int(eta % 60):02d}")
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
                if any(reason in err.lower() for reason in ("no space left", "permission denied", "disk full")):
                    raise RuntimeError("Output error:\n" + err[-1000:])
                raise EncoderFailure("FFmpeg error:\n" + err[-1000:])
        if "-c:v" in cmd:
            from datetime import datetime, timezone
            fu.last_video_encoder = (cmd[cmd.index("-c:v")+1], datetime.now(timezone.utc).isoformat(timespec="seconds"))
        if plan.cache:
            self.preview_report = plan.cache.summary()
            if self.attempts:
                self.attempts[-1]["previews"] = plan.cache.used


QC_COLORS = {"Pass": "#70cf97", "Warn": "#ffc361", "Fail": "#ff8585"}
QC_LABELS = {"Pass": "QC Passed", "Warn": "QC Warning", "Fail": "QC Failed"}


class QCReport(QDialog):
    def __init__(self, path, rows, result, parent):
        super().__init__(parent)
        self.setWindowTitle("Export Quality Report")
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.resize(720, 470)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(16, 14, 16, 14)
        heading = QLabel(QC_LABELS[result])
        heading.setStyleSheet(f"color:{QC_COLORS[result]};font-size:16px;font-weight:bold")
        layout.addWidget(heading)
        layout.addWidget(QLabel("Measured from the encoded file • Preflight estimates are separate"))
        label = QLabel(path)
        label.setTextFormat(Qt.TextFormat.PlainText)
        label.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        label.setWordWrap(True)
        layout.addWidget(label)
        table = QTreeWidget()
        columns = ["Check", "Expected", "Measured", "Result"]
        table.setHeaderLabels(columns)
        table.setRootIsDecorated(False)
        table.setAlternatingRowColors(True)
        header = table.header()
        header.setStretchLastSection(False)
        header.setSectionResizeMode(QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        report = [QC_LABELS[result], path, "\t".join(columns)]
        for row in rows:
            item = QTreeWidgetItem(table, row)
            item.setForeground(3, QColor(QC_COLORS[row[3]]))
            item.setToolTip(2, row[2])
            report.append("\t".join(row))
        layout.addWidget(table)
        if result == "Fail":
            details = QLabel("\n".join(r[2] for r in rows if r[0] in ("File inspection", "Audio analysis")))
            details.setTextFormat(Qt.TextFormat.PlainText)
            details.setWordWrap(True)
            if details.text():
                layout.addWidget(details)
        actions = QHBoxLayout()
        layout.addLayout(actions)
        copy = QPushButton("Copy Report")
        copy.clicked.connect(lambda: QApplication.clipboard().setText("\n".join(report)))
        actions.addWidget(copy)
        actions.addStretch()
        for name, target in [("Open File", path), ("Open Folder", os.path.dirname(path))]:
            button = QPushButton(name)
            button.setEnabled(os.path.exists(target))
            button.clicked.connect(lambda _, p=target: QDesktopServices.openUrl(QUrl.fromLocalFile(p)))
            actions.addWidget(button)
        close = QPushButton("Close")
        close.clicked.connect(self.accept)
        close.setDefault(True)
        actions.addWidget(close)


class QCControls(QWidget):
    """Per-output actions. The queue serializes analysis with the next encode."""
    def __init__(self, queue, settings):
        super().__init__()
        self.queue = queue
        self.settings = settings.copy()
        self.path = os.path.abspath(settings["out"])
        self.settings["out"] = self.path
        self.worker = self.dialog = None
        container = QVBoxLayout(self)
        container.setContentsMargins(0, 0, 0, 0)
        layout = QHBoxLayout()
        container.addLayout(layout)
        self.report = QPushButton()
        self.report.setToolTip("View Export Quality Report")
        self.report.clicked.connect(self.show_report)
        self.report.hide()
        layout.addWidget(self.report)
        self.note = QLabel()
        self.note.setWordWrap(True)
        layout.addWidget(self.note, 1)
        self.run_button = QPushButton("Run QC")
        self.run_button.clicked.connect(self.toggle)
        layout.addWidget(self.run_button)
        folder = QPushButton("Open Folder")
        folder.clicked.connect(lambda: QDesktopServices.openUrl(QUrl.fromLocalFile(os.path.dirname(self.path))))
        layout.addWidget(folder)
        self.full = QPushButton("Verify Full Output")
        self.full.clicked.connect(self.verify)
        self.history = QPushButton("QC History")
        self.history.clicked.connect(self.show_history)
        self.history.setEnabled(False)
        more = QHBoxLayout()
        more.addWidget(self.full)
        more.addWidget(self.history)
        more.addStretch()
        container.addLayout(more)
        from PyQt6.QtCore import QTimer
        self.watch = QTimer(self)
        self.watch.setInterval(1500)
        self.watch.timeout.connect(self.invalidate)

    def invalidate(self):
        if self.job.quick_versions and self.job.quick_versions != versions(self.settings):
            self.report.hide()
            self.job.report_rows = []
            self.job.quick_versions = None
            self.note.setText("Output changed. Run QC again.")
            if self.dialog:
                self.dialog.close()
            self.watch.stop()

    def show_history(self):
        from .verification import VerificationHistory
        dialog = VerificationHistory(self.job, self)
        dialog.exec()
        dialog.deleteLater()

    def verify(self):
        if self.worker:
            if isinstance(self.worker, FullCheck):
                self.worker.cancel()
                if self.worker in self.queue.pending:
                    self.queue.pending.remove(self.worker)
                    self.finish_full([])
            return
        job = self.job
        baseline = next((r["files"] for r in reversed(job.verify_runs) if r["status"] == "Pass"), None)
        self.worker = FullCheck(self.settings, job.pd, job.job_id, baseline)
        job.verify_runs.append(deepcopy(self.worker.report))  # interruption leaves Incomplete
        self.queue.persist()
        self.run_button.setEnabled(False)
        self.full.setText("Cancel Verification")
        self.note.setText("Verification queued")
        self.worker.progress.connect(self.note.setText)
        self.worker.completed.connect(self.finish_full)
        self.queue.enqueue(self.worker)

    def finish_full(self, rows):
        result = self.worker.report
        self.job.verify_runs[-1] = result
        if result["status"] == "Fail":
            self.job.report_rows = []
            self.report.hide()
            self.watch.stop()
        self.worker = None
        self.full.setText("Verify Full Output")
        self.history.setEnabled(True)
        self.run_button.setEnabled(True)
        self.invalidate()
        self.note.setText("Verification recorded · See QC History" if result["status"] == "Pass"
                          else "Verification · " + result["status"])
        self.queue.persist()

    def toggle(self):
        if self.worker:
            self.worker.cancel()
            if self.worker in self.queue.pending:
                self.queue.pending.remove(self.worker)
                self.complete([])
            return
        self.start()

    def start(self, automatic=False):
        if self.dialog:
            self.dialog.close()
            self.dialog = None
        self.report.hide()
        self.full.setEnabled(False)
        self.watch.stop()
        self.job.quick_versions = versions(self.settings)
        self.note.setText("QC queued")
        self.run_button.setText("Stop QC")
        self.job.state = "Checking"
        self.job.report_rows = []
        self.job.stamp = store.version(self.path)
        self.queue.persist()
        self.worker = QualityCheck(self.settings)
        self.worker.progress.connect(self.note.setText)
        self.worker.completed.connect(self.complete)
        self.queue.enqueue(self.worker, automatic)

    def complete(self, rows):
        self.full.setEnabled(True)
        valid = self.job.stamp == store.version(self.path) and self.job.quick_versions == versions(self.settings)
        if not valid:
            rows = []
        self.job.state = "Done"
        self.job.report_rows = rows
        self.queue.persist()
        self.rows = rows
        self.worker = None
        self.note.setText("Output changed or missing" if not valid else "" if rows else "QC cancelled")
        self.run_button.setText("Recheck" if rows else "Run QC")
        if rows:
            self.result = max((r[3] for r in rows), key=("Pass", "Warn", "Fail").index)
            self.watch.start()
            label = QC_LABELS[self.result] + " · Quick"
            self.report.setText(label)
            self.report.setStyleSheet(f"color:{QC_COLORS[self.result]}")
            self.report.show()
            self.queue.status.emit(f"{label}: {os.path.basename(self.path)}")

    def show_report(self):
        if store.version(self.path) != self.job.stamp or self.job.quick_versions != versions(self.settings):
            self.report.hide()
            self.note.setText("Output changed. Run QC again.")
            return
        if not self.dialog:
            self.dialog = QCReport(self.path, self.rows, self.result, self.queue)
            self.dialog.finished.connect(self.clear_dialog)
        self.dialog.show()
        self.dialog.raise_()
        self.dialog.activateWindow()

    def clear_dialog(self):
        self.dialog = None


class SourceScan(QThread):
    def __init__(self,paths):
        super().__init__()
        self.paths = paths
        self.result = None

    def run(self):
        try:
            self.result = store.fingerprints(self.paths,self.isInterruptionRequested)
        except InterruptedError:
            pass


class ExportQueue(QScrollArea):
    """Hàng đợi xuất (giống Adobe Media Encoder): chạy nền, xem tiến độ, hủy."""
    status = pyqtSignal(str)
    exported = pyqtSignal(dict)       # a finished output (settings["out"] = the file really written)

    def __init__(self, path=None):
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
        self.pending = []
        self.active = None
        self.path = path
        self.pause = QPushButton("Pause Queue")
        self.pause.setCheckable(True)
        self.pause.setToolTip("Finish the current task, then hold pending jobs.")
        self.pause.toggled.connect(self._pause)
        self.v.insertWidget(0,self.pause)
        self.loading = True
        if path:
            try:
                rejected=[]
                for project,st,entry in store.load(path,rejected):
                    self.add(project,st,restored=entry)
                if rejected:
                    import shutil,uuid
                    backup=path.with_name(path.name+"."+uuid.uuid4().hex+".bak")
                    shutil.copyfile(path,backup)
                    self.v.insertWidget(0,QLabel(f"Skipped damaged jobs {rejected}. Original saved in {backup.name}."))
            except Exception:
                self.path = None
                warning = QLabel("Saved queue is unreadable. Original preserved. New jobs are session only.")
                warning.setWordWrap(True)
                self.v.insertWidget(0,warning)
        self.loading = False

    def persist(self):
        if self.path and not self.loading:
            try:
                store.save(self.path,self.jobs)
            except (OSError,TypeError,ValueError):
                self.status.emit("Could not save the export queue.")

    def reserved(self, exclude=None):
        paths = set()
        for j in self.jobs:
            if j is exclude:
                continue
            paths.add(os.path.abspath(j.st["out"]).casefold())
            for path in es.sidecars(j.st["out"], store.sidecar(j.st)):
                paths.add(os.path.abspath(path).casefold())
        return paths

    def retry(self, job):
        settings=deepcopy(job.st)
        settings.pop("replace",None)
        settings["out"]=es.next_free(settings["out"],store.sidecar(settings),self.reserved(job))
        self.add(Project.from_dict(job.pd),settings)

    def move(self,job,delta):
        if job not in self.pending:
            return
        waiting=[j for j in self.pending if isinstance(j,ExportJob)]
        index=waiting.index(job)+delta
        if not 0<=index<len(waiting):
            return
        other=waiting[index]
        for items in (self.pending,self.jobs):
            a,b=items.index(job),items.index(other)
            items[a],items[b]=other,job
        for j in self.jobs:
            self.v.removeWidget(j.row)
            self.v.insertWidget(self.v.count()-1,j.row)
        self.persist()

    def scan(self,project,settings):
        from PyQt6.QtWidgets import QProgressDialog
        paths=store.dependencies(project,settings)
        if not paths:
            return {}
        worker=SourceScan(paths)
        progress=QProgressDialog("Verifying source files…","Cancel",0,0,self)
        progress.setWindowTitle("Export Queue")
        worker.finished.connect(progress.accept)
        worker.start()
        if not progress.exec():
            worker.requestInterruption()
            worker.wait()
            progress.deleteLater()
            return None
        worker.wait()
        progress.deleteLater()
        return worker.result

    def review(self,job):
        try:
            project=Project.from_dict(job.pd)
            issues,out=store.review(project,job.st,self.reserved(job))
        except Exception:
            job.info.setText("Invalid project or export settings.")
            return
        scanned=self.scan(project,job.st)
        if scanned is None:
            return
        lines=store.changes(job.sources,scanned)
        if issues or any(val in ("Missing","Unverified") for val in scanned.values()):
            job.info.setText("\n".join(issues+lines))
            return
        if lines:
            job.info.setText("\n".join(lines))
            if QMessageBox.question(self,"Review Changes","\n".join(lines)+
                    "\nCreate a new snapshot using these files?",defaultButton=QMessageBox.StandardButton.No
                    ) != QMessageBox.StandardButton.Yes:
                return
        out_list = "\n".join([out, *es.sidecars(out, store.sidecar(job.st))])
        if QMessageBox.question(self,"Review Export",
                f"Restart from the beginning? Existing files will be kept.\n{project.seq_name}\n{out_list}") != QMessageBox.StandardButton.Yes:
            return
        settings=deepcopy(job.st)
        settings["out"]=out
        settings.pop("replace",None)
        job.retire("Requeued",save=False)
        self.add(project,settings,verified=scanned)

    def add(self, project: Project, settings: dict, finished_out: str = "", *, restored=None, verified=None, completed=None):
        """Queue an export. finished_out: an export already written (the dialog's Export button): the row
        only shows it and runs Quality Check."""
        settings=deepcopy(settings)
        settings["out"]=os.path.abspath(settings["out"])
        if not restored and not finished_out and verified is None and self.path:
            project=Project.from_dict(project.to_dict())
            verified=self.scan(project,settings)
            if verified is None:
                return
        self.empty.hide()
        row = QWidget()
        row.setObjectName("QueueRow")
        row.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        row.setStyleSheet("#QueueRow { background:#2a2a2a; border-radius:4px; } QWidget { background: transparent; }")
        rl = QVBoxLayout(row)
        rl.setContentsMargins(10, 8, 10, 8)
        top = QHBoxLayout()
        label = "Proxy Review · " if settings.get("use_proxies") else ""
        if restored and "caption_files" not in settings and len(project.tracks_of("caption")) > 1:
            label += "Legacy · visible captions combined · "
        name = QLabel(f"<b>{label}{os.path.basename(settings['out'])}</b>")
        top.addWidget(name, 1)
        cancel = QToolButton()
        cancel.setText("✕")
        cancel.setToolTip("Cancel")
        retry = QPushButton("Retry")
        retry.hide()
        top.addWidget(retry)
        top.addWidget(cancel)
        rl.addLayout(top)
        bar = QProgressBar()
        bar.setRange(0, 1000)
        rl.addWidget(bar)
        info = QLabel("Waiting…")
        info.setObjectName("Dim")
        info.setWordWrap(True)
        rl.addWidget(info)
        qc = QCControls(self, settings)
        qc.hide()
        rl.addWidget(qc)
        self.v.insertWidget(self.v.count() - 1, row)
        job = ExportJob(deepcopy(project.to_dict()), settings)
        if completed is not None:
            job.attempts = deepcopy(completed.attempts)
            job.timings = dict(completed.timings)
            job.preview_report = completed.preview_report
        elif restored:
            job.attempts = restored.get("attempts", [])
            job.timings = restored.get("timings", {})
        job.state = "Waiting"
        job.stamp = None
        job.report_rows = []
        job.sources = restored.get("sources") if restored else verified
        job.row,job.info,job.qc = row,info,qc
        qc.job = job
        job.job_id = (restored or {}).get("job_id") or uuid.uuid4().hex
        job.verify_runs = (restored or {}).get("verify_runs", [])
        job.quick_versions = (restored or {}).get("quick_versions")
        qc.history.setEnabled(bool(job.verify_runs))
        tools = QWidget()
        actions = QHBoxLayout(tools)
        actions.setContentsMargins(0,0,0,0)
        rl.addWidget(tools)
        job.tools = tools

        def retire(state,save=True):
            if job in self.pending:
                self.pending.remove(job)
            job.state = state
            info.setText(state)
            tools.hide()
            cancel.setEnabled(False)
            if save:
                self.persist()

        job.retire = retire
        buttons = [("Skip",lambda:retire("Skipped"))]
        if restored:
            buttons.insert(0,("Review and Restart",lambda:self.review(job)))
        else:
            buttons.extend([("Duplicate",lambda:self.retry(job)),("Move Up",lambda:self.move(job,-1)),
                            ("Move Down",lambda:self.move(job,1))])
        for title,action in buttons:
            button=QPushButton(title)
            button.clicked.connect(action)
            actions.addWidget(button)
        job.progress.connect(lambda f, t: (bar.setValue(int(f * 1000)), info.setText(t)))

        def finished(ok, msg):
            tools.hide()
            cancel.setEnabled(False)
            job.state = "Done" if ok else "Cancelled" if job.cancelled else "Failed"
            if ok:
                if os.path.abspath(msg) != os.path.abspath(settings["out"]):
                    info_note = f" (saved as {os.path.basename(msg)}: the name was taken)"
                else:
                    info_note = ""
                settings["out"] = msg
                job.st["out"] = msg
                name.setText(f"<b>{label}{os.path.basename(msg)}</b>")
                qc.path = os.path.abspath(msg)
                qc.settings["out"] = qc.path
                bar.setValue(1000)
                info.setText("✔ Done" + info_note + job.encoder_summary() + (" · " + job.preview_report if job.preview_report else ""))
                qc.show()
                job.stamp=store.version(msg)
                self.exported.emit(dict(settings))
                if settings.get("qc", True) and not job.cancelled:
                    qc.start(automatic=True)
                self.status.emit(f"Export complete: {os.path.basename(msg)}")
            else:
                if getattr(job,"changed_sources",False):
                    job.state="Interrupted"
                    retry.setText("Review Changes")
                retry.show()
                info.setText("✖ " + msg)
                self.status.emit("Export cancelled" if job.cancelled else
                                 "Export failed: " + msg.splitlines()[0] if msg else "")

            self.persist()

        def stop():
            job.cancel()
            if job in self.pending:
                retire("Cancelled")
                retry.show()
                cancel.setEnabled(False)

        def restart():
            if getattr(job,"changed_sources",False):
                self.review(job)
                retry.setEnabled(job.state!="Requeued")
                return
            retry.setEnabled(False)
            self.retry(job)
        retry.clicked.connect(restart)
        job.done.connect(finished)
        cancel.clicked.connect(stop)
        self.jobs.append(job)
        if restored:
            cancel.setEnabled(False)
            job.state=restored["state"]
            tools.setVisible(job.state in ("Waiting","Interrupted","Failed"))
            info.setText(job.state + job.encoder_summary())
            if job.state=="Done":
                job.stamp=restored.get("stamp")
                bar.setValue(1000)
                qc.show()
                if job.stamp and store.version(qc.path)==job.stamp:
                    if job.quick_versions is None and not store.sidecar(settings):
                        job.quick_versions = [job.stamp]
                    if restored.get("report") and job.quick_versions == versions(settings):
                        qc.complete(restored["report"])
                else:
                    info.setText("Done · Output changed or missing")
            return
        if finished_out:
            finished(True, finished_out)
            return
        self.enqueue(job)
        if self.active is not job:
            self.persist()

    def enqueue(self, job, first=False):
        job.finished.connect(self._advance)
        if first:
            self.pending.insert(0, job)
        else:
            self.pending.append(job)
        if self.active is None:
            self._advance()

    def _pause(self,paused):
        self.pause.setText("Resume Queue" if paused else "Pause Queue")
        if not paused and self.active is None:
            self._advance()

    def _advance(self):
        self.active = self.pending.pop(0) if self.pending and not self.pause.isChecked() else None
        if self.active:
            if isinstance(self.active,ExportJob):
                self.active.state="Encoding"
                self.active.tools.hide()
                self.persist()
            self.active.start()

    def busy(self) -> bool:
        return self.active is not None

    def cancel_all(self):
        for job in self.pending:
            job.cancel()
            if isinstance(job, QualityCheck):
                job.completed.emit([])
            else:
                job.done.emit(False, "Cancelled")
        self.pending.clear()
        if self.active:
            self.active.cancel()
            self.active.wait(3000)


from .export_dialog import EncodingDialog, ExportDialog  # noqa: E402  (the dialog imports this module lazily)
