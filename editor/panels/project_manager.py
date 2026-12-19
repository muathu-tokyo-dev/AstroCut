"""File > Project Manager."""
from pathlib import Path
import shutil

from PyQt6.QtCore import Qt, QThread, QUrl, pyqtSignal
from PyQt6.QtGui import QDesktopServices, QFontDatabase
from PyQt6.QtWidgets import (QMessageBox, QApplication, QCheckBox, QDialog, QFileDialog, QGridLayout, QGroupBox,
                             QHBoxLayout, QLabel, QLineEdit, QProgressBar, QPushButton, QRadioButton, QSpinBox,
                             QTreeWidget, QTreeWidgetItem, QVBoxLayout)

from ..packaging import collect, plan, source_plan, verify, fonts


def amount(size):
    for unit in ("bytes", "KB", "MB", "GB", "TB"):
        if size < 1024 or unit == "TB":
            return f"{size:,.1f} {unit}" if unit != "bytes" else f"{size} bytes"
        size /= 1024


class Collector(QThread):
    progress = pyqtSignal(int, str)

    def __init__(self, snapshot, selected, exclude, proxies, folder, title, calculate, handles=None):
        super().__init__()
        self.handles=handles
        self.args = snapshot, selected, exclude, proxies
        self.folder, self.title, self.calculate = folder, title, calculate
        self.output = self.error = None
        self.summary = ""
        self.percent = -1
        self.rows = []
        self.issues = []
        self.verify_path = None
        self.installed = set(QFontDatabase.families())

    def update_progress(self, done, total, name):
        percent = int(100 * done / max(1, total))
        if self.percent != percent:
            self.percent = percent
            self.progress.emit(percent, name)

    def run(self):
        try:
            if self.verify_path:
                self.issues = verify(self.verify_path, self.installed, self.isInterruptionRequested)
                self.summary = (self.issues[0] if self.issues else
                                "Original · Project, media and required fonts verified.")
                if len(self.issues)>1:
                    self.summary += f" (+{len(self.issues)-1} more)"
                return
            data, files = plan(*self.args, cancelled=self.isInterruptionRequested)
            self.files = files
            self.rows = source_plan(data, files, self.handles)
            self.issues = ["Missing font: " + f for f in fonts(data) if f not in self.installed]
            size = sum(n for _, n in files.values())
            sequences = len(data["sequences"])
            self.summary = (f"{sequences} sequence{'s' if sequences != 1 else ''}   •   "
                            f"{len(files)} file{'s' if len(files) != 1 else ''}   •   "
                            f"{amount(size)} of source media")
            if self.handles is not None:
                estimate = sum(row["estimated_bytes"] for row in self.rows)
                self.summary += f"   •   Estimated output {amount(estimate)} (ProRes may vary)"
            if self.folder and Path(self.folder).is_dir():
                self.summary += f"   •   {amount(shutil.disk_usage(self.folder).free)} available"
            if not self.calculate:
                self.output = collect(data, files, self.folder, self.title,
                                      self.isInterruptionRequested, self.update_progress, handles=self.handles)
        except InterruptedError:
            self.error = "Collection cancelled."
        except Exception as exc:
            self.error = str(exc)


class ProjectManager(QDialog):
    def __init__(self, project, path, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Project Manager")
        self.resize(865, 720)
        self.snapshot = project.to_dict()
        self.title = Path(path).stem if path else "Untitled"
        self.worker = self.output = None
        layout = QVBoxLayout(self)
        layout.setContentsMargins(18, 12, 18, 14)
        self.groups = []

        def group(name, container, *pos):
            box = QGroupBox(name)
            self.groups.append(box)
            container.addWidget(box, *pos)
            return QVBoxLayout(box)

        seq = group("Sequence", layout, 1)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Sequence Name", "Bin", "Frame Size"])
        self.tree.setRootIsDecorated(False)
        self.tree.setAlternatingRowColors(True)
        self.tree.setColumnWidth(0, 300)
        self.tree.setColumnWidth(1, 170)
        self.tree.setMinimumHeight(105)
        for s in self.snapshot["sequences"]:
            item = QTreeWidgetItem(self.tree, ["Project media" if project.no_seq else s["name"], s.get("bin") or "Project",
                                              f"{s.get('width', project.width)} × {s.get('height', project.height)}"])
            item.setData(0, Qt.ItemDataRole.UserRole, s["id"])
            item.setCheckState(0, Qt.CheckState.Checked)
        seq.addWidget(self.tree)
        hint = QLabel("Shift-click a checkbox to select or clear all. Nested sequences are included automatically.")
        hint.setObjectName("Dim")
        seq.addWidget(hint)
        columns = QGridLayout()
        layout.addLayout(columns)
        result = group("Resulting Project", columns, 0, 0)
        mode = QRadioButton("Collect Files and Copy to New Location")
        mode.setChecked(True)
        result.addWidget(mode)
        result.addWidget(QLabel("Copy full source files and relink the new project."))
        self.transcode=QRadioButton("Consolidate and Transcode")
        result.addWidget(self.transcode)
        note=QLabel("QuickTime · ProRes 422. One used span per source. Complex edits retain full duration. Ineligible formats are copied.")
        note.setWordWrap(True)
        result.addWidget(note)
        options = group("Options", columns, 0, 1)
        self.exclude = QCheckBox("Exclude Unused Clips")
        self.exclude.setChecked(not project.no_seq and any(s.get("clips") for s in self.snapshot["sequences"]))
        self.exclude.setEnabled(not project.no_seq)
        self.proxies = QCheckBox("Include Proxies")
        self.proxies.setEnabled(any(m.proxy for m in project.media.values()))
        options.addWidget(self.exclude)
        options.addWidget(self.proxies)
        self.handles=QSpinBox()
        self.handles.setPrefix("Handles  ")
        self.handles.setSuffix(" frames")
        self.handles.setRange(0,9999)
        self.handles.setValue(24)
        self.handles.setEnabled(False)
        options.addWidget(self.handles)
        def mode_changed(on):
            self.handles.setEnabled(on)
            self.proxies.setEnabled(not on and any(m.proxy for m in project.media.values()))
            self.reset_summary()
        self.transcode.toggled.connect(mode_changed)
        destination = group("Destination Path", layout)
        row = QHBoxLayout()
        destination.addLayout(row)
        self.folder = QLineEdit(str(Path(path).parent) if path else "")
        self.folder.setPlaceholderText("Choose a folder for the collected project")
        row.addWidget(self.folder)
        browse = QPushButton("Browse…")
        browse.clicked.connect(self.browse)
        row.addWidget(browse)
        hint = QLabel(f"New folder: Copied_{self.title}   •   Existing folders will be kept.")
        hint.setWordWrap(True)
        destination.addWidget(hint)
        disk = group("Disk Space", layout)
        row = QHBoxLayout()
        disk.addLayout(row)
        self.summary = QLabel()
        self.summary.setWordWrap(True)
        row.addWidget(self.summary, 1)
        self.calculate = QPushButton("Calculate")
        self.calculate.clicked.connect(lambda: self.start(True))
        row.addWidget(self.calculate)
        self.details = QTreeWidget()
        self.details.setHeaderLabels(["Source", "Used (seconds)", "Handles", "Action / keep reason", "Estimate"])
        self.details.setRootIsDecorated(False)
        self.details.setAlternatingRowColors(True)
        self.details.setMinimumHeight(94)
        self.details.hide()
        layout.addWidget(self.details, 1)
        self.progress = QProgressBar()
        self.progress.hide()
        layout.addWidget(self.progress)
        self.note = QLabel()
        self.note.setTextFormat(Qt.TextFormat.PlainText)
        self.note.setWordWrap(True)
        layout.addWidget(self.note)
        buttons = QHBoxLayout()
        layout.addLayout(buttons)
        self.verify = QPushButton("Verify Package…")
        self.verify.clicked.connect(self.verify_package)
        self.verify.setAutoDefault(False)
        buttons.addWidget(self.verify)
        self.report = QPushButton("Export Report…")
        self.report.setEnabled(False)
        self.report.clicked.connect(self.export_report)
        buttons.addWidget(self.report)
        buttons.addStretch()
        self.ok = QPushButton("OK")
        self.ok.setDefault(True)
        self.ok.setObjectName("Primary")
        self.ok.clicked.connect(self.confirm)
        buttons.addWidget(self.ok)
        self.cancel = QPushButton("Cancel")
        self.cancel.clicked.connect(self.reject)
        buttons.addWidget(self.cancel)
        for button in (browse, self.calculate, self.cancel):
            button.setAutoDefault(False)
        self.tree.itemChanged.connect(self.changed)
        self.handles.valueChanged.connect(self.reset_summary)
        self.folder.textChanged.connect(self.reset_summary)
        self.exclude.toggled.connect(self.reset_summary)
        self.proxies.toggled.connect(self.reset_summary)
        self.reset_summary()

    def items(self):
        return [self.tree.topLevelItem(i) for i in range(self.tree.topLevelItemCount())]

    def changed(self, item, column):
        if QApplication.keyboardModifiers() & Qt.KeyboardModifier.ShiftModifier:
            self.tree.blockSignals(True)
            for other in self.items():
                other.setCheckState(0, item.checkState(0))
            self.tree.blockSignals(False)
        self.reset_summary()

    def selected(self):
        return [i.data(0, Qt.ItemDataRole.UserRole) for i in self.items()
                if i.checkState(0) == Qt.CheckState.Checked]

    def reset_summary(self):
        self.details.clear()
        self.details.hide()
        self.summary.setText("Calculate the space required for the selected media.")
        self.note.clear()
        self.ok.setEnabled(bool(self.selected() and self.folder.text().strip()))
        self.calculate.setEnabled(bool(self.selected()))

    def browse(self):
        folder = QFileDialog.getExistingDirectory(self, "Destination Path", self.folder.text())
        if folder:
            self.folder.setText(folder)

    def confirm(self):
        if self.output:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.output.parent)))
        else:
            self.start(False)

    def export_report(self):
        path, _ = QFileDialog.getSaveFileName(self, "Export Report", "Verification.txt", "Text (*.txt)")
        if not path:
            return
        try:
            with Path(path).open("x", encoding="utf8") as target:
                target.write(self.report_text)
        except FileExistsError:
            QMessageBox.warning(self, "Export Report", "Choose a new file name to preserve existing files.")
        except OSError as exc:
            QMessageBox.warning(self, "Export Report", str(exc))

    def verify_package(self):
        path, _ = QFileDialog.getOpenFileName(self, "Verify Package", self.folder.text(),
                                               "Collected Project (*.hcproj)")
        if path:
            self.start(True, path)

    def start(self, calculate, verify_path=None):
        if self.worker:
            return
        self.worker = Collector(self.snapshot, self.selected(), self.exclude.isChecked(),
                                self.proxies.isChecked() and not self.transcode.isChecked(),
                                self.folder.text().strip(), self.title, calculate,
                                self.handles.value() if self.transcode.isChecked() else None)
        self.worker.verify_path = verify_path
        self.verify.setDisabled(True)
        self.report.setEnabled(False)
        for group in self.groups:
            group.setDisabled(True)
        self.ok.setEnabled(False)
        self.note.setText("Verifying package…" if verify_path else "Checking source files…")
        self.progress.setRange(0, 0)
        self.progress.show()
        self.worker.progress.connect(self.update_progress)
        self.worker.finished.connect(self.finished_collecting)
        self.worker.start()

    def update_progress(self, percent, name):
        self.note.setText(name)
        self.progress.setRange(0, 100)
        self.progress.setValue(percent)

    def finished_collecting(self):
        worker, self.worker = self.worker, None
        self.progress.hide()
        self.verify.setEnabled(True)
        if not worker.verify_path:
            self.output = worker.output
        elif not worker.error:
            self.report_text = "\n".join([worker.verify_path, *(worker.issues or [worker.summary])]) + "\n"
            self.report.setEnabled(True)
        self.cancel.setEnabled(True)
        self.reset_summary()
        self.ok.setDefault(True)
        for row in worker.rows:
            spans = ", ".join(f"{a:.3f}–{b:.3f}" for a,b in row["used"])
            item = QTreeWidgetItem(self.details, [row["file"], spans or "—", str(row["handles"]),
                                                 row["action"], amount(row["estimated_bytes"])])
            item.setToolTip(1, spans)
            item.setToolTip(0, next((src for src,(rel,_) in worker.files.items()
                                     if rel == row["file"]), row["file"]))
        for issue in worker.issues:
            QTreeWidgetItem(self.details, [issue])
        if self.details.topLevelItemCount():
            self.details.show()
            for index, width in enumerate((200, 160, 68, 220)):
                self.details.setColumnWidth(index, width)
        if worker.summary:
            self.summary.setText(worker.summary)
        if self.output:
            self.note.setText(worker.error or f"Project collected and relinked.\n{self.output}")
            self.ok.setText("Open Folder")
            self.ok.setEnabled(True)
            self.cancel.setText("Close")
            self.calculate.setDisabled(True)
        else:
            for group in self.groups:
                group.setEnabled(True)
            self.note.setText(worker.error or "")

    def reject(self):
        if self.worker:
            self.worker.requestInterruption()
            self.cancel.setEnabled(False)
            self.note.setText("Cancelling…")
        else:
            super().reject()

    def closeEvent(self, event):
        if self.worker:
            self.reject()
            event.ignore()
        else:
            super().closeEvent(event)
