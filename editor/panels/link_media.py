"""Link Media: find media files that were moved, renamed or deleted (Media Offline).

Opens by itself when a project with missing files is opened, and from the Project panel (right-click an
offline item > Link Media…). Each missing file can be located by hand (the others are then looked for in
the same folder), a whole folder can be searched by file name, files found next to the project are offered
straight away, and files nobody wants back can be removed from the project with their clips (undoable).
"""
from __future__ import annotations

import os

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor
from PyQt6.QtWidgets import (QAbstractItemView, QCheckBox, QDialog, QFileDialog, QHBoxLayout, QHeaderView, QLabel,
                             QMessageBox, QPushButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout)

from .. import theme

SEARCH_LIMIT = 40000        # files looked at per folder search (a whole drive would take too long)


def find_by_name(folder: str, names: set[str], limit: int = SEARCH_LIMIT) -> dict[str, str]:
    """Only unambiguous matches within the search budget."""
    ambiguous = set()
    want = {n.lower() for n in names}
    out: dict[str, str] = {}
    if not folder or not os.path.isdir(folder) or not want:
        return out
    seen = 0
    queue = [folder]
    while queue and seen < limit:
        cur = queue.pop(0)
        try:
            entries = sorted(os.scandir(cur), key=lambda e: e.name.lower())
        except OSError:
            continue
        for e in entries:
            seen += 1
            try:
                if e.is_dir(follow_symlinks=False):
                    if not e.name.startswith((".", "$")):
                        queue.append(e.path)
                elif e.name.lower() in want:
                    key = e.name.lower()
                    if key in out:
                        ambiguous.add(key)
                    out[key] = os.path.normpath(e.path)
            except OSError:
                pass
    return {} if queue else {k:v for k,v in out.items() if k not in ambiguous}


def nearest_existing(path: str) -> str:
    d = os.path.dirname(path)
    while d and not os.path.isdir(d):
        up = os.path.dirname(d)
        if up == d:
            return ""
        d = up
    return d


class LinkMediaDialog(QDialog):
    def __init__(self, win, paths: list[str] | None = None, on_open: bool = False):
        super().__init__(win)
        self.win = win
        self.s = win.s
        self.only = set(paths) if paths else None
        self.found: dict[str, str] = {}          # missing path -> file found for it (not linked yet)
        self.setWindowTitle("Link Media")
        self.resize(860, 420)
        v = QVBoxLayout(self)
        self.head = QLabel()
        self.head.setWordWrap(True)
        self.head.setTextFormat(Qt.TextFormat.RichText)
        v.addWidget(self.head)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["File Name", "Last Known Path", "Used", "Status"])
        self.tree.setRootIsDecorated(False)
        self.tree.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        h = self.tree.header()
        h.setSectionResizeMode(0, QHeaderView.ResizeMode.ResizeToContents)
        h.setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        h.setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        h.setSectionResizeMode(3, QHeaderView.ResizeMode.Stretch)
        self.tree.itemDoubleClicked.connect(lambda it, _c: self.locate(it.data(0, Qt.ItemDataRole.UserRole)))
        v.addWidget(self.tree, 1)
        self.auto = QCheckBox("Relink others automatically (look for the other missing files next to a located one)")
        self.auto.setChecked(True)
        v.addWidget(self.auto)
        row = QHBoxLayout()

        def btn(text, tip, fn):
            b = QPushButton(text)
            b.setToolTip(tip)
            b.clicked.connect(fn)
            row.addWidget(b)
            return b
        self.b_locate = btn("Locate…", "Show where the selected file is now", lambda: self.locate())
        from .folder_links import locate
        self.b_folder = btn("Locate Folder…", "Review matches before linking", lambda: self._folder(locate))
        self.b_search = btn("Search Folder…", "Look through a folder (and its subfolders) for the missing files "
                            "by name and link every one found", lambda: self.search())
        self.b_found = btn("Relink Found", "Link the files that were found next to the project", self.relink_found)
        row.addStretch(1)
        self.b_remove = btn("Remove Missing…", "Remove the missing files from the project, with every clip "
                            "that uses them (Edit > Undo brings them back)", lambda: self.remove_missing())
        self.b_keep = btn("Keep Offline", "Close: the clips stay red (Media Offline) until the files are found",
                          self.reject)
        v.addLayout(row)
        self.on_open = on_open
        if self.s.path:          # like Premiere's automatic search: the project's folder first
            self._look(os.path.dirname(self.s.path), link=False)
        self.refresh()

    # ------------------------------------------------ state
    def _folder(self, locate):
        if locate(self.win, self.missing(), False, self):
            self._done_if_empty()

    def missing(self) -> list[str]:
        off = sorted(self.s.offline, key=lambda p: os.path.basename(p).lower())
        return [p for p in off if self.only is None or p in self.only]

    def _name(self, path):
        m = self.s.project.media.get(path)
        return m.display if m is not None else os.path.basename(path)

    def refresh(self):
        miss = self.missing()
        self.found = {k: v for k, v in self.found.items() if k in miss and os.path.isfile(v)}
        sel = {it.data(0, Qt.ItemDataRole.UserRole) for it in self.tree.selectedItems()}
        self.tree.clear()
        for p in miss:
            n = self.s.project.clip_uses(p)
            st = f"Found: {self.found[p]}" if p in self.found else "Missing — moved, renamed or deleted"
            it = QTreeWidgetItem([self._name(p), p, f"{n} clip{'s' if n != 1 else ''}", st])
            it.setData(0, Qt.ItemDataRole.UserRole, p)
            it.setForeground(0, QColor("#ff6b5e"))
            it.setForeground(3, QColor("#6fd36f" if p in self.found else "#ff6b5e"))
            it.setToolTip(1, p)
            self.tree.addTopLevelItem(it)
            if p in sel:
                it.setSelected(True)
        if self.tree.currentItem() is None and self.tree.topLevelItemCount():
            self.tree.setCurrentItem(self.tree.topLevelItem(0))
        k = len(miss)
        if k:
            self.head.setText(
                f"<b>{k} media file{'s are' if k != 1 else ' is'} offline.</b> "
                f"{'They were' if k != 1 else 'It was'} moved, renamed or deleted after the project was saved. "
                f"Clips that use {'them' if k != 1 else 'it'} show as <span style='color:{theme.OFFLINE_RED};"
                "font-weight:bold'>Media Offline</span> (red) in the timeline and Program Monitor, play silent, and "
                "cannot be added to a sequence until the file is found.<br>"
                "Fix it with <b>Locate…</b> (double-click a row), <b>Search Folder…</b>, or <b>Remove Missing…</b>.")
        else:
            self.head.setText("<b>All media is online.</b>")
        self.b_found.setText(f"Relink Found ({len(self.found)})")
        self.b_found.setEnabled(bool(self.found))
        for b in (self.b_locate, self.b_search, self.b_remove):
            b.setEnabled(bool(k))
        self.b_keep.setText("Keep Offline" if k else "Close")

    def _done_if_empty(self):
        self.refresh()
        if not self.missing() and self.isVisible():
            self.accept()

    # ------------------------------------------------ actions
    def _look(self, folder: str, link: bool) -> int:
        """Search `folder` for the missing files by name; link them (or just offer them)."""
        miss = [p for p in self.missing() if link or p not in self.found]
        from collections import Counter
        from .media_links import identity
        counts = Counter(os.path.basename(p).lower() for p in self.s.project.media)
        miss = [p for p in miss if counts[os.path.basename(p).lower()] == 1]
        occupied = {identity(p): p for p in self.s.project.media}
        hits = find_by_name(folder, {os.path.basename(p) for p in miss})
        n = 0
        for p in miss:
            new = hits.get(os.path.basename(p).lower())
            if new is None or occupied.get(identity(new), p) != p:
                continue
            if link:
                n += bool(self.s.relink(p, new))
            else:
                self.found[p] = new
                n += 1
        return n

    def locate(self, path: str | None = None, new: str | None = None) -> bool:
        """Link one missing file to `new` (asks with a file dialog when not given)."""
        if path is None:
            it = self.tree.currentItem()
            if it is None:
                return False
            path = it.data(0, Qt.ItemDataRole.UserRole)
        if new is None:
            name = os.path.basename(path)
            start = os.path.dirname(next(iter(self.found.values()), "")) or nearest_existing(path)
            new, _ = QFileDialog.getOpenFileName(self, f"Where is \"{name}\"?", start,
                                                 f"{name} ({name});;All files (*.*)")
            if not new:
                return False
        from .media_links import identity
        if any(p != path and identity(p) == identity(new) for p in self.s.project.media):
            self.s.message.emit("File already assigned. Locate a separate source.", 5000)
            return False
        if not self.s.relink(path, new):
            return False
        n = 1
        if self.auto.isChecked():
            n += self._look(os.path.dirname(new), link=True)
            # the same layout one level up (e.g. the whole project folder was moved): try the parent too
            n += self._look(os.path.dirname(os.path.dirname(new)), link=True) if self.missing() else 0
        self.s.message.emit(f"Linked {n} media file{'s' if n != 1 else ''}.", 4000)
        self._done_if_empty()
        return True

    def search(self, folder: str | None = None) -> int:
        if folder is None:
            start = nearest_existing(self.missing()[0]) if self.missing() else ""
            folder = QFileDialog.getExistingDirectory(self, "Search for the missing files in", start)
            if not folder:
                return 0
        n = self._look(folder, link=True)
        self.s.message.emit(f"Found and linked {n} of the missing files in {folder}." if n
                            else f"None of the missing files are in {folder}.", 5000)
        self._done_if_empty()
        return n

    def relink_found(self) -> int:
        n = sum(1 for old, new in list(self.found.items()) if self.s.relink(old, new))
        self._done_if_empty()
        return n

    def remove_missing(self, paths: list[str] | None = None, confirm: bool = True) -> int:
        paths = paths or self.missing()
        if not paths:
            return 0
        if confirm and not confirm_remove(self, self.s, paths):
            return 0
        n = self.s.remove_media(paths)
        self.s.message.emit(f"Removed {len(paths)} missing file{'s' if len(paths) != 1 else ''} and {n} clip"
                            f"{'s' if n != 1 else ''} that used them.", 5000)
        self._done_if_empty()
        return n


def confirm_remove(parent, s, paths) -> bool:
    n = sum(s.project.clip_uses(p) for p in paths)
    names = "\n".join(os.path.basename(p) for p in paths[:12]) + ("\n…" if len(paths) > 12 else "")
    r = QMessageBox.question(
        parent, "Remove Missing Media",
        f"Remove {len(paths)} missing file{'s' if len(paths) != 1 else ''} from the project?\n\n{names}\n\n"
        f"{n} clip{'s' if n != 1 else ''} / subclip{'s' if n != 1 else ''} that use them are removed from every "
        "sequence too. Edit > Undo brings them back.")
    return r == QMessageBox.StandardButton.Yes
