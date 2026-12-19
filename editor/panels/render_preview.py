"""Sequence menu preview commands and modal render progress."""
import sqlite3

from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (QDialog, QHBoxLayout, QLabel, QMessageBox, QProgressBar,
                             QPushButton, QToolButton, QVBoxLayout)

from ..preview import PreviewJob, size


def elapsed_text(seconds):
    s = round(seconds)
    return f"{s // 3600:02d}:{s // 60 % 60:02d}:{s % 60:02d}"


class RenderDialog(QDialog):
    def __init__(self, parent, job):
        super().__init__(parent)
        self.setWindowTitle("Rendering")
        self.setWindowModality(Qt.WindowModality.ApplicationModal)
        self.job = job
        self.setFixedWidth(460)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20, 18, 20, 15)
        layout.setSpacing(10)
        row = QHBoxLayout()
        self.title, self.percent = QLabel(), QLabel()
        row.addWidget(self.title)
        row.addStretch()
        row.addWidget(self.percent)
        layout.addLayout(row)
        self.bar = QProgressBar()
        self.bar.setRange(0, job.total)
        self.bar.setTextVisible(False)
        self.bar.setFixedHeight(9)
        self.bar.setStyleSheet("QProgressBar{background:#151515;border:0}QProgressBar::chunk{background:#418ff2}")
        layout.addWidget(self.bar)
        row = QHBoxLayout()
        self.frames, self.eta = QLabel(), QLabel()
        row.addWidget(self.frames)
        row.addStretch()
        row.addWidget(self.eta)
        layout.addLayout(row)
        row = QHBoxLayout()
        self.expand = QToolButton()
        self.expand.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextBesideIcon)
        self.expand.setText("Render Details")
        self.expand.setCheckable(True)
        self.expand.toggled.connect(self.toggle_details)
        self.cancel = QPushButton("Cancel")
        self.cancel.clicked.connect(self.reject)
        row.addWidget(self.expand)
        row.addStretch()
        row.addWidget(self.cancel)
        layout.addLayout(row)
        self.details = QLabel()
        self.details.setWordWrap(True)
        self.details.setTextFormat(Qt.TextFormat.PlainText)
        layout.addWidget(self.details)
        self.toggle_details(False)
        self.update_progress(1, 0, 0)
        job.progress.connect(self.update_progress)
        job.finished.connect(self.accept)

    def toggle_details(self, show):
        self.expand.setArrowType(Qt.ArrowType.DownArrow if show else Qt.ArrowType.RightArrow)
        self.details.setVisible(show)
        self.adjustSize()

    def update_progress(self, part, done, elapsed):
        job = self.job
        total = job.total
        self.bar.setValue(done)
        self.title.setText(f"Rendering {part} of {len(job.runs)} Video Previews")
        self.percent.setText(f"{100 * done / total:.2f}%")
        self.frames.setText(f"Rendering frame {done} of {total}")
        eta = elapsed_text((total - done) * elapsed / done) if done else "Calculating…"
        self.eta.setText(f"Estimated time left: {eta}")
        w, h = (job.project.width,job.project.height) if job.full else size(job.project)
        self.details.setText(f"{job.project.seq_name}    •    {w} × {h}    •    {job.project.rate:g} fps\n"
                             f"Lossless PNG    •    Elapsed: {elapsed_text(elapsed)}    •    "
                             f"{done / max(.001, elapsed):.1f} frames/sec")

    def reject(self):
        if self.job.isRunning():
            self.cancel.setEnabled(False)
            self.cancel.setText("Cancelling…")
            self.job.requestInterruption()
        else:
            super().reject()


def render_range(win, effects=False, selection=False, full=False):
    if win.preview_job is not None:
        return
    win.stop()
    win.trim.leave()
    win.source.stop()
    cache = win.previews
    runs, a, b = cache.plan(effects, selection)
    if full:
        runs = [(a,b,None)]
    if b <= a:
        win.statusBar().showMessage("Select clips to render." if selection else "No frames in the render range.", 4000)
        return
    if runs:
        job = PreviewJob(win.s.project, cache.path, runs, full=full)
        dialog = RenderDialog(win, job)
        win.preview_job = job
        job.start()
        dialog.exec()
        job.wait()
        win.preview_job = None
        dialog.deleteLater()
        cache.refresh(True)
        win.timeline.update()
        if job.error or cache.error:
            QMessageBox.warning(win, "Rendering", job.error or cache.error)
            return
        if job.cancelled or job.isInterruptionRequested():
            win.statusBar().showMessage(f"Rendering cancelled. Kept {job.count} completed frames.", 4500)
            return
        win.statusBar().showMessage(f"Rendered {job.count} preview frames.", 3500)
    else:
        win.statusBar().showMessage("No video previews need rendering in this range.", 3500)
    if not full and win.play_after_render.isChecked():
        win.shuttle = 1.
        win.seek(a / win.s.project.clock.fps)
        win.preview_end = b / win.s.project.clock.fps
        win.play()


def delete_previews(win, marked=False):
    if win.preview_job is not None:
        return
    win.stop()
    scope = "between In and Out" if marked else "for the entire sequence"
    buttons = QMessageBox.StandardButton
    if QMessageBox.question(win, "Delete Render Files", f"Delete video previews {scope}?",
                            buttons.Ok | buttons.Cancel, buttons.Cancel) != buttons.Ok:
        return
    try:
        count = win.previews.delete(marked)
        win.timeline.update()
        win.statusBar().showMessage(f"Deleted {count} preview frames.", 3500)
    except sqlite3.Error as exc:
        QMessageBox.warning(win, "Delete Render Files", str(exc))
