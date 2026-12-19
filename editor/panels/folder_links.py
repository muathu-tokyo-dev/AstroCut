"""Folder discovery never modifies a live project. Only checked, reviewed rows can commit."""
from collections import Counter, defaultdict
from copy import deepcopy
import os
from pathlib import Path
from types import SimpleNamespace

from PyQt6.QtCore import QThread, Qt, pyqtSignal
from PyQt6.QtWidgets import (QDialog, QDialogButtonBox, QFileDialog, QLabel, QMessageBox,
                             QTreeWidget, QTreeWidgetItem, QVBoxLayout)

from .media_links import apply_links, assigned_paths, identity, inspect_links, stamp


def score(old, new):
    depth = 0
    for a, b in zip(reversed(Path(old).parent.parts), reversed(Path(new).parent.parts)):
        if a.casefold() != b.casefold():
            break
        depth += 1
    return depth


class Scan(QThread):
    progress = pyqtSignal(str)

    def __init__(self, project, paths, root, proxy):
        super().__init__()
        self.snapshot = SimpleNamespace(media=deepcopy(project.media))
        self.paths = list(dict.fromkeys(paths))
        self.root, self.proxy = root, proxy
        self.rows = []
        self.before = {}
        self.error = ""
        self.complete = False

    def run(self):
        try:
            self.scan()
            self.complete = not self.isInterruptionRequested()
        except Exception as exc:
            self.error = str(exc)

    def scan(self):
        wanted = {Path(p).name.casefold() for p in self.paths}
        index = defaultdict(list)
        def fail(exc):
            raise exc
        for folder, _, names in os.walk(self.root, onerror=fail):
            for name in names:
                if self.isInterruptionRequested():
                    return
                if name.casefold() in wanted:
                    index[name.casefold()].append(os.path.join(folder, name))
        assignments = assigned_paths(self.snapshot)
        used = Counter()
        for n, old in enumerate(self.paths, 1):
            if self.isInterruptionRequested():
                return
            self.progress.emit(f"Checking {n} of {len(self.paths)}")
            m = self.snapshot.media[old]
            self.before[old] = (stamp(old), stamp(m.proxy) if m.proxy else None)
            hits = index[Path(old).name.casefold()]
            if not hits:
                self.rows.append([old, "", "Not found", None])
            else:
                for path in sorted(hits, key=lambda x: (-score(old,x), x.casefold())):
                    if self.isInterruptionRequested():
                        return
                    try:
                        plan, = inspect_links(self.snapshot, [(old,path)], self.proxy,
                                              mixed=True, assignments=assignments)
                        used[identity(path)] += 1
                        reason = "Multiple matches — select one" if len(hits)>1 else "Ready"
                        self.rows.append([old, path, reason, plan])
                    except Exception as exc:
                        self.rows.append([old, path, str(exc).splitlines()[0], None])
        for row in self.rows:
            if row[3] and used[identity(row[1])] > 1:
                row[2] = "Shared candidate — select manually"

    def apply(self, session, original, selected):
        if not self.complete or self.error or self.isRunning() or session.project is not original or original.media != self.snapshot.media:
            raise ValueError("Project changed. Scan again.")
        plan = []
        targets, sources = set(), set()
        for i in selected:
            old, path, _, assignment = self.rows[i]
            m = original.media[old]
            if not assignment or old in sources or identity(path) in targets:
                raise ValueError("Choose a unique file for each source.")
            if self.before[old] != (stamp(old), stamp(m.proxy) if m.proxy else None):
                raise ValueError("Source changed. Scan again.")
            sources.add(old)
            targets.add(identity(path))
            plan.append(assignment)
        apply_links(session, plan, self.proxy)


def locate(win, paths, proxy, parent):
    root = QFileDialog.getExistingDirectory(parent, "Locate Folder")
    if not root or not paths:
        return False
    original = win.s.project
    task = Scan(original, paths, root, proxy)
    dialog = QDialog(parent)
    dialog.resize(1120, 520)
    dialog.setWindowTitle("Locate Folder — " + ("Attach Proxies" if proxy else "Link Media"))
    layout = QVBoxLayout(dialog)
    status = QLabel("Searching folders…")
    task.progress.connect(status.setText)
    layout.addWidget(status)
    tree = QTreeWidget()
    tree.setRootIsDecorated(False)
    tree.setHeaderLabels(["Bin", "Old path", "New path", "Media start", "Duration", "FPS", "Audio", "Review"])
    layout.addWidget(tree)
    buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Apply | QDialogButtonBox.StandardButton.Cancel)
    apply = buttons.button(QDialogButtonBox.StandardButton.Apply)
    apply.setEnabled(False)
    layout.addWidget(buttons)
    buttons.rejected.connect(dialog.reject)
    checked = Qt.CheckState.Checked

    def display():
        if not dialog.isVisible():
            return
        if task.error:
            status.setText(task.error)
            return
        for old, path, reason, plan in task.rows:
            m = task.snapshot.media[old]
            info = plan[2] if plan else m
            if m.proxy and not task.before[old][1]:
                reason += " · Missing proxy"
            row = QTreeWidgetItem(tree, [m.bin or "/", old, path, info.timecode or "—",
                f"{info.duration:.3f} s" if info.kind != "image" else "—",
                f"{info.fps:g}" if info.kind == "video" else "—",
                f"{info.n_audio} streams / {info.channels} ch", reason])
            for i in range(8):
                row.setToolTip(i, row.text(i))
            if plan:
                row.setCheckState(0, checked if reason == "Ready" else Qt.CheckState.Unchecked)
            else:
                row.setDisabled(True)
        for col in (1, 2, 7):
            tree.setColumnWidth(col, 280)
        status.setText("Review assignments. Only checked files will be linked.")
        apply.setEnabled(any(row[3] for row in task.rows))

    def commit():
        selected = [i for i in range(tree.topLevelItemCount()) if tree.topLevelItem(i).checkState(0) == checked]
        try:
            task.apply(win.s, original, selected)
        except ValueError as exc:
            QMessageBox.warning(dialog, "Locate Folder", str(exc))
            return
        win.renderer.clear()
        win.program.cameras.invalidate()
        dialog.accept()

    task.finished.connect(display)
    apply.clicked.connect(commit)
    task.start()
    try:
        return dialog.exec() == QDialog.DialogCode.Accepted
    finally:
        task.requestInterruption()
        task.wait()
