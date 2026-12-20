"""Modeless range meter. Measurement never sets gain, normalization or speaker routing."""
import math
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (QComboBox, QDialog, QDoubleSpinBox, QHBoxLayout, QLabel, QPushButton,
                             QTreeWidget, QTreeWidgetItem, QVBoxLayout)
from ..loudness import Measurement, excursions


class LoudnessDialog(QDialog):
    def __init__(self, session, label, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Measure Loudness")
        self.resize(830, 470)
        self.s, self.label, self.job = session, label, None
        layout = QVBoxLayout(self)
        row = QHBoxLayout()
        layout.addLayout(row)
        self.scope = QComboBox()
        self.scope.addItems(["Entire Sequence", "In to Out"])
        self.start = QPushButton("Measure")
        self.start.setObjectName("Primary")
        self.stop = QPushButton("Cancel Measurement")
        self.stop.setEnabled(False)
        for item in (self.scope, self.start, self.stop):
            row.addWidget(item)
        self.start.clicked.connect(self.measure)
        self.stop.clicked.connect(self.cancel)
        self.state = QLabel("Ready")
        self.reading = QLabel("Measure the sequence mix without normalization.")
        layout.addWidget(self.state)
        layout.addWidget(self.reading)
        layout.addWidget(QLabel("Warning limits only · 100 ms intervals · Select an excursion to jump to its start."))
        controls = QHBoxLayout()
        layout.addLayout(controls)
        self.limits = []
        for name, default in (("Momentary (LUFS)", -14), ("Short-term (LUFS)", -16), ("True peak (dBTP)", -1)):
            spin = QDoubleSpinBox()
            spin.setRange(-69, 12)
            spin.setDecimals(1)
            spin.setValue(default)
            spin.valueChanged.connect(self.refresh)
            self.limits.append(spin)
            controls.addWidget(QLabel(name))
            controls.addWidget(spin)
        self.events = QTreeWidget()
        self.events.setHeaderLabels(["Start", "Measurement", "Maximum", "Limit"])
        for i in range(3):
            self.events.setColumnWidth(i, 172)
        self.events.setRootIsDecorated(False)
        self.events.itemClicked.connect(self.goto)
        layout.addWidget(self.events)
        self.scope.currentIndexChanged.connect(self.invalidate)
        for signal in (session.changed, session.projectReset, session.sequencesChanged):
            signal.connect(self.invalidate)

    def span(self):
        p = self.s.project
        if not self.scope.currentIndex():
            return 0., p.duration()
        a = max(0., p.in_point)
        return a, min(p.duration(), p.out_point if p.out_point > a else p.duration())

    def current(self):
        return self.job and self.job.snapshot == self.s.project.to_dict() and self.job.span == self.span()

    def invalidate(self):
        if self.job and self.job.result and not self.current():
            self.state.setText("Stale · the sequence, edit or range changed. Measure again.")
            self.label.setText("Stale")
            self.events.setEnabled(False)

    def measure(self):
        if self.job and self.job.isRunning():
            return
        self.events.clear()
        self.reading.clear()
        self.state.setText("Measuring the sequence mix…")
        self.label.setText("Measuring…")
        self.start.setEnabled(False)
        self.scope.setEnabled(False)
        self.stop.setEnabled(True)
        self.job = Measurement(self.s.project, self.span())
        self.job.finished.connect(self.complete)
        self.job.start()

    def cancel(self):
        if self.job:
            self.job.cancel()

    def complete(self):
        if self.sender() is not self.job:
            return
        self.start.setEnabled(True)
        self.scope.setEnabled(True)
        self.stop.setEnabled(False)
        if self.job.cancelled or self.job.error:
            self.state.setText("Cancelled" if self.job.cancelled else self.job.error)
            self.label.setText("Not measured")
            return
        if not self.current():
            self.invalidate()
            return
        r = self.job.result
        a, b = self.job.span
        p = self.s.project
        layout = "5.1" if "surround" in p.settings else "Stereo"
        self.state.setText(f"{p.seq_name}  ·  {layout} mix  ·  {a:.3f} – {b:.3f} s")
        level = f'{r["integrated"]:.1f} LUFS' if r["integrated"] > -70 else "Below gate / too short"
        self.label.setText(level)
        peaks = [max((row[i] for row in r["samples"]), default=-math.inf) for i in (1, 2)]
        text = [f"{v:.1f} LUFS" if v > -120 else "N/A" for v in peaks]
        peak = f'{r["peak"]:.1f} dBTP' if math.isfinite(r["peak"]) else "No signal"
        self.reading.setText(f"Integrated  {level}    ·    Max momentary  {text[0]}    ·    "
                             f"Max short-term  {text[1]}    ·    True peak  {peak}")
        self.refresh()

    def refresh(self):
        if not self.job or not self.job.result or not self.current():
            return
        self.events.setEnabled(True)
        self.events.clear()
        limits = [v.value() for v in self.limits]
        for t, i, value in excursions(self.job.result["samples"], limits):
            title = ("Momentary", "Short-term", "True peak")[i-1]
            unit = "dBTP" if i == 3 else "LUFS"
            item = QTreeWidgetItem([self.s.project.clock.show(t), title, f"{value:.1f} {unit}",
                                    f"{limits[i-1]:.1f} {unit}"])
            item.setData(0, Qt.ItemDataRole.UserRole, t)
            self.events.addTopLevelItem(item)

    def goto(self, item, column):
        if self.current():
            self.s.set_playhead(item.data(0, Qt.ItemDataRole.UserRole))

    def shutdown(self):
        if self.job and self.job.isRunning():
            self.cancel()
            self.job.wait()

    def done(self, result):
        self.shutdown()
        super().done(result)
