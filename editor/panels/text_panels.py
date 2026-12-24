"""Essential Graphics (chữ, hình khối) và Captions (phụ đề)."""
from __future__ import annotations

from PyQt6.QtCore import QSize, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QFont
from PyQt6.QtWidgets import (QAbstractItemView, QCheckBox, QColorDialog, QComboBox, QDoubleSpinBox, QFontComboBox,
                             QFormLayout, QGridLayout, QHBoxLayout, QHeaderView, QInputDialog, QLabel, QListWidget,
                             QListWidgetItem, QMenu, QPlainTextEdit, QPushButton,
                             QScrollArea, QSpinBox, QTableWidget, QTableWidgetItem, QToolButton, QVBoxLayout, QWidget)

from .. import theme
from ..model import Clip
from ..session import Session
from ..timeline import fmt_tc


def color_button(get, set_, parent=None):
    b = QPushButton(parent)
    b.setFixedSize(46, 22)

    def paint():
        c = get()
        b.setStyleSheet(f"background:{c}; border:1px solid #555;")
        b.setToolTip(c)

    def pick():
        c = QColorDialog.getColor(QColor(get()), b, "Pick Color")
        if c.isValid():
            set_(c.name())
            paint()
    paint()
    b.clicked.connect(pick)
    b.repaint_color = paint
    return b


class _LayerList(QListWidget):
    """Layer rows; drag a row to change the stacking order."""

    def __init__(self, box):
        super().__init__()
        self.box = box
        self.setDragDropMode(QAbstractItemView.DragDropMode.InternalMove)
        self.setDefaultDropAction(Qt.DropAction.MoveAction)
        self.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)

    def dropEvent(self, e):
        cid = self.currentItem().data(Qt.ItemDataRole.UserRole) if self.currentItem() else None
        super().dropEvent(e)
        order = [self.item(i).data(Qt.ItemDataRole.UserRole) for i in range(self.count())]
        if cid in order:
            self.box.reorder(cid, order.index(cid))


class LayersBox(QWidget):
    """Essential Graphics > Layers: the text / shape layers at the playhead, top of the stack first.
    Click selects the clip; the eye hides / shows it (Clip > Enable); drag or use the arrows to restack;
    right-click to rename."""

    def __init__(self, session: Session):
        super().__init__()
        self.s = session
        self._sig = None
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 4, 0, 4)
        v.setSpacing(3)
        head = QHBoxLayout()
        title = QLabel("Layers")
        title.setObjectName("SubHeader")
        head.addWidget(title)
        head.addStretch(1)
        self.up = QToolButton()
        self.up.setIcon(theme.icon("up", 14, "#b8b8b8"))
        self.up.setToolTip("Bring Forward (move the layer up the stack)")
        self.down = QToolButton()
        self.down.setIcon(theme.icon("down", 14, "#b8b8b8"))
        self.down.setToolTip("Send Backward (move the layer down the stack)")
        self.up.clicked.connect(lambda: self.step(True))
        self.down.clicked.connect(lambda: self.step(False))
        head.addWidget(self.up)
        head.addWidget(self.down)
        v.addLayout(head)
        self.list = _LayerList(self)
        self.list.itemClicked.connect(self._clicked)
        self.list.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.list.customContextMenuRequested.connect(self._menu)
        v.addWidget(self.list)
        self.empty = QLabel("No text or shape layers at the playhead.")
        self.empty.setObjectName("Dim")
        v.addWidget(self.empty)
        session.playheadChanged.connect(lambda _: self.refresh())
        session.changed.connect(self.refresh)
        session.selectionChanged.connect(self.refresh)
        session.projectReset.connect(lambda: self.refresh(force=True))
        self.refresh(force=True)

    def layers(self):
        return self.s.graphic_layers()

    def refresh(self, force=False):
        layers = self.layers()
        sel = set(self.s.selected)
        sig = [(c.id, c.name, c.enabled, c.kind, c.shape, c.id in sel) for c in layers]
        if sig == self._sig and not force:
            return
        self._sig = sig
        self.list.blockSignals(True)
        self.list.clear()
        for c in layers:
            it = QListWidgetItem()
            it.setData(Qt.ItemDataRole.UserRole, c.id)
            it.setSizeHint(QSize(10, 26))
            self.list.addItem(it)
            self.list.setItemWidget(it, self._row(c))
            if c.id in sel:
                it.setSelected(True)
                self.list.setCurrentItem(it)
        self.list.blockSignals(False)
        self.list.setFixedHeight(26 * min(6, max(1, len(layers))) + 2 * self.list.frameWidth() + 2)
        self.list.setVisible(bool(layers))
        self.empty.setVisible(not layers)
        cur = self.current()
        idx = layers.index(cur) if cur in layers else -1
        self.up.setEnabled(idx > 0)
        self.down.setEnabled(0 <= idx < len(layers) - 1)

    def _row(self, c):
        w = QWidget()
        h = QHBoxLayout(w)
        h.setContentsMargins(4, 0, 4, 0)
        h.setSpacing(6)
        eye = QToolButton()
        eye.setObjectName("LayerEye")
        eye.setIcon(theme.icon("eye" if c.enabled else "eye_off", 14, "#c8c8c8" if c.enabled else "#6a6a6a"))
        eye.setToolTip("Hide layer" if c.enabled else "Show layer")
        eye.setAutoRaise(True)
        eye.setFixedSize(20, 20)
        eye.clicked.connect(lambda _, cid=c.id: self.toggle_visible(cid))
        h.addWidget(eye)
        ic = QLabel()
        key = "type" if c.kind == "text" else ("ellipse" if c.shape == "ellipse" else "rect")
        ic.setPixmap(theme.icon(key, 14, "#9ab").pixmap(14, 14))
        h.addWidget(ic)
        name = QLabel(c.name)
        name.setObjectName("LayerName")
        if not c.enabled:
            name.setStyleSheet("color:#777;")
        h.addWidget(name, 1)
        return w

    def current(self):
        c = self.s.primary()
        return c if c is not None and c.kind in self.s.GRAPHIC_KINDS else None

    def _clicked(self, it):
        cid = it.data(Qt.ItemDataRole.UserRole)
        if cid:
            self.s.select([cid])

    def toggle_visible(self, cid):
        c = self.s.project.clip(cid)
        if c is not None:
            c.enabled = not c.enabled
            self.s.commit()
            self.refresh(force=True)

    def step(self, up):
        c = self.current()
        if c is not None and self.s.move_layer(c.id, up):
            self.s.structure()
            self.refresh(force=True)

    def reorder(self, cid, new_index):
        """Drag-and-drop: move the layer until it sits at new_index (0 = top)."""
        layers = self.layers()
        ids = [c.id for c in layers]
        if cid not in ids:
            return
        moved = False
        for _ in range(len(ids)):
            i = [c.id for c in self.layers()].index(cid)
            if i == new_index:
                break
            if not self.s.move_layer(cid, i > new_index):
                break
            moved = True
        if moved:
            self.s.structure()
        self.refresh(force=True)

    def rename(self, cid, text=None):
        c = self.s.project.clip(cid)
        if c is None:
            return
        if text is None:
            text, ok = QInputDialog.getText(self, "Rename Layer", "Name:", text=c.name)
            if not ok:
                return
        c.label = text.strip()
        self.s.commit()
        self.refresh(force=True)

    def _menu(self, pos):
        it = self.list.itemAt(pos)
        if it is None:
            return
        cid = it.data(Qt.ItemDataRole.UserRole)
        c = self.s.project.clip(cid)
        m = QMenu(self)
        m.addAction("Rename…", lambda: self.rename(cid))
        m.addAction("Show Layer" if c and not c.enabled else "Hide Layer", lambda: self.toggle_visible(cid))
        m.addSeparator()
        self.s.select([cid])
        m.addAction("Bring Forward", lambda: self.step(True))
        m.addAction("Send Backward", lambda: self.step(False))
        m.exec(self.list.viewport().mapToGlobal(pos))


class EssentialGraphics(QScrollArea):
    newGraphic = pyqtSignal(str)

    def __init__(self, session: Session):
        super().__init__()
        self.s = session
        self.setWidgetResizable(True)
        session.selectionChanged.connect(self.rebuild)
        session.projectReset.connect(self.rebuild)
        self.layers = LayersBox(session)
        self.rebuild()

    def center_text(self, axis):
        changed = False
        for clip in self.targets("text"):
            if self.s.track_locked(clip.track_id) or any(
                    layer.get("locked") for layer in clip.graphic_layers):
                continue
            clip.set_value(axis, self.s.playhead, 0.5)
            changed = True
        if changed:
            self.s.commit(label="Center Text")

    def targets(self, kind=None):
        return [c for c in self.s.selected_clips() if c.kind in ((kind,) if kind else ("text", "shape"))]

    def _apply(self, attr, val):
        c0 = self.s.primary()
        for c in self.targets(c0.kind if c0 else None):
            if self.s.track_locked(c.track_id) or any(x.get("base") and x.get("locked") for x in c.graphic_layers):
                continue
            setattr(c, attr, val)
        self.s.live()

    def rebuild(self):
        body = QWidget()
        v = QVBoxLayout(body)
        v.setContentsMargins(10, 8, 10, 10)
        row = QHBoxLayout()
        for key, txt in (("text", "T  New Text"), ("rect", "▭  Rectangle"), ("ellipse", "◯  Ellipse")):
            b = QPushButton(txt)
            b.clicked.connect(lambda _, k=key: self.newGraphic.emit(k))
            row.addWidget(b)
        v.addLayout(row)
        v.addWidget(self.layers)          # persistent: re-parented into each rebuilt body
        self.layers.show()
        c = self.s.primary()
        if c is None or c.kind not in ("text", "shape"):
            lab = QLabel("Select a text or shape layer in the timeline to edit its style.\n\n"
                         "Tip: choose the Type tool (T) and click in the Program monitor to type directly.")
            lab.setWordWrap(True)
            lab.setObjectName("Dim")
            v.addWidget(lab)
            v.addStretch(1)
            self.setWidget(body)
            return
        f = QFormLayout()
        f.setLabelAlignment(Qt.AlignmentFlag.AlignRight)
        if c.kind == "text":
            align = QHBoxLayout()
            for title, axis in (("Center Horizontally", "pos_x"), ("Center Vertically", "pos_y")):
                button = QPushButton(title)
                button.clicked.connect(lambda _, a=axis: self.center_text(a))
                align.addWidget(button)
            v.addLayout(align)
        from .graphic_layers import LayerStack
        self.stack = LayerStack(self.s, c)
        self.stack.scopeChanged.connect(self.layers.setHidden)
        self.layers.setHidden(bool(c.graphic_layers))
        v.addWidget(self.stack)
        base = QLabel("Base Layer Style")
        base.setObjectName("SubHeader")
        base.setVisible(bool(c.graphic_layers))
        self.stack.scopeChanged.connect(base.setVisible)
        v.addWidget(base)
        v.addLayout(f)
        if c.kind == "text":
            pw = QDoubleSpinBox()
            pw.setRange(0,100)
            pw.setSpecialValueText("Point Text")
            pw.setSuffix(" %")
            pw.setValue(c.paragraph_width*100)
            pw.valueChanged.connect(lambda x: self._apply("paragraph_width", x/100))
            f.addRow("Paragraph Width", pw)
            te = QPlainTextEdit(c.text)
            te.setFixedHeight(64)
            te.textChanged.connect(lambda: self._apply("text", te.toPlainText()))
            f.addRow("Text", te)
            fc = QFontComboBox()
            fc.setCurrentFont(QFont(c.font_family))
            fc.currentFontChanged.connect(lambda font: self._apply("font_family", font.family()))
            f.addRow("Font", fc)
            row = QHBoxLayout()
            sz = QSpinBox()
            sz.setRange(6, 600)
            sz.setValue(c.font_size)
            sz.setKeyboardTracking(False)
            sz.valueChanged.connect(lambda x: self._apply("font_size", x))
            row.addWidget(sz)
            for attr, txt in (("bold", "B"), ("italic", "I")):
                b = QToolButton()
                b.setText(txt)
                b.setCheckable(True)
                b.setChecked(getattr(c, attr))
                fnt = b.font()
                fnt.setBold(attr == "bold")
                fnt.setItalic(attr == "italic")
                b.setFont(fnt)
                b.toggled.connect(lambda x, a=attr: self._apply(a, x))
                row.addWidget(b)
            row.addStretch(1)
            f.addRow("Font Size", row)
            v.addWidget(self._sec("Appearance"))
            g = QGridLayout()
            v.addLayout(g)
            g.addWidget(QLabel("Fill"), 0, 0)
            g.addWidget(color_button(lambda: self.s.primary().color, lambda x: self._apply("color", x)), 0, 1)
            gr = QCheckBox("Gradient")
            gr.setChecked(c.gradient)
            gr.toggled.connect(lambda x: self._apply("gradient", x))
            g.addWidget(gr, 0, 2)
            g.addWidget(color_button(lambda: self.s.primary().color2, lambda x: self._apply("color2", x)), 0, 3)
            g.addWidget(QLabel("Stroke"), 1, 0)
            g.addWidget(color_button(lambda: self.s.primary().outline_color, lambda x: self._apply("outline_color", x)), 1, 1)
            ow = QDoubleSpinBox()
            ow.setRange(0, 30)
            ow.setSingleStep(0.5)
            ow.setValue(c.outline_width)
            ow.setKeyboardTracking(False)
            ow.valueChanged.connect(lambda x: self._apply("outline_width", x))
            g.addWidget(ow, 1, 2, 1, 2)
            bgc = QCheckBox("Background")
            bgc.setChecked(c.bg_enabled)
            bgc.toggled.connect(lambda x: self._apply("bg_enabled", x))
            g.addWidget(bgc, 2, 0)
            g.addWidget(color_button(lambda: self.s.primary().bg_color, lambda x: self._apply("bg_color", x)), 2, 1)
            bo = QSpinBox()
            bo.setRange(0, 100)
            bo.setSuffix(" %")
            bo.setValue(int(c.bg_opacity * 100))
            bo.valueChanged.connect(lambda x: self._apply("bg_opacity", x / 100))
            g.addWidget(bo, 2, 2, 1, 2)
            v.addWidget(self._sec("Shadows"))
            for i, sh in enumerate(c.shadows):
                v.addLayout(self._shadow_row(i, sh))
            add = QPushButton("+ Add Shadow")
            add.clicked.connect(self._add_shadow)
            v.addWidget(add)
        else:
            cb = QComboBox()
            cb.addItem("Rectangle", "rect")
            cb.addItem("Ellipse", "ellipse")
            cb.setCurrentIndex(0 if c.shape == "rect" else 1)
            cb.currentIndexChanged.connect(lambda _: self._apply("shape", cb.currentData()))
            f.addRow("Shape", cb)
            for attr, lab, lo, hi, fac in (("shape_w", "Width", 1, 300, 100), ("shape_h", "Height", 1, 300, 100),
                                           ("radius", "Corner Radius", 0, 500, 1), ("stroke_width", "Stroke", 0, 50, 1)):
                sp = QDoubleSpinBox()
                sp.setRange(lo, hi)
                sp.setValue(getattr(c, attr) * fac)
                sp.setSuffix(" %" if fac == 100 else " px")
                sp.setKeyboardTracking(False)
                sp.valueChanged.connect(lambda x, a=attr, fa=fac: self._apply(a, x / fa))
                f.addRow(lab, sp)
            f.addRow("Fill Color", color_button(lambda: self.s.primary().fill, lambda x: self._apply("fill", x)))
            f.addRow("Stroke Color", color_button(lambda: self.s.primary().stroke_color,
                                              lambda x: self._apply("stroke_color", x)))
        v.addStretch(1)
        self.setWidget(body)

    def _sec(self, t):
        lab = QLabel(t)
        lab.setObjectName("SubHeader")
        return lab

    def _shadow_row(self, i, sh):
        row = QHBoxLayout()
        c = self.s.primary()

        def setk(k, x):
            for cc in self.targets("text"):
                if i < len(cc.shadows):
                    cc.shadows = [dict(s) for s in cc.shadows]
                    cc.shadows[i][k] = x
            self.s.live()
        row.addWidget(color_button(lambda: self.s.primary().shadows[i]["color"], lambda x: setk("color", x)))
        for k, lab, lo, hi, st in (("dx", "X", -50, 50, 1), ("dy", "Y", -50, 50, 1), ("blur", "Blur", 0, 40, 1),
                                   ("opacity", "Opacity", 0, 1, 0.05)):
            sp = QDoubleSpinBox()
            sp.setRange(lo, hi)
            sp.setSingleStep(st)
            sp.setDecimals(2 if k == "opacity" else 0)
            sp.setPrefix(lab + " ")
            sp.setValue(sh.get(k, 0))
            sp.setKeyboardTracking(False)
            sp.valueChanged.connect(lambda x, k=k: setk(k, x))
            row.addWidget(sp)
        rm = QToolButton()
        rm.setText("✕")
        rm.clicked.connect(lambda: self._remove_shadow(i))
        row.addWidget(rm)
        return row

    def _add_shadow(self):
        for c in self.targets("text"):
            c.shadows = list(c.shadows) + [{"color": "#000000", "dx": 4.0, "dy": 4.0, "blur": 6.0, "opacity": 0.75}]
        self.s.commit()
        self.rebuild()

    def _remove_shadow(self, i):
        for c in self.targets("text"):
            c.shadows = [s for j, s in enumerate(c.shadows) if j != i]
        self.s.commit()
        self.rebuild()


class CaptionsPanel(QWidget):
    importSrt = pyqtSignal()
    exportSrt = pyqtSignal()
    transcribe = pyqtSignal()

    def __init__(self, session: Session):
        super().__init__()
        self.s = session
        self._lock = False
        v = QVBoxLayout(self)
        v.setContentsMargins(6, 6, 6, 6)
        top = QHBoxLayout()
        for txt, fn in (("Speech to Text", self.transcribe.emit),
                        ("Import .srt", self.importSrt.emit), ("Export .srt", self.exportSrt.emit)):
            b = QPushButton(txt)
            b.clicked.connect(fn)
            top.addWidget(b)
        top.addStretch(1)
        v.addLayout(top)
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["Start", "End", "Text"])
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.Stretch)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setAlternatingRowColors(True)
        self.table.itemChanged.connect(self._edited)
        self.table.currentCellChanged.connect(self._goto)
        self.table.cellClicked.connect(self._goto)
        v.addWidget(self.table, 1)
        row = QHBoxLayout()
        b = QPushButton("+ Add Caption at Playhead")
        b.clicked.connect(self.add)
        row.addWidget(b)
        b = QPushButton("Delete Caption")
        b.clicked.connect(self.remove)
        row.addWidget(b)
        row.addStretch(1)
        v.addLayout(row)
        row = QHBoxLayout()
        for title, fn in (("Split at Playhead", self.split), ("Merge Next", self.merge),
                          ("Check Captions…", self.check_captions)):
            button = QPushButton(title)
            button.clicked.connect(fn)
            row.addWidget(button)
        v.addLayout(row)
        self.style_panel = QWidget()
        v = QVBoxLayout(self.style_panel)
        self.target_label = QLabel("Select a caption")
        v.addWidget(self.target_label)
        self.scope = QComboBox()
        self.scope.addItems(["Track Style", "Cue Override"])
        self.scope.currentIndexChanged.connect(self.sync_style)
        v.addWidget(self.scope)
        st = QHBoxLayout()
        st.addWidget(QLabel("Font"))
        self.font = QFontComboBox()
        self.font.setCurrentFont(QFont("Arial"))
        self.font.setMinimumContentsLength(8)
        self.font.setMinimumWidth(90)
        st.addWidget(self.font, 1)
        v.addLayout(st)
        st = QHBoxLayout()      # second row: keeps the panel narrow enough for small screens
        self.size = QSpinBox()
        self.size.setRange(10, 200)
        self.size.setValue(52)
        st.addWidget(self.size)
        self._color = "#ffffff"
        self.cbtn = color_button(lambda: self._color, lambda x: setattr(self, "_color", x))
        st.addWidget(self.cbtn)
        self.bg = QCheckBox("Background")
        self.bg.setChecked(True)
        st.addWidget(self.bg)
        v.addLayout(st)
        st = QHBoxLayout()
        self.ypos = QSpinBox()
        self.ypos.setRange(5, 95)
        self.ypos.setValue(88)
        self.ypos.setPrefix("Y ")
        self.ypos.setSuffix(" %")
        st.addWidget(self.ypos)
        st.addStretch(1)
        b = QPushButton("Apply")
        b.clicked.connect(self.apply_style)
        st.addWidget(b)
        v.addLayout(st)
        clear = QPushButton("Reset Cue to Track Style")
        clear.clicked.connect(self.reset_cue)
        v.addWidget(clear)
        v.addStretch()
        session.selectionChanged.connect(self.selection)
        session.playheadChanged.connect(self.follow)
        for sig in (session.projectReset, session.structureChanged):
            sig.connect(self.reload)
        session.changed.connect(self._maybe_reload)
        self._count = -1
        self.reload()

    def check_captions(self):
        from .caption_check import CaptionCheck
        dialog = CaptionCheck(self.s, self)
        cue = self.current()
        if cue:
            dialog.track.setCurrentIndex(dialog.track.findData([cue.track_id]))
        dialog.exec()
        dialog.deleteLater()

    def captions(self) -> list[Clip]:
        ids = {t.id for t in self.s.project.tracks_of("caption")}
        return sorted((c for c in self.s.project.clips if c.track_id in ids), key=lambda c: c.start)

    def _maybe_reload(self):
        caps = self.captions()
        sig = sum(hash((c.id, round(c.start, 3), round(c.duration, 3), c.text)) for c in caps)
        if sig != self._count:
            self.reload()

    def reload(self):
        caps = self.captions()
        self._count = sum(hash((c.id, round(c.start, 3), round(c.duration, 3), c.text)) for c in caps)
        self._lock = True
        self._cues = caps
        self.table.setRowCount(len(caps))
        fps = self.s.project.fps
        for i, c in enumerate(caps):
            for j, val in enumerate((fmt_tc(c.start, fps), fmt_tc(c.end, fps), c.text)):
                it = QTableWidgetItem(val)
                it.setData(Qt.ItemDataRole.UserRole, c.id)
                self.table.setItem(i, j, it)
        self._lock = False
        self.table.resizeRowsToContents()
        self.selection()

    def current(self):
        it = self.table.item(self.table.currentRow(), 0)
        return self.s.project.clip(it.data(Qt.ItemDataRole.UserRole)) if it else None

    def highlight(self, c):
        if self._lock or self.table.state() == QAbstractItemView.State.EditingState:
            return
        self._lock = True
        try:
            row = next((i for i in range(self.table.rowCount()) if c and
                        self.table.item(i, 0).data(Qt.ItemDataRole.UserRole) == c.id), -1)
            if self.table.currentRow() != row:
                self.table.setCurrentCell(row, 2)
        finally:
            self._lock = False

    def selection(self):
        c = self.s.primary()
        if c and self.s.project.track(c.track_id) and self.s.project.track(c.track_id).kind == "caption":
            self.highlight(c)
        self.sync_style()

    def follow(self, t):
        if not self.isVisible() or self._lock:
            return
        c = self.current()
        if c and c.start <= t < c.end:
            return
        active = next((x for x in self._cues if x.start <= t < x.end), None)
        if active is None and c is None:
            return
        self.highlight(active)
        self.sync_style()

    def _parse(self, s: str) -> float | None:
        try:
            parts = [float(x) for x in s.replace(",", ".").split(":")]
            fps = self.s.project.fps
            if len(parts) == 4:
                return parts[0] * 3600 + parts[1] * 60 + parts[2] + parts[3] / fps
            if len(parts) == 3:
                return parts[0] * 3600 + parts[1] * 60 + parts[2]
            if len(parts) == 2:
                return parts[0] * 60 + parts[1]
            return parts[0]
        except ValueError:
            return None

    def _edited(self, it: QTableWidgetItem):
        if self._lock:
            return
        c = self.s.project.clip(it.data(Qt.ItemDataRole.UserRole))
        if c is None:
            return
        if self.s.track_locked(c.track_id):
            self.reload()
            return
        if it.column() == 2:
            c.text = it.text()
        else:
            t = self._parse(it.text())
            if t is not None:
                if it.column() == 0 and t < c.end - 0.05:
                    c.duration = c.end - t
                    c.start = t
                elif it.column() == 1 and t > c.start + 0.05:
                    c.duration = t - c.start
        self.s.commit()

    def _goto(self, row, col, *_):
        if self._lock or row < 0:
            return
        it = self.table.item(row, 0)
        if it is None:
            return
        c = self.s.project.clip(it.data(Qt.ItemDataRole.UserRole))
        if c:
            self.s.select([c.id])
            self.s.set_playhead(c.start)

    def caption_track(self):
        trs = self.s.project.tracks_of("caption")
        if trs:
            return trs[0]
        from ..model import Track
        t = Track("caption", "Captions")
        self.s.project.tracks.insert(0, t)
        return t

    def new_caption(self, start, dur, text, tr=None) -> Clip:
        tr = tr or self.caption_track()
        style = tr.caption_style or dict(font_family="Arial", font_size=52, color="#ffffff",
                                         bg_enabled=True, pos_y=.88, outline_width=0.)
        return Clip("text", tr.id, start, dur, text=text, **style)

    def split(self):
        from ..model import MIN_CLIP
        c = self.current()
        t = round(self.s.playhead*self.s.project.rate)/self.s.project.rate
        if not c or self.s.track_locked(c.track_id) or not c.start+MIN_CLIP <= t <= c.end-MIN_CLIP:
            self.s.message.emit("Place the playhead inside an unlocked caption.", 3000)
            return
        right = self.s._split_clip(c, t)
        lines = c.text.splitlines()
        if len(lines) > 1:
            c.text, right.text = lines[0], "\n".join(lines[1:])
        else:
            words = c.text.split()
            if len(words) > 1:
                i = len(words)//2
                c.text, right.text = " ".join(words[:i]), " ".join(words[i:])
        self.s.select([right.id])
        self.s.structure()

    def merge(self):
        c = self.current()
        if not c or self.s.track_locked(c.track_id):
            return
        following = next((x for x in self.captions() if x.track_id == c.track_id and x.start > c.start), None)
        if not following:
            self.s.message.emit("No next caption on this track.", 3000)
            return
        if c.text != following.text:
            c.text += "\n" + following.text
        c.duration = max(c.end, following.end) - c.start
        self.s.project.clips.remove(following)
        self.s.select([c.id])
        self.s.structure()

    def add(self):
        t = self.s.playhead
        current = self.current()
        tr = self.s.project.track(current.track_id) if current else self.caption_track()
        if self.s.track_locked(tr.id) or any(c.start <= t < c.end for c in self.s.project.clips_on(tr.id)):
            self.s.message.emit("Caption track is locked or occupied.", 2500)
            return
        if not self.s.project.is_free(tr.id, t, 2.0):
            nxt = min((c.start for c in self.s.project.clips_on(tr.id) if c.start > t), default=t + 2.0)
            if nxt - t < 0.3:
                self.s.message.emit("There is already a caption here.", 2500)
                return
        c = self.new_caption(t, 2.0, "Caption text", tr)
        nxt = min((x.start for x in self.s.project.clips_on(tr.id) if x.start > t), default=None)
        if nxt is not None:
            c.duration = min(c.duration, nxt - t)
        self.s.project.clips.append(c)
        self.s.select([c.id])
        self.s.structure()

    def remove(self):
        rows = sorted({i.row() for i in self.table.selectedItems()})
        ids = [self.table.item(r, 0).data(Qt.ItemDataRole.UserRole) for r in rows]
        ids = [i for i in ids if not self.s.track_locked(self.s.project.clip(i).track_id)]
        if ids:
            self.s.delete(ids)

    fields = ("font_family", "font_size", "color", "bg_enabled", "outline_width", "pos_y")

    def sync_style(self, *_):
        c = self.current()
        self.style_panel.setEnabled(bool(c and not self.s.track_locked(c.track_id)))
        if not c:
            self.target_label.setText("Select a caption")
            return
        tr = self.s.project.track(c.track_id)
        self.target_label.setText(tr.name + (" · Override" if c.caption_overrides else ""))
        values = tr.caption_style if self.scope.currentIndex() == 0 else {}
        self.font.setCurrentFont(QFont(values.get("font_family", c.font_family)))
        self.size.setValue(round(values.get("font_size", c.font_size)))
        self._color = values.get("color", c.color)
        self.cbtn.repaint_color()
        self.bg.setChecked(values.get("bg_enabled", c.bg_enabled))
        self.ypos.setValue(round(values.get("pos_y", c.pos_y)*100))

    def apply_style(self):
        c = self.current()
        if not c or self.s.track_locked(c.track_id):
            return
        tr = self.s.project.track(c.track_id)
        style = dict(font_family=self.font.currentFont().family(), font_size=self.size.value(),
                     color=self._color, bg_enabled=self.bg.isChecked(),
                     outline_width=0 if self.bg.isChecked() else 2.5, pos_y=self.ypos.value()/100)
        if self.scope.currentIndex():
            if not tr.caption_style:
                tr.caption_style = {k:getattr(c, k) for k in self.fields}
            c.caption_overrides = [k for k,v in style.items() if tr.caption_style[k] != v]
            for k, v in style.items():
                setattr(c, k, v)
        else:
            tr.caption_style = style
            for cue in self.s.project.clips_on(tr.id):
                for k, v in style.items():
                    if k not in cue.caption_overrides:
                        setattr(cue, k, v)
        self.s.commit()
        self.sync_style()

    def reset_cue(self):
        c = self.current()
        if c and not self.s.track_locked(c.track_id):
            for k, v in self.s.project.track(c.track_id).caption_style.items():
                setattr(c, k, v)
            c.caption_overrides = []
            self.s.commit()
            self.sync_style()
