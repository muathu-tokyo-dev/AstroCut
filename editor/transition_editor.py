"""Timeline transition blocks. A paired dissolve belongs to the incoming clip."""
from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import QColor, QPen, QPainter
from PyQt6.QtWidgets import QComboBox, QFormLayout, QInputDialog, QLabel, QMenu, QPushButton, QToolTip, QWidget

from .model import TRANSITION_PARAMS, TRANSITIONS, transition_lead, transition_params

ALIGN = {"Start at Cut": 0.0, "Center at Cut": 0.5, "End at Cut": 1.0}


class CutDiagram(QWidget):
    """A/B timing view scaled around the cut. Click or scrub to preview the blend."""
    def __init__(self, editor):
        super().__init__()
        self.editor = editor
        self.setFixedHeight(132)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setToolTip("Click or drag to preview the transition")
        editor.s.playheadChanged.connect(self.update_position)
        editor.s.changed.connect(self.update)

    def update_position(self, _):
        self.update()

    def span(self, c):
        ed = self.editor
        side = ed.selected[1]
        dur = ed.cv.fade_len(c, side)
        start = c.start if side == "in" else c.end - dur
        if ed.paired(c, side):
            start -= (c.audio_before * dur if c.kind == "audio" else transition_lead(c.trans_in))
        return start, dur

    def mousePressEvent(self, event):
        c = self.editor.current()
        if c and event.buttons() & Qt.MouseButton.LeftButton:
            start, dur = self.span(c)
            fps = self.editor.cv.pr.fps
            t = start + (event.position().x()/max(1, self.width()) - 0.25)*2*dur
            self.editor.s.set_playhead(max(0, round(t*fps)/fps))

    mouseMoveEvent = mousePressEvent

    def paintEvent(self, event):
        from .timeline import fmt_tc
        ed = self.editor
        c = ed.current()
        if not c:
            return
        start, dur = self.span(c)
        side = ed.selected[1]
        prev = ed.paired(c, side)
        cut = c.start if side == "in" else c.end
        fps = ed.cv.pr.fps
        w = self.width()
        def x(t):
            return round(w*(0.25 + (t-start)/(2*dur)))
        p = QPainter(self)
        p.fillRect(self.rect(), QColor("#191919"))
        for i in range(21):
            u = round(i*w/20)
            p.setPen(QColor("#656565"))
            p.drawLine(u, 21 if i%5 else 16, u, 25)
        p.setPen(QColor("#c9c9c9"))
        p.drawText(5, 13, fmt_tc(start, fps))
        p.drawText(max(5, w-79), 13, fmt_tc(start+dur, fps))
        for shot, a, b, y, letter in ((prev or (c if side == "out" else None), 0, x(cut), 30, "A"),
                                       (c if side == "in" else None, x(cut), w, 97, "B")):
            if shot:
                bar = QRectF(a, y, b-a, 28)
                p.fillRect(bar, QColor("#899ace" if c.kind != "audio" else "#71b89a"))
                p.setPen(QColor("#111111"))
                p.drawText(bar.adjusted(6, 0, -3, 0), Qt.AlignmentFlag.AlignVCenter,
                           p.fontMetrics().elidedText(letter + "   " + shot.name, Qt.TextElideMode.ElideRight, max(1,b-a-9)))
        r = QRectF(x(start), 61, x(start+dur)-x(start), 33)
        p.fillRect(r, QColor("#a99d72"))
        p.setPen(QColor("#746740"))
        p.drawLine(r.bottomLeft(), r.topRight())
        p.setPen(QColor("#161616"))
        p.drawText(r, Qt.AlignmentFlag.AlignCenter, ed.title(c, side))
        p.setPen(QPen(QColor("#fafafa"), 1, Qt.PenStyle.DashLine))
        p.drawLine(x(cut), 25, x(cut), 126)
        head = x(ed.s.playhead)
        if 0 <= head < w:
            p.setPen(QPen(QColor("#46a7ff"), 2))
            p.drawLine(head, 16, head, 131)
            p.fillRect(head-4, 16, 9, 7, QColor("#46a7ff"))
        p.end()


class TransitionEditor:
    def __init__(self, canvas):
        self.cv = canvas
        self.s = canvas.s
        self.selected = self.hover = None
        self.s.projectReset.connect(self.reset)
        self.s.selectionChanged.connect(self.clip_selection)

    def reset(self):
        self.selected = self.hover = None
        if (self.cv._drag or {}).get("mode") == "transition":
            self.cv._drag = None

    def clip_selection(self):
        if self.s.selected and self.selected:
            self.selected = None
            self.cv.update()

    def current(self):
        if self.selected:
            cid, side = self.selected
            c = self.cv.pr.clip(cid)
            if c and self.cv.fade_len(c, side) > 0:
                return c
        return None

    def select(self, key):
        cv = self.cv
        if key:
            cv._auto_sel = None
            cv.set_gap(None)
            self.s.select([])
        if self.selected != key:
            self.selected = key
            self.s.selectionChanged.emit()
            cv.update()
        if key:
            cv.setFocus()
            win = cv.window()
            if hasattr(win, "show_effect_controls"):
                win.show_effect_controls()

    def paired(self, c, side):
        if side == "in":
            prev = self.cv.pr.neighbors(c)[0]
            if c.kind != "audio" or (prev and prev.audio_fade_out and prev.audio_fade_out_type
                                    and c.audio_fade_in and c.audio_fade_in_type):
                return prev
        return None

    def block(self, c, side, ty, h):
        cv = self.cv
        dur = cv.fade_len(c, side)
        if dur <= 0:
            return None
        if side == "out" and c.kind == "audio":
            nxt = cv.pr.neighbors(c)[1]
            if nxt and self.paired(nxt, "in"):
                return None
        if side == "out" and c.kind != "audio":
            nxt = cv.pr.neighbors(c)[1]
            if nxt and nxt.trans_in:  # renderer gives the paired transition priority
                return None
        start = c.start if side == "in" else c.end - dur
        if self.paired(c, side):
            start -= (c.audio_before * dur if c.kind == "audio" else transition_lead(c.trans_in))
        r = cv.clip_rect(c, ty, h)
        top = r.top() + min(16, r.height() / 2)
        return QRectF(cv.x_of(start), top, max(3, dur * cv.pps), min(25, r.bottom() - top))

    def hit(self, pos):
        from .timeline import HEADER_W, RULER_H
        cv = self.cv
        if pos.x() < HEADER_W or pos.y() < cv.ruler_y() + RULER_H:
            return None
        tr, y, h = cv.track_at(pos.y())
        if not tr or tr.locked or tr.kind == "caption" or self.s.auto_view.get(tr.id):
            return None
        if pos.y() < y + 1 + min(16, (h - 2) / 2):
            return None
        for c in reversed(cv.pr.clips_on(tr.id)):
            if not (c.trans_in or c.trans_out or c.audio_fade_in or c.audio_fade_out):
                continue
            for side in ("in", "out"):
                r = self.block(c, side, y, h)
                if r and r.adjusted(-2, 0, 2, 0).contains(pos):
                    edge = min(6, r.width() / 3)
                    part = "left" if pos.x() <= r.left() + edge else "right" if pos.x() >= r.right() - edge else "body"
                    if not self.paired(c, side):
                        part = "right" if side == "in" else "left"
                    return (c.id, side), part
        return None

    def title(self, c, side):
        if c.kind == "audio":
            from .transitions import AUDIO_TRANSITIONS
            return AUDIO_TRANSITIONS.get(getattr(c, "audio_fade_"+side+"_type"), "Fade In" if side == "in" else "Fade Out")
        return TRANSITIONS.get(getattr(c, "trans_" + side).get("type"), "Transition")

    def paint(self, p, c, ty, h):
        from .timeline import HEADER_W
        for side in ("in", "out"):
            r = self.block(c, side, ty, h)
            if not r or r.right() < HEADER_W or r.left() > self.cv.width():
                continue
            key = (c.id, side)
            active = self.selected == key
            hot = active or self.hover == key
            p.save()
            p.setClipRect(r, Qt.ClipOperation.IntersectClip)
            # Keep the edit legible over thumbnails even at the three-pixel minimum.
            p.fillRect(r, QColor("#ffb640" if active else "#ffe6a3" if hot else "#f5cf79"))
            if side == "in" and self.cv.pr.transition_short(c):
                p.setPen(QPen(QColor(236, 85, 69, 185), 2))
                x = max(r.left(), HEADER_W - r.height())
                while x < min(self.cv.width(), r.right()):
                    p.drawLine(QPointF(x, r.bottom()), QPointF(x + r.height(), r.top()))
                    x += 7
            p.setPen(QPen(QColor(51, 33, 8, 55 if r.width() > 28 else 110), 1))
            p.drawLine(r.bottomLeft() if side == "in" else r.topLeft(), r.topRight() if side == "in" else r.bottomRight())
            if r.width() > 28:
                f = p.font()
                f.setPixelSize(11)
                p.setFont(f)
                p.setPen(QColor("#241803"))
                name = p.fontMetrics().elidedText(self.title(c, side), Qt.TextElideMode.ElideRight, int(r.width()-10))
                p.drawText(r.adjusted(5, 0, -4, 0), Qt.AlignmentFlag.AlignVCenter, name)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(QColor("#ffffff" if hot else "#28251c"), 1))
            if r.width() >= 6:
                p.drawRect(r.adjusted(0, 0, -1, -1))
            if hot and r.width() >= 9:
                for x in (r.left(), r.right()-3):
                    p.fillRect(QRectF(x, r.top(), 3, r.height()), QColor("#fafafa"))
            p.restore()

    def describe(self, c, side):
        from .timeline import fmt_tc
        dur = self.cv.fade_len(c, side)
        fps = self.cv.pr.fps
        label = "Clip Start" if side == "in" else "Clip End"
        if self.paired(c, side):
            ratio = (c.audio_before if c.kind == "audio" else c.trans_in.get("before", 0.5))
            label = next((k for k, v in ALIGN.items() if abs(v-ratio) < 1e-6), "Custom Start")
        return f"{self.title(c, side)}   {fmt_tc(dur, fps)}   ({round(dur*fps)} frames)   {label}"

    def press(self, hit, pos):
        key, part = hit
        self.select(key)
        c = self.current()
        side = key[1]
        fps = self.cv.pr.fps
        dur = self.cv.fade_len(c, side)
        lead = (c.audio_before * dur if c.kind == "audio" else transition_lead(c.trans_in)) if self.paired(c, side) else 0
        self.cv._drag = dict(mode="transition", part=part, x0=pos.x(), frames=round(dur*fps),
                             audio_before=c.audio_before, lead=round(lead*fps), original=getattr(c, self.attr(c)), moved=False)

    def attr(self, c):
        return ("audio_fade_" if c.kind == "audio" else "trans_") + self.selected[1]

    def change(self, c, frames, ratio=None, live=False):
        if not c or c is not self.current() or self.s.track_locked(c.track_id):
            return
        fps = self.cv.pr.fps
        attr = self.attr(c)
        old = getattr(c, attr)
        prev = self.paired(c, self.selected[1])
        from .transitions import bounded_duration
        if prev and ratio is None:
            ratio = c.audio_before if c.kind == "audio" else old.get("before", .5)
        dur = bounded_duration(c, prev, frames, fps, ratio)
        new = dur if c.kind == "audio" else dict(old, dur=dur)
        if prev and c.kind == "audio":
            if old == new and c.audio_before == ratio and prev.audio_fade_out == new:
                return
            prev.audio_fade_out = new
            c.audio_before = ratio
        elif prev:
            new["before"] = ratio
        if old == new and not (prev and c.kind == "audio"):
            return
        setattr(c, attr, new)
        if live:
            self.s.changed.emit()
        else:
            self.s.commit()
            self.s.selectionChanged.emit()

    def set_type(self, kind):
        """Change the selected video transition's type (its parameters that the new type has are kept)."""
        c = self.current()
        if not c or c.kind == "audio" or kind not in TRANSITIONS or self.s.track_locked(c.track_id):
            return False
        attr = self.attr(c)
        old = getattr(c, attr)
        if old.get("type") == kind:
            return False
        setattr(c, attr, dict(old, type=kind))
        self.s.commit()
        self.s.selectionChanged.emit()
        return True

    def set_param(self, key, value):
        """One parameter of the selected video transition (TRANSITION_PARAMS), one undo step."""
        c = self.current()
        if not c or c.kind == "audio" or self.s.track_locked(c.track_id):
            return False
        attr = self.attr(c)
        old = getattr(c, attr)
        spec = next((q for q in TRANSITION_PARAMS.get(old.get("type"), []) if q["key"] == key), None)
        if spec is None:
            return False
        if spec["kind"] == "num":
            value = max(spec["lo"], min(spec["hi"], float(value)))
        params = dict(old.get("params") or {}, **{key: value})
        if params == (old.get("params") or {}):
            return False
        setattr(c, attr, dict(old, params=params))
        self.s.commit()
        self.cv.update()
        return True

    def set_progress_keys(self, keys):
        from .optical import KINDS
        c = self.current()
        if not c or c.kind == "audio" or self.s.track_locked(c.track_id):
            return False
        attr = self.attr(c)
        old = getattr(c, attr)
        if old.get("type") not in KINDS:
            return False
        points = sorted([float(t), float(v)] for t, v in keys)
        if (any(not 0 < t < 1 or not 0 <= v <= 1 for t, v in points)
                or len({t for t, _ in points}) != len(points)):
            return False
        data = dict(old)
        if points:
            data["progress_keys"] = points
        else:
            data.pop("progress_keys", None)
        if data != old:
            setattr(c, attr, data)
            self.s.commit()
            self.s.selectionChanged.emit()
        return True

    def _edit_progress(self):
        from PyQt6.QtWidgets import (QDialog, QDialogButtonBox, QDoubleSpinBox, QHBoxLayout,
                                     QMessageBox, QTableWidget, QVBoxLayout)
        c = self.current()
        if not c:
            return
        dialog = QDialog(self.cv)
        dialog.setWindowTitle("Transition Progress")
        layout = QVBoxLayout(dialog)
        layout.addWidget(QLabel("Start and end are fixed at 0% and 100%. Clear all keys for Auto."))
        table = QTableWidget(0, 2)
        table.setHorizontalHeaderLabels(["Time (%)", "Progress (%)"])
        table.horizontalHeader().setStretchLastSection(True)
        layout.addWidget(table)

        def add(t=.5, v=.5):
            row = table.rowCount()
            table.insertRow(row)
            for col, val in enumerate((t, v)):
                spin = QDoubleSpinBox()
                spin.setRange(0. if col else .01, 100. if col else 99.99)
                spin.setValue(100 * val)
                table.setCellWidget(row, col, spin)
            table.setCurrentCell(row, 0)

        for point in getattr(c, self.attr(c)).get("progress_keys", []):
            add(*point)
        actions = QHBoxLayout()
        layout.addLayout(actions)
        for title, fn in (("Add Key", lambda: add()), ("Remove", lambda: table.removeRow(table.currentRow())),
                          ("Auto", lambda: table.setRowCount(0))):
            button = QPushButton(title)
            button.clicked.connect(fn)
            actions.addWidget(button)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        layout.addWidget(buttons)
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        while dialog.exec() and self.current() is c:
            keys = [[table.cellWidget(i, j).value()/100 for j in range(2)] for i in range(table.rowCount())]
            if self.set_progress_keys(keys):
                break
            QMessageBox.warning(dialog, "Progress", "Choose distinct key times on an unlocked track.")

    def _param_rows(self, form, c, side):
        from PyQt6.QtWidgets import QCheckBox, QDoubleSpinBox
        data = getattr(c, self.attr(c))
        kind = QComboBox()
        kind.setObjectName("TransitionType")
        for k, n in TRANSITIONS.items():
            kind.addItem(n, k)
        kind.setCurrentIndex(max(0, kind.findData(data.get("type"))))
        kind.activated.connect(lambda i: self.set_type(kind.itemData(i)))
        form.addRow("Transition", kind)
        from .optical import KINDS
        if data.get("type") in KINDS:
            count = len(data.get("progress_keys", []))
            progress = QPushButton(f"{count} keyframes…" if count else "Auto…")
            progress.clicked.connect(self._edit_progress)
            form.addRow("Progress", progress)
        prm = transition_params(data)
        for q in TRANSITION_PARAMS.get(data.get("type"), []):
            key = q["key"]
            if q["kind"] == "choice":
                w = QComboBox()
                for v_, n_ in q["choices"]:
                    w.addItem(n_, v_)
                w.setCurrentIndex(max(0, w.findData(prm[key])))
                w.activated.connect(lambda i, w=w, key=key: self.set_param(key, w.itemData(i)))
            elif q["kind"] == "num":
                w = QDoubleSpinBox()
                w.setRange(q["lo"], q["hi"])
                w.setDecimals(0 if q["hi"] - q["lo"] >= 20 and key == "bands" else 1)
                w.setSuffix(q.get("suffix", ""))
                w.setValue(prm[key])
                w.setKeyboardTracking(False)
                w.valueChanged.connect(lambda v_, key=key: self.set_param(key, v_))
            elif q["kind"] == "bool":
                w = QCheckBox()
                w.setChecked(prm[key])
                w.toggled.connect(lambda on, key=key: self.set_param(key, bool(on)))
            else:                                    # color
                w = QPushButton(prm[key])
                w.setStyleSheet(f"background:{prm[key]}; color:#000;")

                def pick(_=False, key=key, cur=prm[key]):
                    from PyQt6.QtWidgets import QColorDialog
                    col = QColorDialog.getColor(QColor(cur), None, "Border Color")
                    if col.isValid():
                        self.set_param(key, col.name())
                        self.s.selectionChanged.emit()
                w.clicked.connect(pick)
            w.setObjectName(f"TransitionParam_{key}")
            form.addRow(q["label"], w)

    def move(self, drag, event):
        c = self.current()
        if not c:
            return
        dx = event.position().x() - drag["x0"]
        if not drag["moved"] and abs(dx) < 3:
            return
        drag["moved"] = True
        fps = self.cv.pr.fps
        delta = round(dx * fps / self.cv.pps)
        n, lead = drag["frames"], drag["lead"]
        part = drag["part"]
        prev = self.paired(c, self.selected[1])
        ratio = None
        if prev:
            tail = n - lead
            if part == "body":
                lead = max(0, min(n, lead-delta))
                if self.s.snapping and abs(lead - n/2)*self.cv.pps/fps <= min(5, n*self.cv.pps/fps/5):
                    lead = n/2
                lead = min(int(prev.duration*fps+1e-6), max(lead, n-int(c.duration*fps+1e-6)))
            elif part == "left":
                lead = max(0, min(int(prev.duration*fps+1e-6), lead-delta))
                n = lead + tail
            else:
                n = lead + max(0, min(int(c.duration*fps+1e-6), tail+delta))
            ratio = min(1, lead/max(1, n))
        else:
            n += delta if part == "right" else -delta
        self.change(c, n, ratio, live=True)
        QToolTip.showText(event.globalPosition().toPoint(), self.describe(c, self.selected[1]), self.cv)

    def finish(self, drag, cancel=False):
        QToolTip.hideText()
        c = self.current()
        if c and drag["moved"]:
            if cancel:
                prev = self.paired(c, self.selected[1])
                if prev and c.kind == "audio":
                    c.audio_before = drag["audio_before"]
                    prev.audio_fade_out = drag["original"]
                setattr(c, self.attr(c), drag["original"])
                self.s.changed.emit()
            else:
                self.s.commit()
            self.s.selectionChanged.emit()

    def remove(self):
        c = self.current()
        if c and not self.s.track_locked(c.track_id):
            prev = self.paired(c, self.selected[1])
            if prev and c.kind == "audio":
                prev.audio_fade_out = 0.
                c.audio_before = .5
            setattr(c, self.attr(c), 0.0 if c.kind == "audio" else None)
            self.select(None)
            self.s.commit()

    def duration(self):
        c = self.current()
        if not c:
            return
        fps = self.cv.pr.fps
        frames, ok = QInputDialog.getInt(self.cv, "Set Transition Duration", f"Duration in frames ({fps} fps)",
                                         max(1, round(self.cv.fade_len(c, self.selected[1])*fps)), 1, 999999)
        if ok:
            self.change(c, frames)

    def menu(self):
        m = QMenu(self.cv)
        m.addAction("Set Transition Duration…", self.duration)
        c = self.current()
        if c and self.paired(c, self.selected[1]):
            for label, ratio in ALIGN.items():
                m.addAction(label, lambda checked=False, r=ratio: self.change(c, round(self.cv.fade_len(c, "in")*self.cv.pr.fps), r))
        m.addSeparator()
        m.addAction("Clear", self.remove)
        return m

    def controls(self, layout):
        c = self.current()
        side = self.selected[1]
        from .timeline import fmt_tc
        layout.setContentsMargins(12, 10, 12, 12)
        layout.setSpacing(10)
        form = QFormLayout()
        form.setHorizontalSpacing(18)
        form.setVerticalSpacing(8)
        form.setFieldGrowthPolicy(QFormLayout.FieldGrowthPolicy.FieldsStayAtSizeHint)
        dur = self.cv.fade_len(c, side)
        fps = self.cv.pr.fps
        frames = max(1, round(dur*fps))
        button = QPushButton(f"{fmt_tc(dur, fps)}    ·    {frames} frames")
        button.setToolTip("Set Transition Duration")
        button.clicked.connect(self.duration)
        form.addRow("Duration", button)
        prev = self.paired(c, side)
        if prev:
            combo = QComboBox()
            for name, ratio in ALIGN.items():
                combo.addItem(name, ratio)
            index = combo.findData((c.audio_before if c.kind == "audio" else c.trans_in.get("before", 0.5)))
            if index < 0:
                combo.addItem("Custom Start", None)
                index = combo.count()-1
            combo.setCurrentIndex(index)
            combo.activated.connect(lambda i: self.change(c, frames, combo.itemData(i)))
            form.addRow("Alignment", combo)
        else:
            form.addRow("Alignment", QLabel("Clip Start" if side == "in" else "Clip End"))
        if c.kind != "audio":
            self._param_rows(form, c, side)
        layout.addLayout(form)
        layout.addWidget(CutDiagram(self))
        if side == "in" and self.cv.pr.transition_short(c):
            warning = QLabel("Insufficient media. Frames will repeat.")
            warning.setObjectName("ErrorText")
            layout.addWidget(warning)
        clear = QPushButton("Clear Transition")
        clear.clicked.connect(self.remove)
        layout.addWidget(clear, 0, Qt.AlignmentFlag.AlignLeft)
        layout.addStretch(1)
