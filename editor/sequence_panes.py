"""Sequence tab dragging and a second Timeline view."""
import copy

from PyQt6.QtCore import QEvent, QPoint, QRect, QSize, Qt, QTimer
from PyQt6.QtGui import QMouseEvent
from PyQt6.QtWidgets import QApplication, QLabel, QMenu, QSplitter, QTabBar, QVBoxLayout, QWidget


class SequenceTabs(QTabBar):
    def __init__(self, panel):
        super().__init__(panel)
        self.panel = panel
        self.press = None
        self.ghost = None

    def minimumTabSizeHint(self, index):
        return QSize(32, super().minimumTabSizeHint(index).height())

    def minimumSizeHint(self):
        return QSize(0, super().minimumSizeHint().height())

    def mousePressEvent(self, e):
        i = self.tabAt(e.pos())
        if e.button() == Qt.MouseButton.LeftButton and i >= 0:
            self.setFocus()
            self.press = self.tabData(i), e.globalPosition().toPoint(), self.tabText(i)
            e.accept()
            return
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        if not self.press:
            return super().mouseMoveEvent(e)
        sid, start, name = self.press
        pt = e.globalPosition().toPoint()
        if self.ghost is None:
            if (pt-start).manhattanLength() < QApplication.startDragDistance():
                return
            self.ghost = QLabel(name, self.window())
            self.ghost.setStyleSheet("background:#243a52;color:white;border:1px solid #409cff;padding:5px 10px")
            self.ghost.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
            self.ghost.adjustSize()
            self.ghost.show()
            self.ghost.raise_()
        self.ghost.move(self.window().mapFromGlobal(pt)+QPoint(9, 22))
        if self.panel.panes:
            self.panel.panes.tab_drag(self, sid, pt, False)

    def cancel(self):
        self.press = None
        if self.ghost:
            self.ghost.hide()
            self.ghost.deleteLater()
            self.ghost = None
        if self.panel.panes:
            self.panel.panes.hint.hide()

    def mouseReleaseEvent(self, e):
        if not self.press or e.button() != Qt.MouseButton.LeftButton:
            return super().mouseReleaseEvent(e)
        sid = self.press[0]
        dragged = self.ghost is not None
        self.cancel()
        if self.panel.panes:
            if dragged:
                self.panel.panes.tab_drag(self, sid, e.globalPosition().toPoint(), True)
            else:
                self.panel.panes.activate(sid)
        elif not dragged:
            self.panel.s.switch_sequence(sid)

    def keyPressEvent(self, e):
        if e.key() == Qt.Key.Key_Escape and self.press:
            self.cancel()
            return
        super().keyPressEvent(e)

    def mouseDoubleClickEvent(self, e):
        self.mousePressEvent(e)


class SequencePanes(QSplitter):
    """Keep exactly one writable Project and one history.

    The second canvas paints unpacked copies of the parked tracks. On focus
    the live editor moves into that slot *before* handling the first press.
    No edits or undo operations are performed on the parked copy.
    """
    def __init__(self, panel):
        super().__init__(Qt.Orientation.Horizontal)
        self.setChildrenCollapsible(False)
        self.setHandleWidth(6)
        self.live = panel
        panel.panes = self
        self.s = panel.s
        self.current = self.s.project.seq_id
        self.other = self.shadow = None
        self.order = []
        self.primary = self.box(panel)
        self.hint = QLabel(panel)
        self.hint.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
        self.hint.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.hint.hide()
        self.s.projectOpened.connect(self.reset)
        self.s.projectReset.connect(self.refresh)
        self.s.sequencesChanged.connect(self.refresh)
        panel.canvas.installEventFilter(self)
        self.forward = None

    def box(self, panel):
        box = QWidget()
        layout = QVBoxLayout(box)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(panel, 1)
        panel.setMinimumSize(1, 1)
        box.setMinimumSize(1, 1)
        self.addWidget(box)
        return box

    def ordered(self, metas):
        if not self.order:
            return metas
        rank = {sid:i for i,sid in enumerate(self.order)}
        return sorted(metas, key=lambda m: rank.get(m["id"], len(rank)))

    def reset(self):
        self.order.clear()
        self.join()

    def activate(self, sid):
        if sid != self.s.project.seq_id:
            self.s.switch_sequence(sid)
        self.live.canvas.setFocus()

    def add_actions(self, menu, sid):
        if len(self.open_ids()) > 1:
            sub = menu.addMenu("Split Timeline")
            for edge in ("Left", "Right", "Top", "Bottom"):
                sub.addAction(edge, lambda checked=False, e=edge: self.split(sid, e))
        if self.other:
            menu.addAction("Join Timelines", self.join)

    def open_ids(self):
        return [m["id"] for m in self.ordered(self.s.project.visible_seqs())
                if m["id"] not in self.s.closed_tabs]

    def make_shadow(self):
        from .timeline import TimelinePanel
        from .session import Session
        meter = QWidget()
        meter.setFixedWidth(self.live.window().meter.width())
        panel = self.shadow = TimelinePanel(Session(), self.live.canvas.assets, meter)
        self.secondary = self.box(panel)
        self.secondary.layout().insertWidget(0, panel.seq_tabs)
        panel.panes = self
        panel.seq_tabs.tabCloseRequested.disconnect()
        panel.seq_tabs.tabCloseRequested.connect(
            lambda _: QTimer.singleShot(0, lambda sid=self.other: self.s.close_tab(sid)))
        panel.seq_tabs.customContextMenuRequested.disconnect()
        panel.seq_tabs.customContextMenuRequested.connect(self.shadow_menu)
        panel.canvas.setAcceptDrops(False)
        panel.canvas.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        for widget in panel.findChildren(QWidget):
            if (widget is not panel.seq_tabs and not panel.seq_tabs.isAncestorOf(widget)
                    and widget not in (panel.hbar, panel.track_sa.verticalScrollBar())):
                widget.installEventFilter(self)
        self.live.canvas.assets.updated.connect(lambda _: panel.canvas.update())
        panel.seq_tabs.setToolTip("Click to edit. Drag to the other tab bar to join.")
        self.s.toolChanged.connect(panel.s.set_tool)

    def shadow_menu(self, pos):
        menu = QMenu(self)
        self.add_actions(menu, self.other)
        menu.addAction("Close", lambda: self.s.close_tab(self.other))
        menu.exec(self.shadow.seq_tabs.mapToGlobal(pos))

    def split(self, sid, edge):
        ids = self.open_ids()
        if sid not in ids or len(ids) < 2:
            return
        parked = self.current if sid != self.current else self.other or next(i for i in ids if i != sid)
        self.activate(sid)
        if not self.shadow:
            self.make_shadow()
        if not self.other:
            self.title = self.live.seq_tabs.parentWidget()
            self.primary.layout().insertWidget(0, self.live.seq_tabs)
            self.live.seq_tabs.show()
        self.other = parked
        self.live.seq_tabs.setStyleSheet(
            "QTabBar#SequenceTabs::tab:selected {color:#64b5ff;border-bottom:2px solid #369aff;}")
        self.secondary.show()
        self.setOrientation(Qt.Orientation.Horizontal if edge in ("Left", "Right") else Qt.Orientation.Vertical)
        self.insertWidget(0, self.primary if edge in ("Left", "Top") else self.secondary)
        self.setSizes([1000, 1000])
        self.refresh()
        self.live.refresh_tabs()
        QTimer.singleShot(0, self.fit_both)

    def fit_both(self):
        if self.other:
            for panel in (self.live, self.shadow):
                panel.canvas.zoom_fit()
                panel.center_tracks()

    def join(self):
        if not self.other:
            return
        self.other = self.forward = None
        self.shadow.s.project = type(self.s.project)()
        self.shadow.canvas.refresh_intervals()
        self.secondary.hide()
        self.live.seq_tabs.setStyleSheet("")
        self.title.layout().insertWidget(0, self.live.seq_tabs)
        self.live.seq_tabs.show()
        self.live.refresh_tabs()
        self.hint.hide()

    def refresh(self):
        pr = self.s.project
        previous, self.current = self.current, pr.seq_id
        if not self.other:
            return
        if self.other == self.current:
            self.other = previous
            sizes = self.sizes()
            self.insertWidget(0, self.widget(1))
            self.setSizes(sizes)
            a, b = self.live, self.shadow
            for attr in ("pps", "offset"):
                x, y = getattr(a.canvas, attr), getattr(b.canvas, attr)
                setattr(a.canvas, attr, y)
                setattr(b.canvas, attr, x)
            a._anchor, b._anchor = b._anchor, a._anchor
            a._apply_view()
            a.sync_scroll()
        if self.other not in self.open_ids() or self.other not in pr.packed:
            self.join()
            return
        # Read the packed data afresh after undo, project changes and switching.
        panel = self.shadow
        view = copy.copy(pr)
        view.packed = dict(pr.packed)
        view._unpack(view.packed.pop(self.other))
        view.seq_id = self.other
        panel.s.project = view
        panel.s.playhead = self.s._playheads.get(self.other, 0.)
        panel.s.selected = []
        panel.s.offline = self.s.offline.copy()
        panel.s.set_tool(self.s.tool)
        panel.btn_link.setChecked(self.s.linked_selection)
        panel.btn_snap.setChecked(self.s.snapping)
        panel.s.restoring = True
        panel.s.projectReset.emit()
        panel.s.restoring = False
        panel.s.playheadChanged.emit(panel.s.playhead)
        panel.s.closed_tabs = set(pr.sequence_ids()) - {self.other}
        panel.refresh_tabs()
        panel._apply_view()
        self.live.refresh_tabs()

    def indicate(self, rect, text, ok=True, *, tab=False):
        color = "#369aff" if ok else "#f16f62"
        bg = "#184575" if tab else "rgba(30,95,156,55)"
        self.hint.setStyleSheet(f"color:white;background:{bg};border:2px solid {color}")
        self.hint.setText(text)
        self.hint.setParent(self.window())
        rect.moveTopLeft(self.mapTo(self.window(), rect.topLeft()))
        self.hint.setGeometry(rect)
        self.hint.show()
        self.hint.raise_()

    def tab_drag(self, bar, sid, pt, drop):
        self.hint.hide()
        for tabs in ([self.live.seq_tabs, self.shadow.seq_tabs] if self.other else [self.live.seq_tabs]):
            local = tabs.mapFromGlobal(pt)
            if not tabs.rect().contains(local):
                continue
            i = tabs.tabAt(local)
            if not drop:
                if bar is not tabs or (i >= 0 and tabs.tabData(i) != sid):
                    rect = tabs.tabRect(i).intersected(tabs.rect()) if i >= 0 else tabs.rect()
                    rect.moveTopLeft(self.mapFromGlobal(tabs.mapToGlobal(rect.topLeft())))
                    self.indicate(rect, "Join" if bar is not tabs else "Reorder", tab=True)
                return
            if bar is not tabs:
                self.join()
                self.activate(sid)
            else:
                ids = self.open_ids()
                target = tabs.tabData(i) if i >= 0 else ids[-1]
                if sid in ids and target in ids:
                    dest = ids.index(target)
                    ids.remove(sid)
                    ids.insert(dest, sid)
                    self.order = ids
                    self.live.refresh_tabs()
            return
        q = self.mapFromGlobal(pt)
        if not self.rect().contains(q) or len(self.open_ids()) < 2:
            return
        x, y = q.x()/self.width(), q.y()/self.height()
        distances = {"Left": x, "Right": 1-x, "Top": y, "Bottom": 1-y}
        edge = min(distances, key=distances.get)
        rect = self.rect()
        if distances[edge] > .14:
            if not self.other:
                return
            if drop:
                self.join()
                self.activate(sid)
            else:
                self.indicate(rect, "Join Timelines")
            return
        if drop:
            self.split(sid, edge)
            return
        if edge in ("Left", "Right"):
            rect.setWidth(self.width()//2)
            if edge == "Right":
                rect.moveRight(self.width()-1)
        else:
            rect.setHeight(self.height()//2)
            if edge == "Bottom":
                rect.moveBottom(self.height()-1)
        self.indicate(rect, "Split " + edge)

    def cross_drag(self, event):
        from .timeline import HEADER_W, RULER_H
        src, dst = self.live.canvas, self.shadow.canvas
        drag = src._drag
        if not drag or drag["mode"] != "move":
            return False
        if event.type() == QEvent.Type.MouseButtonRelease and not drag["moved"]:
            return False
        pt = src.mapToGlobal(event.pos())
        local = dst.mapFromGlobal(pt)
        if not self.secondary.rect().contains(self.secondary.mapFromGlobal(pt)):
            self.hint.hide()
            return False
        drag["moved"] = True
        src._restore(drag)
        src.drop_temp_track()
        src.refresh_intervals()
        src.update()
        track, y, h = dst.track_at(local.y())
        valid = (track and local.x() >= HEADER_W and local.y() >= dst.ruler_y()+RULER_H
                 and self.shadow.track_sa.viewport().rect().contains(
                     self.shadow.track_sa.viewport().mapFromGlobal(pt)))
        original = drag["orig"]
        clips = [original[i] for i in drag["ids"]]
        plan = self.s.transfer_plan(clips, original[drag["clip"]], dst.pr, track) if valid else None
        release = event.type() == QEvent.Type.MouseButtonRelease
        if release:
            self.hint.hide()
            src._drag = None
            src.unsetCursor()
            self.s.changed.emit()
        if not plan:
            if release:
                self.s.message.emit("Drop on matching unlocked tracks with room for every linked clip.", 3500)
            else:
                self.indicate(self.secondary.geometry(), "Unavailable track", False)
            return True
        offset = src.t_of(drag["x0"]) - min(c.start for c in clips)
        clock = dst.pr.clock
        time = max(0., clock.frame(dst.t_of(local.x())-offset) / clock.fps)
        if release:
            self.s.transfer_clips(self.other, plan, time,
                                  bool(event.modifiers() & Qt.KeyboardModifier.ControlModifier))
            self.live.canvas.setFocus()
        else:
            width = max(4, int((max(c.end for c in clips)-min(c.start for c in clips))*dst.pps))
            origin = dst.mapTo(self, QPoint(int(dst.x_of(time)), int(y)))
            self.indicate(QRect(origin, QSize(width, int(h))).intersected(self.secondary.geometry()), "Copy")
        return True

    def eventFilter(self, obj, event):
        if not self.other:
            return False
        t = event.type()
        if obj is self.live.canvas:
            if t in (QEvent.Type.MouseButtonRelease, QEvent.Type.KeyPress):
                self.forward = None
            if t == QEvent.Type.KeyPress and event.key() == Qt.Key.Key_Escape:
                self.hint.hide()
            if t in (QEvent.Type.MouseMove, QEvent.Type.MouseButtonRelease):
                return self.cross_drag(event)
            return False
        # The widget that received the initial press can retain Qt's mouse
        # grab even after changing slots. Forward the whole gesture.
        if t not in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseMove,
                     QEvent.Type.MouseButtonRelease, QEvent.Type.MouseButtonDblClick):
            return False
        pos = event.globalPosition()
        if t in (QEvent.Type.MouseButtonPress, QEvent.Type.MouseButtonDblClick):
            canvas = obj is self.shadow.canvas
            self.activate(self.other)
            self.forward = self.live.canvas if canvas else self.live.childAt(self.live.mapFromGlobal(pos.toPoint()))
        target = self.forward
        if not target:
            return False
        if t == QEvent.Type.MouseButtonRelease:
            self.forward = None
        point = target.mapFromGlobal(pos)
        QApplication.sendEvent(target, QMouseEvent(t, point, pos, event.button(), event.buttons(), event.modifiers()))
        return True
