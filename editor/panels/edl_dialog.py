from PyQt6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QFileDialog,
                             QLabel, QMessageBox, QPlainTextEdit, QVBoxLayout)
from .. import edl


class EdlDialog(QDialog):
    def __init__(self, w):
        super().__init__(w)
        self.setWindowTitle("EDL Export Settings (CMX 3600)")
        self.resize(750,530)
        self.project = w.s.project
        layout = QVBoxLayout(self)
        layout.addWidget(QLabel("One video track only • No audio • Confirm reel names in the receiving editor"))
        self.track = QComboBox()
        for tr in reversed(self.project.tracks_of("video")):
            self.track.addItem(tr.name,tr.id)
        layout.addWidget(self.track)
        self.review = QPlainTextEdit()
        self.review.setReadOnly(True)
        layout.addWidget(self.review)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        self.save = buttons.addButton("Export EDL…",QDialogButtonBox.ButtonRole.ActionRole)
        buttons.rejected.connect(self.reject)
        self.save.clicked.connect(self.export)
        layout.addWidget(buttons)
        self.track.currentIndexChanged.connect(self.refresh)
        self.refresh()

    def refresh(self):
        self.text, errors, notes, reels = edl.build(self.project,self.track.currentData())
        rows = ["Cannot export • " + e for e in errors] + ["Review • " + n for n in notes]
        rows += ["", "Reel assignments"] + [f"{v}    {k}" for k,v in reels.items()]
        self.review.setPlainText("\n".join(rows + ["",self.text]))
        self.save.setEnabled(bool(self.text))

    def export(self):
        path, _ = QFileDialog.getSaveFileName(self,"New EDL File","","CMX 3600 (*.edl)")
        if not path:
            return
        try:
            edl.write(path if path.lower().endswith(".edl") else path+".edl",self.text)
        except FileExistsError:
            QMessageBox.warning(self,"Export EDL","Choose a new file name.")
            return
        except OSError as exc:
            QMessageBox.warning(self,"Export EDL",str(exc))
            return
        self.accept()
