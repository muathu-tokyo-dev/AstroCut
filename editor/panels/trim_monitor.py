"""Two-up trim preview. Pending edits live on detached clips until release."""
from __future__ import annotations

import copy
import math

from PyQt6.QtCore import QElapsedTimer, QTimer, Qt, QPointF, QRectF
from PyQt6.QtGui import QColor, QPainter, QPen, QKeySequence, QShortcut
from PyQt6.QtWidgets import (QApplication, QWidget, QHBoxLayout, QVBoxLayout, QLabel,
                             QToolButton, QLineEdit, QAbstractSpinBox, QTextEdit, QPlainTextEdit)

from ..model import MIN_CLIP, TIMED_KINDS, clone
from ..render import Renderer
from ..timecode import source_clock

NAMES = {"roll": "Rolling Edit", "out": "Ripple Out", "in": "Ripple In",
         "out_only": "Trim Out", "in_only": "Trim In"}


def edit_plan(session, left, right, mode, frames):
    """Compute a single frame delta for every affected edge and sync-locked tail."""
    pr = session.project
    fps = pr.clock.fps
    outgoing = mode in ("roll", "out", "out_only")
    incoming = mode in ("roll", "in", "in_only")
    gap = right.start - left.end
    if left.track_id != right.track_id or session.track_locked(left.track_id):
        raise ValueError("Choose a cut on an unlocked track.")
    if gap < -1e-4 or (gap > 1e-4 and mode not in ("out_only", "in_only")):
        raise ValueError("Close the gap before rolling or rippling.")
    lo, hi = -math.inf, math.inf
    if mode == "out_only":
        hi = gap
    if mode == "in_only":
        lo = -gap
    edges = {}
    for clip, side, enabled in ((left, "r", outgoing), (right, "l", incoming)):
        if not enabled:
            continue
        for c in pr.linked(clip) if session.linked_selection else [clip]:
            edge = c.end if side == "r" else c.start
            if abs(edge - (clip.end if side == "r" else clip.start)) > 1e-4:
                continue  # preserve offset cuts
            if session.track_locked(c.track_id) or c.id in edges:
                raise ValueError("Unlock the linked track or disable Linked Selection.")
            if c.reverse or c.hold >= 0 or c.remap != 1 or c.keyframes.get("remap") or c.speed <= 0:
                raise ValueError("Reverse, Frame Hold and Time Remapping are unavailable in Trim Mode.")
            if c.path in session.offline:
                raise ValueError("Link offline media before trimming.")
            edges[c.id] = side
            minimum = max(MIN_CLIP, 1 / fps)
            if side == "r":
                lo = max(lo, minimum - c.duration)
                hi = min(hi, pr.max_duration(c) - c.duration)
            else:
                hi = min(hi, c.duration - minimum)
                if c.kind in TIMED_KINDS:
                    lo = max(lo, -c.in_point / c.speed)
                if mode != "in":
                    lo = max(lo, -c.start)

    # Ripple Out shifts the following clip. Ripple In holds its start and
    # moves everything following its end by the opposite amount.
    tail = set()
    if mode in ("out", "in"):
        pivot = left.end if mode == "out" else right.end
        tracks = session.ripple_tracks({pr.clip(cid).track_id for cid in edges})
        tail = {c.id for c in pr.clips if c.track_id in tracks and c.id not in edges and c.start >= pivot - 1e-4}

    # A gap on another sync-locked track may be smaller than the requested trim.
    # Constrain the common delta instead of overwriting the previous clip.
    direction = -1 if mode == "in" else 1
    for tr in pr.tracks:
        items = pr.clips_on(tr.id)
        for a, b in zip(items, items[1:]):
            end_rate = direction if a.id in tail or edges.get(a.id) == "r" else 0
            if edges.get(a.id) == "l" and mode == "in":
                end_rate = -1
            start_rate = direction if b.id in tail else int(edges.get(b.id) == "l" and mode != "in")
            rate = end_rate - start_rate
            if rate > 0:
                hi = min(hi, (b.start - a.end) / rate)
            elif rate < 0:
                lo = max(lo, (b.start - a.end) / rate)
    low = math.ceil(lo * fps - 1e-5) if math.isfinite(lo) else -math.inf
    high = math.floor(hi * fps + 1e-5) if math.isfinite(hi) else math.inf
    if low > 0 or high < 0:
        raise ValueError("Insufficient media for this edit.")
    if frames is None:
        return low, high
    count = max(low, min(high, frames))
    if not count:
        return 0, {}
    dt = count / fps
    result = {}
    for cid, edge in edges.items():
        original = pr.clip(cid)
        c = clone(original)
        if edge == "l":
            session._trim_start(c, original.start + dt)
            if mode == "in":
                c.start = original.start
        else:
            session._trim_end(c, original.end + dt)
        result[cid] = c
    for c in pr.clips:
        if c.id in tail:
            moved = copy.copy(c)
            moved.start += direction * dt
            result[c.id] = moved
    return count, result

class TrimMonitor(QWidget):
    """Two-up display for previewing a trim before committing it to the session."""

    def __init__(self, win):
        super().__init__(win.program)
        self.win, self.s = win, win.s
        self.timeline = win.timeline
        self.timeline.trim_monitor = self
        self.hide()
        win.program.layout().insertWidget(0, self, 1)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setMouseTracking(True)
        self.setMinimumHeight(115)
        self.active = self.applying = False
        self.review = None
        self.rate = 0
        self.motion = QTimer(self)
        self.motion.setInterval(16)
        self.motion.timeout.connect(self.advance)
        self.elapsed = QElapsedTimer()
        self.pre = win.settings.value("trim/pre", 2., type=float)
        self.post = win.settings.value("trim/post", 2., type=float)
        self.four = FourUp(win)
        self.drag = None
        self.pending = {}
        self.frames = []
        self.renderers = [Renderer(), Renderer()]
        layout = QVBoxLayout(self)
        layout.setContentsMargins(4, 0, 4, 2)
        layout.setSpacing(0)
        layout.addStretch()
        row = QHBoxLayout()
        row.setSpacing(3)
        layout.addLayout(row)
        self.outshift = QLabel()
        self.inshift = QLabel()
        row.addStretch()
        row.addWidget(self.outshift)
        self.buttons = {}
        for n, text, tip in [(-5, "−5", "Trim Backward 5 Frames"), (-1, "−1", "Trim Backward"),
                             (0, "◩", "Apply Default Transition"), (1, "+1", "Trim Forward"),
                             (5, "+5", "Trim Forward 5 Frames")]:
            btn = QToolButton()
            btn.setFixedSize(34, 25)
            btn.setStyleSheet("QToolButton {background:#333; border:1px solid #484848; border-radius:2px;"
                              "font-size:13px; color:#e2e2e2} QToolButton:hover {background:#505050}"
                              "QToolButton:pressed {background:#1669ac} QToolButton:disabled {color:#707070}")
            btn.setText(text)
            btn.setToolTip(tip)
            btn.setAccessibleName(tip)
            btn.clicked.connect(lambda _, d=n: self.nudge(d) if d else self.transition())
            self.buttons[n] = btn
            row.addWidget(btn)
        row.addWidget(self.inshift)
        row.addStretch()
        self.options = QToolButton()
        self.options.setText("…")
        self.options.setToolTip("Trim Playback — Pre-roll / Post-roll")
        self.options.clicked.connect(self.configure_review)
        row.addWidget(self.options)
        for label in (self.outshift, self.inshift):
            label.setMinimumWidth(36)
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            label.setStyleSheet("color:#56abff;font:13px Consolas")
        self.outshift.setToolTip("Outgoing shift in frames")
        self.inshift.setToolTip("Incoming shift in frames")
        self.setToolTip("J / L shuttle, K applies the trim, Space loops around the cut. "
                        "Drag left or right for Ripple. Drag the center for Rolling. "
                        "Ctrl-drag either side for a regular trim. Esc cancels.")
        self.s.projectReset.connect(self.leave)
        self.s.sequencesChanged.connect(self.leave)
        self.s.linkedSelectionChanged.connect(self.external_change)
        self.s.changed.connect(self.external_change)
        self.s.offlineChanged.connect(self.external_change)
        self.s.playheadChanged.connect(lambda _: None if self.review else self.external_change())
        self.escape = QShortcut(QKeySequence("Escape"), win)
        self.escape.setEnabled(False)
        self.escape.activated.connect(self.cancel)

    def configure_review(self):
        self.stop_dynamic()
        from PyQt6.QtWidgets import QDialog, QDialogButtonBox, QFormLayout, QDoubleSpinBox
        dialog = QDialog(self)
        dialog.setWindowTitle("Trim Playback")
        form = QFormLayout(dialog)
        fields = []
        for name, value in (("Pre-roll", self.pre), ("Post-roll", self.post)):
            spin = QDoubleSpinBox()
            spin.setRange(.1, 60.)
            spin.setSuffix(" s")
            spin.setSingleStep(.1)
            spin.setValue(value)
            form.addRow(name, spin)
            fields.append(spin)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        form.addRow(buttons)
        if dialog.exec():
            self.pre, self.post = [field.value() for field in fields]
            self.win.settings.setValue("trim/pre", self.pre)
            self.win.settings.setValue("trim/post", self.post)
        dialog.deleteLater()

    def toggle_review(self):
        if self.review:
            self.win.stop()
            return
        if self.drag or self.win._mixing:
            return
        self.stop_dynamic()
        if not self.active:
            return
        cut = self.left.end if self.mode.startswith("out") else self.right.start
        start = max(0., cut - self.pre)
        end = min(self.s.project.duration(), cut + self.post)
        self.review = (start, end, cut)
        self.hide()
        self.win.program.view.show()
        self.win.program.view.setFocus()
        self.win.source.stop()
        self.win.shuttle = 1.
        self.s.set_playhead(start)
        self.win.play()

    def end_review(self):
        _, _, cut = self.review
        self.s.set_playhead(cut)
        self.review = None
        if self.active:
            self.win.program.view.hide()
            self.show()
            self.setFocus()
            self.refresh()

    def start_dynamic(self, direction):
        if self.drag:
            return
        if self.review:
            self.win.stop()
        if not self.active:
            return
        if self.motion.isActive():
            self.advance()
        if not self.motion.isActive():
            self.delta = 0
        self.origin = self.delta
        self.rate = direction * min(8, abs(self.rate) * 2) if self.rate * direction > 0 else direction
        self.elapsed.start()
        self.motion.start()
        self.win.program.set_playing(True)
        self.options.setEnabled(False)
        self.update()

    def advance(self):
        if not self.active or not self.motion.isActive():
            return
        frames = self.origin + int(self.elapsed.elapsed() * self.rate * self.s.project.clock.fps / 1000)
        if frames != self.delta:
            self.preview(frames)
            if self.delta != frames:
                self.stop_dynamic()

    def stop_dynamic(self, discard=False):
        if not self.motion.isActive():
            return
        self.motion.stop()
        self.options.setEnabled(True)
        self.rate = 0
        self.win.program.set_playing(False)
        if discard:
            self.pending = {}
            self.delta = 0
            self.refresh()
        else:
            self.finish()
        self.update()

    def external_change(self, *_):
        if self.active and not self.applying:
            self.leave()

    def toggle(self, *_):
        if isinstance(QApplication.focusWidget(), (QLineEdit, QAbstractSpinBox, QTextEdit, QPlainTextEdit)):
            return
        if self.active:
            self.leave()
            return
        pr = self.s.project
        cuts = []
        for track in pr.tracks_of("video"):
            if track.locked or track.hidden or not track.targeted:
                continue
            clips = pr.clips_on(track.id)
            for a, b in zip(clips, clips[1:]):
                if abs(a.end - b.start) < 1e-4 and a.enabled and b.enabled:
                    cuts.append((a, b))
        if not cuts:
            self.message("No adjacent clips on an unlocked, targeted video track.")
            return
        self.enter(*min(cuts, key=lambda pair: abs(pair[1].start - self.s.playhead)))

    def message(self, text):
        self.win.statusBar().showMessage(text, 3800)

    def enter(self, a, b):
        tr = self.s.project.track(a.track_id)
        if tr.kind != "video" or tr.locked or tr.hidden or not a.enabled or not b.enabled:
            self.message("Choose an enabled cut on an unlocked video track.")
            return
        if self.active:
            self.leave()
        self.win.stop()
        self.win.source.stop()
        self.left, self.right = a, b
        self.mode = "roll"
        self.counts = [0, 0]
        self.pending = {}
        self.delta = 0
        self.drag = None
        self.s.set_playhead(b.start)
        self.active = True
        self.escape.setEnabled(True)
        self.win.program.view.hide()
        dock = self.win.docks.get("program")
        if dock:
            dock.show()
            dock.raise_()
        self.show()
        self.setFocus()
        self.refresh()

    def leave(self, *_):
        if not self.active:
            return
        self.active = False
        if self.review:
            self.review = None
            self.win.stop()
        if self.motion.isActive():
            self.motion.stop()
            self.options.setEnabled(True)
            self.rate = 0
            self.win.program.set_playing(False)
        self.drag = None
        self.pending = {}
        self.escape.setEnabled(False)
        self.hide()
        self.win.program.view.show()
        if self.win.isActiveWindow() and QApplication.focusWidget() is None:
            self.timeline.setFocus()
        self.timeline.update()
        for renderer in self.renderers:
            renderer.clear()
        self.frames.clear()
        self.left = self.right = None
        self.win.request_render()

    def cancel(self):
        if self.review:
            self.win.stop()
        elif self.motion.isActive():
            self.stop_dynamic(discard=True)
        elif self.drag is None:
            self.leave()
        else:
            self.drag = None
            self.pending = {}
            self.delta = 0
            self.refresh()

    def transition(self):
        self.stop_dynamic()
        if not self.active or self.drag:
            return
        if abs(self.left.end - self.right.start) > 1e-4 or self.left.trans_out or self.right.trans_in:
            self.message("Choose a cut without an existing transition.")
            return
        self.right.trans_in = {"type": "cross", "dur": min(1., self.left.duration, self.right.duration)}
        self.leave()
        self.s.structure()

    def preview(self, frames):
        self.pending = {}
        self.delta = 0
        try:
            self.delta, self.pending = edit_plan(self.s, self.left, self.right, self.mode, frames)
            if self.delta != frames:
                self.message("Trim limit reached — check media handles and adjacent clips.")
        except ValueError as exc:
            self.message(str(exc))
        self.refresh()

    def nudge(self, frames):
        self.stop_dynamic()
        if self.active and not self.drag:
            self.preview(frames)
            self.finish()

    def shifts(self):
        return (self.delta if self.mode in ("out", "out_only", "roll") else 0,
                self.delta if self.mode in ("in", "in_only", "roll") else 0)

    def finish(self):
        self.drag = None
        if not self.pending:
            return
        self.applying = True
        try:
            for cid, proposed in self.pending.items():
                self.s.project.clip(cid).__dict__.update(proposed.__dict__)
            self.counts = [x + y for x, y in zip(self.counts, self.shifts())]
            self.pending = {}
            self.delta = 0
            self.s.set_playhead(self.left.end if self.mode.startswith("out") else self.right.start)
            self.s.structure()
        finally:
            self.applying = False
        if self.active:
            self.update_limits()
            self.timeline.update()

    def shown(self, c):
        return self.pending.get(c.id, c)

    def refresh(self):
        pr = self.s.project
        self.frames = []
        scale = min(max(160, self.width() // 2) / pr.width, 640 / max(pr.width, pr.height))
        w, h = max(2, round(pr.width * scale)), max(2, round(pr.height * scale))
        for i, original in enumerate((self.left, self.right)):
            c = copy.copy(self.shown(original))
            c.trans_in = c.trans_out = None
            t = c.start if i else max(c.start, c.end - 1 / pr.clock.fps)
            single = copy.copy(pr)
            single.clips = [c]
            renderer = self.renderers[i]
            renderer.use_proxy = self.win.program.proxy.isChecked()
            img, _ = renderer.render(single, t, w, h)
            source = renderer.source_time(pr, c, t)
            media = pr.media.get(c.path)
            clock = source_clock(media, pr.clock.mode) if media else pr.clock
            self.frames.append((img.copy(), clock.show(source)))
        for label, count, delta in zip((self.outshift, self.inshift), self.counts, self.shifts()):
            label.setText(f"{count + delta:+d}")
        if not self.pending:
            self.update_limits()
        self.update()
        self.timeline.update()

    def update_limits(self):
        try:
            low, high = edit_plan(self.s, self.left, self.right, self.mode, None)
        except ValueError as exc:
            self.message(str(exc))
            low = high = 0
        for n, button in self.buttons.items():
            if n:
                button.setEnabled(low < 0 if n < 0 else high > 0)
        self.buttons[0].setEnabled(not self.left.trans_out and not self.right.trans_in
                                   and abs(self.left.end - self.right.start) < 1e-4)

    def paintEvent(self, event):
        if not self.active or not self.frames:
            return
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#222222"))
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        w, h = self.width() / 2, self.height() - 55
        for i, (img, tc) in enumerate(self.frames):
            box = QRectF(i * w + 1, 0, w - 2, h)
            p.fillRect(box, QColor("#090909"))
            size = img.size().scaled(box.size().toSize(), Qt.AspectRatioMode.KeepAspectRatio)
            dest = QRectF(0, 0, size.width(), size.height())
            dest.moveCenter(box.center())
            p.drawImage(dest, img)
            on = self.mode == "roll" or self.mode.startswith(("out", "in")[i])
            p.fillRect(QRectF(i * w + 1, h, w - 2, 3), QColor("#56aaff" if on else "#484848"))
            p.setPen(QColor("#61b2ff" if on else "#aaa"))
            p.drawText(QRectF(i * w + 6, h + 4, w - 12, 22),
                       Qt.AlignmentFlag.AlignVCenter | (Qt.AlignmentFlag.AlignRight if i else Qt.AlignmentFlag.AlignLeft), tc)
        p.setPen(QColor("#dfdfdf"))
        p.drawText(QRectF(0, h + 4, self.width(), 22), Qt.AlignmentFlag.AlignCenter, NAMES[self.mode] + (f"   {self.rate:+d}×" if self.rate else ""))
        p.end()

    def begin(self, x, side, ctrl=False, scale=4):
        self.stop_dynamic()
        self.mode = side + "_only" if ctrl and side != "roll" else side
        self.drag = (x, scale)
        self.refresh()

    def move_edit(self, x):
        if self.drag:
            frames = round((x - self.drag[0]) / self.drag[1])
            if frames != self.delta:
                self.preview(frames)

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            x = e.position().x()
            side = "roll" if abs(x - self.width()/2) <= self.width()/10 else "out" if x < self.width()/2 else "in"
            self.begin(x, side, bool(e.modifiers() & Qt.KeyboardModifier.ControlModifier))

    def mouseMoveEvent(self, e):
        if self.drag:
            self.move_edit(e.position().x())
        else:
            self.setCursor(Qt.CursorShape.SplitHCursor if abs(e.position().x() - self.width()/2) <= self.width()/10
                           else Qt.CursorShape.SizeHorCursor)

    def mouseReleaseEvent(self, e):
        if self.drag and e.button() == Qt.MouseButton.LeftButton:
            self.finish()

    def timeline_press(self, pos, mods):
        track, _, _ = self.timeline.track_at(pos.y())
        if track and track.id == self.left.track_id:
            a = self.timeline.x_of(self.left.end)
            b = self.timeline.x_of(self.right.start)
            x = pos.x()
            if min(abs(x - a), abs(x - b)) <= 9:
                if abs(a - b) < .1 and abs(x - b) < 3:
                    side = "roll"
                else:
                    side = "out" if x < (a + b) / 2 else "in"
                self.begin(x, side, bool(mods & Qt.KeyboardModifier.ControlModifier) or b - a > .1,
                           self.timeline.pps / self.s.project.clock.fps)
                return True
        self.leave()
        return False

    def paint_edges(self, painter, track, y, height):
        if not self.active or track.id != self.left.track_id:
            return
        painter.save()
        for c, side, sign in ((self.left, "out", -1), (self.right, "in", 1)):
            if self.mode != "roll" and not self.mode.startswith(side):
                continue
            clip = self.shown(c)
            x = self.timeline.x_of(clip.end if sign < 0 else clip.start) + sign * 2
            painter.setPen(QPen(QColor("#ffd34a" if self.mode in ("in", "out") else "#ff5858"), 3))
            painter.drawLine(QPointF(x, y+3), QPointF(x, y+height-3))
            for ty in (y+3, y+height-3):
                painter.drawLine(QPointF(x, ty), QPointF(x + sign * 6, ty))
        painter.restore()

class FourUp(QWidget):
    """Show fixed boundaries above the two frames being changed by Slip or Slide."""
    def __init__(self, win):
        super().__init__(win.program)
        self.win = win
        self.hide()
        win.program.layout().insertWidget(0, self, 1)
        self.images = {}
        from ..monitor_seek import LatestSeek
        self.readers = [Renderer() for _ in range(4)]
        self.seeks = [LatestSeek(self) for _ in self.readers]
        self.requested = {}
        win.s.projectReset.connect(self.restore)
        win.s.sequencesChanged.connect(self.restore)

    def restore(self):
        if self.isHidden():
            return
        self.hide()
        self.images.clear()
        self.requested.clear()
        for seek in self.seeks:
            seek.cancel()
        for renderer in self.readers:
            renderer.clear()
        self.win.program.view.show()
        self.win.request_render()

    def preview(self, d):
        pr = self.win.s.project
        middle = pr.clip(d["clip"])
        if not middle or middle.kind == "audio":
            return
        if self.isHidden():
            self.win.program.view.hide()
            self.show()
        first, last = pr.neighbors(middle)
        outer = [(first, True, "Previous Out"), (last, False, "Next In")]
        inner = [(middle, False, "Clip In"), (middle, True, "Clip Out")]
        slip = d["mode"] == "slip"
        old = d["orig"][middle.id]
        delta = middle.in_point - old.in_point if slip else middle.start - old.start
        self.caption = f"{d['mode'].title()}   {round(delta * pr.clock.fps):+d} frames"
        scale = min(480, max(160, self.width() // 2)) / max(pr.width, pr.height)
        w, h = max(2, round(pr.width * scale)), max(2, round(pr.height * scale))
        for i, (clip, out, label) in enumerate(outer + inner if slip else inner + outer):
            if not clip:
                self.seeks[i].cancel()
                self.requested.pop(i, None)
                self.images.pop(i, None)
                continue
            t = max(clip.start, clip.end - 1 / pr.clock.fps) if out else clip.start
            proxy = self.win.program.proxy.isChecked()
            key = (clip.id, t - clip.start, clip.in_point, clip.duration, proxy, w, h)
            if self.requested.get(i) == key:
                continue
            self.images.pop(i, None)
            self.requested[i] = key
            renderer = self.readers[i]
            renderer.use_proxy = proxy
            single = copy.copy(pr)
            c = copy.copy(clip)
            c.trans_in = c.trans_out = None
            single.clips = [c]
            # On a long GOP a single synchronous edge seek can exceed
            # 200 ms. Decode only the latest request for each pane.
            targets = renderer.seek_targets(single, t, False)
            if len(targets) == 1 and targets[0].avc:
                def ready(frames, args=(i, key, single, t, w, h, label), project=pr):
                    if (self.isHidden() or self.win.s.project is not project
                            or self.requested.get(args[0]) != args[1]):
                        return
                    # Unsupported seeks fall back to the normal renderer.
                    self._draw_edge(*args, frames)
                self.seeks[i].submit(targets, ready)
            else:
                self.seeks[i].cancel()
                self._draw_edge(i, key, single, t, w, h, label)
        self.update()

    def _draw_edge(self, i, key, single, t, w, h, label, frames=None):
        renderer = self.readers[i]
        c = single.clips[0]
        renderer.seek_frames = frames or {}
        try:
            img, _ = renderer.render(single, t, w, h)
        finally:
            renderer.seek_frames = {}
        media = single.media.get(c.path)
        clock = source_clock(media, single.clock.mode) if media else single.clock
        tc = clock.show(renderer.source_time(single, c, t))
        self.images[i] = (key, img.copy(), label, tc)
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#171717"))
        p.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
        center = self.width() / 2
        height = max(60, self.height() - 23)
        small = height * .36
        for i in range(4):
            w = center * (.64 if i < 2 else 1)
            rect = QRectF(center + (1 if i % 2 else -w), 0 if i < 2 else small,
                          w - 1, max(1, (small if i < 2 else height - small) - 19))
            p.fillRect(rect, QColor("#070707"))
            if i not in self.images:
                p.setPen(QColor("#888"))
                p.drawText(rect, Qt.AlignmentFlag.AlignCenter, "Loading…" if i in self.requested else "Gap")
                continue
            _, img, name, tc = self.images[i]
            size = img.size().scaled(rect.size().toSize(), Qt.AspectRatioMode.KeepAspectRatio)
            target = QRectF(0, 0, size.width(), size.height())
            target.moveCenter(rect.center())
            p.drawImage(target, img)
            p.setPen(QColor("#bbb" if i < 2 else "#63b5ff"))
            p.drawText(QRectF(rect.left(), rect.bottom(), w, 18), Qt.AlignmentFlag.AlignCenter,
                       f"{name}   {tc}" if w > 155 else tc)
        p.setPen(QColor("#ededed"))
        p.drawText(QRectF(0, height, self.width(), 22), Qt.AlignmentFlag.AlignCenter, self.caption)
        p.end()
