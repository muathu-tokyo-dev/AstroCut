"""Past checks are evidence for a particular set of file versions, never a live Pass badge."""
from pathlib import Path
from PyQt6.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout, QLabel, QComboBox, QTreeWidget, QTreeWidgetItem,
                             QPushButton, QFileDialog, QMessageBox)
from .. import recovery
from ..output_verify import versions


class VerificationHistory(QDialog):
    def __init__(self, job, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Full Output Verification History")
        self.resize(910, 540)
        self.job = job
        layout = QVBoxLayout(self)
        self.runs = QComboBox()
        for result in reversed(job.verify_runs):
            self.runs.addItem(f"{result['utc'][:19]} UTC  ·  {result['status']}  ·  {result['run'][:8]}")
        layout.addWidget(self.runs)
        self.note = QLabel()
        layout.addWidget(self.note)
        self.tree = QTreeWidget()
        self.tree.setHeaderLabels(["Check", "Expected", "Measured", "Result"])
        self.tree.setRootIsDecorated(False)
        layout.addWidget(self.tree)
        buttons = QHBoxLayout()
        layout.addLayout(buttons)
        save = QPushButton("Export JSON Without Paths…")
        save.clicked.connect(self.export)
        buttons.addWidget(save)
        close = QPushButton("Close")
        close.clicked.connect(self.accept)
        buttons.addWidget(close)
        self.runs.currentIndexChanged.connect(self.show_current)
        self.show_current()

    def show_current(self):
        self.tree.clear()
        self.record = self.job.verify_runs[-1-self.runs.currentIndex()]
        files = self.record["files"]
        same = files and [f["version"] for f in files] == versions(self.job.st)
        self.note.setText(("Historical result only. Run verification again to check current content." if same else
                           "Changed, missing or incomplete output. This result does not certify the current files."))
        for row in self.record["rows"]:
            item = QTreeWidgetItem(row)
            item.setToolTip(2, row[2])
            self.tree.addTopLevelItem(item)
        for i in range(3):
            self.tree.resizeColumnToContents(i)

    def export(self):
        filename, _ = QFileDialog.getSaveFileName(self, "Export Verification", "verification.json", "JSON (*.json)")
        if filename:
            try:
                path = Path(filename)
                if path.suffix.lower() != ".json":
                    raise OSError("Choose a .json file.")
                recovery.atomic(path, self.record, indent=2)
            except OSError as exc:
                QMessageBox.warning(self, "Export Verification", str(exc))
