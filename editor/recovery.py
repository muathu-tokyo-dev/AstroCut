"""Auto Save history lives outside portable projects. Archive absolute media paths."""
import json
import os
from pathlib import Path
import tempfile
import time
from uuid import uuid4, uuid5, NAMESPACE_URL

from PyQt6.QtCore import QThread
from PyQt6.QtWidgets import (QDialog, QDialogButtonBox, QFormLayout, QSpinBox, QTreeWidget,
                             QTreeWidgetItem, QVBoxLayout)
from . import recent
from .model import Project


def root():
    ini = os.getenv("ASTROCUT_SETTINGS")
    if ini:
        return Path(ini).absolute().with_suffix(".recovery")
    return Path(os.getenv("LOCALAPPDATA") or tempfile.gettempdir())/"AstroCut"/"Recovery"


def key(path, session_id):
    return uuid5(NAMESPACE_URL, recent._norm(path)).hex if path else session_id


def revision(path):
    import hashlib
    try:
        with open(path,"rb") as stream:
            return hashlib.file_digest(stream,"sha256").hexdigest()
    except FileNotFoundError:
        return None


def atomic(path, data, *, indent=None, expected=...):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    stream = tempfile.NamedTemporaryFile(mode="w", encoding="utf8", dir=path.parent,
                                          suffix=".tmp", delete=False)
    tmp = Path(stream.name)
    try:
        with stream:
            json.dump(data, stream, ensure_ascii=False, indent=indent)
            stream.flush()
            os.fsync(stream.fileno())
        stamp = None
        if expected is not ...:
            stamp = revision(tmp)
            if revision(path) != expected:
                raise FileExistsError("The destination changed during Save. Review it and try again.")
        os.replace(tmp, path)
        return stamp
    finally:
        tmp.unlink(missing_ok=True)


def owned(file, owner):
    try:
        if file.is_symlink():
            return False
        data = json.loads(file.read_text(encoding="utf8"))
        return data.get("app") == "AstroCut" and data.get("auto_save_id") == owner
    except (ValueError, OSError, AttributeError):
        return False


def clear_latest(path):
    file = Path(recent.autosave_path(path))
    if owned(file, key(path, "")):
        file.unlink(missing_ok=True)


class Writer(QThread):
    def __init__(self, session, limit):
        super().__init__()
        self.snapshot = session.project.to_dict()
        self.path = session.path or ""
        self.owner = key(self.path, session.recovery_id)
        self.limit = max(1, limit)
        self.error = ""

    def run(self):
        try:
            folder = root()/self.owner
            name = f"{time.time_ns():020d}-{uuid4().hex}.hcproj"
            data = dict(self.snapshot, auto_save_id=self.owner, original_path=self.path)
            atomic(folder/name, data)
            if self.path:
                latest = Path(recent.autosave_path(self.path))
                if not os.path.lexists(latest) or owned(latest, self.owner):
                    atomic(latest, data)
            older = sorted((p for p in folder.glob("*.hcproj") if p.name != name
                            and owned(p, self.owner)), reverse=True)
            for file in older[self.limit-1:]:
                file.unlink()
        except Exception as exc:
            self.error = str(exc)


def records(paths):
    candidates = [(f,"") for f in root().glob("*/*.hcproj")]
    candidates += [(Path(recent.autosave_path(p)),p) for p in paths if p]
    rows = []
    names = {}
    for file, original in candidates:
        try:
            when = file.stat().st_mtime
        except OSError:
            continue
        try:
            data = json.loads(file.read_text(encoding="utf8"))
            if data.get("app") != "AstroCut" or not ("sequences" in data or "clips" in data):
                raise ValueError("Not a project")
            Project.load(str(file))
            original = original or data.get("original_path") or "Untitled"
            names[file.parent] = original
            state = "Readable"
        except Exception:
            state = "Unreadable"
        rows.append((when, original, file, state))
    return sorted(((t, p or names.get(f.parent,"Unknown"), f, state) for t,p,f,state in rows), reverse=True)


def preferences(win):
    d = QDialog(win)
    d.setWindowTitle("Auto Save")
    form = QFormLayout(d)
    interval, versions = QSpinBox(), QSpinBox()
    interval.setRange(1, 1440)
    interval.setSuffix(" min")
    interval.setValue(win.autosave.interval()//60000)
    versions.setRange(1, 500)
    versions.setValue(win.settings.value("auto_versions", 20, type=int))
    form.addRow("Auto Save Interval", interval)
    form.addRow("Maximum Project Versions", versions)
    buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
    buttons.accepted.connect(d.accept)
    buttons.rejected.connect(d.reject)
    form.addRow(buttons)
    if win._run_dialog(d):
        win.settings.setValue("auto_interval", interval.value())
        win.settings.setValue("auto_versions", versions.value())
        win.autosave.setInterval(interval.value()*60000)


def recover(win):
    d = QDialog(win)
    d.resize(880, 420)
    d.setWindowTitle("Recover Project")
    layout = QVBoxLayout(d)
    tree = QTreeWidget()
    tree.setHeaderLabels(["Saved", "Project", "Status", "Backup file"])
    tree.setRootIsDecorated(False)
    layout.addWidget(tree)
    rows = records({win.s.path, *(e["path"] for e in recent.load())})
    for t, path, file, state in rows:
        item = QTreeWidgetItem(tree, [time.strftime("%Y-%m-%d %H:%M:%S",time.localtime(t)),path,state,str(file)])
        if state != "Readable":
            item.setDisabled(True)
        elif tree.currentItem() is None:
            tree.setCurrentItem(item)
    for i in range(3):
        tree.resizeColumnToContents(i)
    buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Open | QDialogButtonBox.StandardButton.Cancel)
    buttons.accepted.connect(d.accept)
    buttons.rejected.connect(d.reject)
    layout.addWidget(buttons)
    if win._run_dialog(d) and tree.currentItem() and not tree.currentItem().isDisabled():
        win.open_project(load_from=tree.currentItem().text(3))
