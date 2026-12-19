"""Keyboard shortcuts: every menu command (and every tool) has a shortcut and an alternate, both editable in
Edit > Keyboard Shortcuts… A key used by another command is refused; changes can be undone one by one.
Settings key "shortcuts": JSON {command id: [shortcut, alternate]} for the commands changed from the defaults."""
from __future__ import annotations

import json

from PyQt6.QtCore import Qt, QObject, QEvent
from PyQt6.QtGui import QAction, QKeySequence
from PyQt6.QtWidgets import (QApplication, QComboBox, QPlainTextEdit, QTextEdit, QAbstractSpinBox, QAbstractItemView, QDialog, QDialogButtonBox, QHBoxLayout, QHeaderView, QKeySequenceEdit,
                             QLabel, QLineEdit, QMessageBox, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout,
                             QWidget)

from .recent import settings


def norm(seq) -> str:
    """A key sequence as portable text ("Ctrl+Shift+Z"); "" for none."""
    if not seq:
        return ""
    ks = seq if isinstance(seq, QKeySequence) else QKeySequence(seq)
    return ks.toString(QKeySequence.SequenceFormat.PortableText)


def native(seq: str) -> str:
    return QKeySequence(seq).toString(QKeySequence.SequenceFormat.NativeText) if seq else ""


SCOPES = ("Application","Timeline","Project","Source Monitor","Program Monitor","Effect Controls","Text")


class PanelKeys(QObject):
    """Claim local bindings before Qt dispatches a window shortcut."""
    def __init__(self, win):
        super().__init__(win)
        self.win = win
        self.sync()

    def sync(self):
        app = QApplication.instance()
        app.removeEventFilter(self)
        if self.win.shortcut_reg.panels:
            app.installEventFilter(self)

    def scope(self, widget):
        w = self.win
        if not widget or QApplication.activeModalWidget() or QApplication.activePopupWidget():
            return None
        roots = (("Project",[w.project_panel,*w.bin_panels]), ("Timeline",[w.timeline_panel]),
                 ("Source Monitor",[w.source]), ("Program Monitor",[w.program]),
                 ("Effect Controls",[w.effect_controls]), ("Text",[w.text_panel,w.captions]))
        while widget and widget is not w:
            if isinstance(widget,(QLineEdit,QTextEdit,QPlainTextEdit,QAbstractSpinBox,QKeySequenceEdit,QComboBox,QDialog)):
                return None
            for name,widgets in roots:
                if widget in widgets:
                    return name
            widget=widget.parentWidget()
        return None

    def eventFilter(self, obj, event):
        if event.type() not in (QEvent.Type.ShortcutOverride,QEvent.Type.KeyPress):
            return False
        if not self.win.shortcut_reg.panels or obj is not QApplication.focusWidget():
            return False
        reg=self.win.shortcut_reg
        bindings=reg.panels.get(self.scope(obj))
        if not bindings:
            return False
        key=norm(QKeySequence(event.keyCombination()))
        for cid,pair in bindings.items():
            if key and key in pair:
                action=reg.items[cid][0]
                event.accept()
                if event.type()==QEvent.Type.KeyPress and action.isEnabled() and (
                        not event.isAutoRepeat() or action.autoRepeat()):
                    action.trigger()
                return True
        return False


class Registry:
    """The editable commands of a window: id -> (QAction, label, default [shortcut, alternate])."""

    def __init__(self):
        self.items: dict[str, tuple] = {}
        self.panels = {}

    def add(self, cid: str, action: QAction, label: str):
        keys = [norm(k) for k in action.shortcuts()][:2]
        self.items[cid] = (action, label, (keys + ["", ""])[:2])

    def add_menu(self, menu, path=""):
        """Every action of a menu tree; id = "Menu/Sub/Command" (ampersands and ellipses dropped)."""
        clean = lambda t: t.replace("&", "").replace("…", "").strip()
        for a in menu.actions():
            if a.isSeparator() or not a.text():
                continue
            if a.menu() is not None:
                if getattr(a.menu(), "_dynamic", False):
                    continue
                self.add_menu(a.menu(), f"{path}{clean(a.text())}/")
            else:
                cid = path + clean(a.text())
                if cid not in self.items:
                    self.add(cid, a, f"{path.replace('/', ' › ')}{clean(a.text())}")

    def current(self) -> dict:
        return {cid: ([norm(k) for k in a.shortcuts()][:2] + ["", ""])[:2] for cid, (a, _, _) in self.items.items()}

    def defaults(self) -> dict:
        return {cid: list(d) for cid, (_, _, d) in self.items.items()}

    def apply(self, mapping: dict):
        for cid, pair in mapping.items():
            if cid in self.items:
                self.items[cid][0].setShortcuts([QKeySequence(k) for k in pair if k])

    def load(self):
        """Apply the user's saved shortcuts over the defaults (unknown or clashing entries are skipped)."""
        try:
            saved = json.loads(settings().value("shortcuts", "{}") or "{}")
        except (TypeError, ValueError):
            saved = {}
        mapping = self.defaults()
        mine = [cid for cid, pair in saved.items() if cid in mapping and isinstance(pair, list)]
        for cid in mine:
            mapping[cid] = ([str(k or "") for k in saved[cid]] + ["", ""])[:2]
        for cid in mine:                   # a saved key that now clashes (e.g. a new default): drop it
            for slot, k in enumerate(mapping[cid]):
                if k and self.conflict(mapping, cid, k, slot):
                    mapping[cid][slot] = ""
        self.apply(mapping)
        try:
            panels = json.loads(settings().value("panel_shortcuts", "{}"))
        except (ValueError, TypeError):
            panels = {}
        self.panels = {}
        for scope, rows in panels.items() if isinstance(panels,dict) else ():
            if scope not in SCOPES[1:] or not isinstance(rows,dict):
                continue
            scoped = {}
            for cid, pair in rows.items():
                if cid not in self.items or not isinstance(pair,list):
                    continue
                scoped[cid] = ["",""]
                for slot,k in enumerate(pair[:2]):
                    if isinstance(k,str) and k and not self.conflict(scoped,cid,norm(k),slot):
                        scoped[cid][slot] = norm(k)
            self.panels[scope]=scoped

    def save(self, mapping: dict):
        d = self.defaults()
        changed = {cid: pair for cid, pair in mapping.items() if cid in d and list(pair) != d[cid]}
        settings().setValue("shortcuts", json.dumps(changed))

    def conflict(self, mapping: dict, cid: str, key: str, slot: int) -> str | None:
        """Label of the command already using ``key`` (other than this command's own ``slot``), else None."""
        if not key:
            return None
        for other, pair in mapping.items():
            for s, k in enumerate(pair):
                if k == key and (other != cid or s != slot):
                    return self.items[other][1] if other in self.items else other
        return None


class ShortcutsDialog(QDialog):
    """Command | Shortcut | Alternate. Pick a row, press keys in a field; a key in use is refused with a
    message. Undo steps back through the changes; Reset restores the defaults. OK applies and saves."""

    def __init__(self, reg: Registry, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Keyboard Shortcuts")
        self.resize(720, 560)
        self.reg = reg
        self.map = reg.current()
        self.undo_stack = []
        self.quiet = False          # tests: no message boxes
        self.last_conflict = None
        self.last_reassigned = None
        v = QVBoxLayout(self)
        self.maps = {"Application": self.map}
        for scope in SCOPES[1:]:
            self.maps[scope] = {cid:list(reg.panels.get(scope,{}).get(cid,["",""])) for cid in reg.items}
        self.scope = QComboBox()
        self.scope.addItems(SCOPES)
        self.scope.currentTextChanged.connect(self.change_scope)
        v.addWidget(self.scope)
        self.winner = QLabel()
        self.winner.setWordWrap(True)
        v.addWidget(self.winner)
        self.search = QLineEdit()
        self.search.setPlaceholderText("Search commands or keys…")
        self.search.textChanged.connect(self.fill)
        v.addWidget(self.search)
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["Command", "Shortcut", "Alternate"])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.table.setColumnWidth(1, 150)
        self.table.setColumnWidth(2, 150)
        self.table.verticalHeader().setVisible(False)
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SelectionMode.SingleSelection)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.currentCellChanged.connect(lambda *_: self._load_editors())
        v.addWidget(self.table, 1)
        row = QHBoxLayout()
        self.cmd = QLabel("")
        self.cmd.setMinimumWidth(200)
        row.addWidget(self.cmd, 1)
        self.edits = []
        for slot, name in enumerate(("Shortcut", "Alternate")):
            row.addWidget(QLabel(name + ":"))
            ed = QKeySequenceEdit()
            try:
                ed.setMaximumSequenceLength(1)
            except AttributeError:
                pass
            ed.setFixedWidth(130)
            ed.editingFinished.connect(lambda s=slot: self._edited(s))
            row.addWidget(ed)
            clr = QPushButton("Clear")
            clr.clicked.connect(lambda _, s=slot: self.assign(self.current_id(), s, ""))
            row.addWidget(clr)
            self.edits.append(ed)
        v.addLayout(row)
        bottom = QHBoxLayout()
        self.undo_b = QPushButton("Undo")
        self.undo_b.setToolTip("Step back to the shortcut before the last change")
        self.undo_b.clicked.connect(self.undo)
        bottom.addWidget(self.undo_b)
        reset = QPushButton("Reset to Defaults")
        reset.clicked.connect(self.reset_defaults)
        bottom.addWidget(reset)
        bottom.addStretch(1)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        bottom.addWidget(bb)
        v.addLayout(bottom)
        self.fill()

    # ------------------------------------------------ table
    def change_scope(self, name):
        self.map = self.maps[name]
        self.fill()

    def describe(self, cid):
        scope = self.scope.currentText()
        lines = []
        for key in filter(None,self.map.get(cid,[])):
            winners = []
            for panel in SCOPES[1:] if scope=="Application" else [scope]:
                owner = next((c for c,p in self.maps[panel].items() if key in p), None)
                if owner:
                    default = next((c for c,p in self.maps["Application"].items() if key in p),None)
                    detail = f"{panel} → {self.reg.items[owner][1]}"
                    if default:
                        detail += f" (shadows {self.reg.items[default][1]})"
                    winners.append(detail)
            lines.append(native(key)+" · "+(", ".join(winners) or "Application → "+self.reg.items[cid][1]))
        return "   ".join(lines) or "Panel bindings take priority over application shortcuts."

    def fill(self, *_):
        q = self.search.text().strip().lower()
        cur = self.current_id()
        rows = [(cid, lab) for cid, (_, lab, _) in self.reg.items.items()
                if not q or q in lab.lower() or any(q in native(k).lower() for k in self.map[cid])]
        self.table.setRowCount(len(rows))
        for r, (cid, lab) in enumerate(rows):
            it = QTableWidgetItem(lab)
            it.setData(Qt.ItemDataRole.UserRole, cid)
            self.table.setItem(r, 0, it)
            for slot in (0, 1):
                k = self.map[cid][slot]
                cell = QTableWidgetItem(native(k))
                default = self.reg.items[cid][2][slot] if self.scope.currentIndex()==0 else ""
                if k != default:
                    f = cell.font()
                    f.setBold(True)
                    cell.setFont(f)
                    cell.setToolTip(f"Default: {native(default) or '(none)'}")
                self.table.setItem(r, 1 + slot, cell)
            if cid == cur:
                self.table.setCurrentCell(r, 0)
        self.undo_b.setEnabled(bool(self.undo_stack))
        self._load_editors()

    def row_of(self, cid):
        for r in range(self.table.rowCount()):
            if self.table.item(r, 0).data(Qt.ItemDataRole.UserRole) == cid:
                return r
        return -1

    def select(self, cid):
        r = self.row_of(cid)
        if r < 0:
            self.search.setText("")
            r = self.row_of(cid)
        self.table.setCurrentCell(r, 0)

    def current_id(self):
        it = self.table.item(self.table.currentRow(), 0) if self.table.currentRow() >= 0 else None
        return it.data(Qt.ItemDataRole.UserRole) if it is not None else None

    def _load_editors(self):
        cid = self.current_id()
        self.cmd.setText(self.reg.items[cid][1] if cid else "")
        self.winner.setText(self.describe(cid))
        for slot, ed in enumerate(self.edits):
            ed.blockSignals(True)
            ed.setKeySequence(QKeySequence(self.map[cid][slot]) if cid else QKeySequence())
            ed.setEnabled(cid is not None)
            ed.blockSignals(False)

    def _edited(self, slot):
        cid = self.current_id()
        if cid is not None:
            self.assign(cid, slot, norm(self.edits[slot].keySequence()))

    # ------------------------------------------------ changes
    def assign(self, cid, slot, key, take=False) -> str | None:
        """Set a shortcut. A key another command uses: named, and nothing changes unless ``take`` (or, asked,
        Reassign): then that command loses it, in the same Undo step. Returns the other command's label."""
        if cid is None:
            return None
        key = norm(key)
        other = self.reg.conflict(self.map, cid, key, slot)
        self.last_conflict = other
        self.last_reassigned = None
        if other and not take and not self.quiet:
            box = QMessageBox(QMessageBox.Icon.Warning, "Keyboard Shortcuts",
                              f"{native(key)} is already used by “{other}”.", parent=self)
            box.setInformativeText(f"Reassign it to “{self.reg.items[cid][1]}”? "
                                   f"“{other}” will have no {native(key)}.")
            again = box.addButton("Reassign", QMessageBox.ButtonRole.AcceptRole)
            box.addButton(QMessageBox.StandardButton.Cancel)
            box.exec()
            take = box.clickedButton() is again
        if other and not take:
            self._load_editors()
            return other
        if self.map[cid][slot] == key and not other:
            return None
        step = {cid: list(self.map[cid])}
        if other:
            for oid, pair in self.map.items():
                for s, k in enumerate(pair):
                    if k == key and (oid != cid or s != slot):
                        step.setdefault(oid, list(pair))
                        self.map[oid][s] = ""
            self.last_reassigned = other
        self.undo_stack.append((self.scope.currentText(),step))
        self.map[cid][slot] = key
        self.fill()
        if other and hasattr(self, "note"):
            self.note.setText(f"{native(key)} moved from “{other}”.")
        return other

    def undo(self):
        if not self.undo_stack:
            return
        scope,snap = self.undo_stack.pop()
        self.scope.setCurrentText(scope)
        for cid, pair in snap.items():
            self.map[cid] = list(pair)
        if len(snap) == 1:
            self.select(next(iter(snap)))
        self.fill()

    def reset_defaults(self):
        d = self.reg.defaults() if self.scope.currentIndex()==0 else {cid:["",""] for cid in self.map}
        if d == self.map:
            return
        self.undo_stack.append((self.scope.currentText(),self.map.copy()))
        self.map = self.maps[self.scope.currentText()] = d
        self.fill()

    def accept(self):
        self.reg.apply(self.maps["Application"])
        self.reg.save(self.maps["Application"])
        self.reg.panels = {scope:{cid:list(pair) for cid,pair in self.maps[scope].items() if any(pair)}
                           for scope in SCOPES[1:] if any(any(pair) for pair in self.maps[scope].values())}
        settings().setValue("panel_shortcuts", json.dumps(self.reg.panels))
        if getattr(self.parent(), "shortcut_reg", None) is self.reg:
            self.parent().panel_keys.sync()
        super().accept()


TEXT = """Every command's keys can be changed in Edit > Keyboard Shortcuts… (Ctrl+Alt+K).
Playback: Space • J / K / L • ← / → step • ↑ / ↓ edit points • Home / End
Marking: I / O • M marker • Tools: V A B N R C Y U P H Z T
Editing: Ctrl+K add edit • Q / W ripple trim previous / next to the playhead
File: Ctrl+I import • Ctrl+S save • Ctrl+M export"""


def show(parent):
    """Reference card (Home screen); the editor opens from the editor window."""
    QMessageBox.information(parent, "Keyboard Shortcuts", TEXT)
