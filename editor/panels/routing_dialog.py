"""Stereo sends and return routing for Audio Track Mixer."""
from PyQt6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QGridLayout,
                             QLabel, QScrollArea, QVBoxLayout, QWidget)
from ..routing import BUS_IDS, FX, returns


class RoutingDialog(QDialog):
    def __init__(self, session, parent=None):
        super().__init__(parent)
        self.session = session
        self.project = p = session.project
        self.setWindowTitle("Stereo Routing")
        self.resize(740, 480)
        form = QVBoxLayout(self)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        body = QWidget()
        scroll.setWidget(body)
        form.addWidget(scroll)
        grid = QGridLayout(body)

        def combo(row, column, values, index):
            box = QComboBox()
            box.addItems(values)
            box.setCurrentIndex(index)
            grid.addWidget(box, row, column)
            return box

        def level(row, column, db):
            box = QDoubleSpinBox()
            box.setRange(-96., 12.)
            box.setDecimals(1)
            box.setSuffix(" dB")
            box.setSpecialValueText("Off")
            box.setValue(db)
            grid.addWidget(box, row, column)
            return box

        def output(row, key):
            return combo(row, 1, ["Mix"] + [f"Submix {k}" for k in BUS_IDS], int(key or 0))

        for i, title in enumerate(("Track", "Output", "Send 1", "Send 2", "Send 3")):
            grid.addWidget(QLabel(title), 0, i)
        self.tracks = []
        row = 1
        for tr in p.tracks_of("audio"):
            grid.addWidget(QLabel(tr.name), row, 0)
            sends = {}
            for col, key in enumerate(BUS_IDS, 2):
                send = tr.sends.get(key, {})
                db = tr.send_db if key == "1" else send.get("db", -96.)
                sends[key] = (level(row, col, db),
                              combo(row+1, col, ["Post-Fader", "Pre-Fader"], int(send.get("pre", False))))
            self.tracks.append((tr, output(row, tr.output_bus), sends))
            row += 2
        for i, title in enumerate(("Submix", "Output", "Return", "Effect")):
            grid.addWidget(QLabel(title), row, i)
        self.buses = {}
        for key in BUS_IDS:
            row += 1
            bus = p.submixes.get(key, {})
            grid.addWidget(QLabel(f"Submix {key}"), row, 0)
            db = p.submix_db if key == "1" else bus.get("db", 0.)
            self.buses[key] = (output(row, bus.get("output", "")), level(row, 2, db),
                               combo(row, 3, list(FX), list(FX).index(bus.get("fx", "Bypass"))))
        grid.setRowStretch(row+1, 1)
        self.error = QLabel()
        for dest, _, _ in self.buses.values():
            dest.currentIndexChanged.connect(lambda _: self.error.clear())
        form.addWidget(self.error)
        flags = QDialogButtonBox.StandardButton
        buttons = QDialogButtonBox(flags.Ok | flags.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addWidget(buttons)

    def accept(self):
        def target(box):
            return str(box.currentIndex() or "")
        p = self.project
        if p is not self.session.project or any(p.track(tr.id) is not tr for tr, _, _ in self.tracks):
            self.reject()
            return
        layout = {key: dict(output=target(dest), db=db.value(), fx=effect.currentText())
                  for key, (dest, db, effect) in self.buses.items()}
        try:
            returns(layout, layout["1"]["db"])
        except ValueError as ex:
            self.error.setText(str(ex))
            return
        p.submixes = layout
        p.submix_db = layout["1"].pop("db")
        for tr, dest, sends in self.tracks:
            tr.output_bus = target(dest)
            tr.sends = {key: dict(db=level.value(), pre=bool(mode.currentIndex()))
                        for key, (level, mode) in sends.items()}
            tr.send_db = tr.sends["1"].pop("db")
        self.session.commit(label="Stereo Routing")
        super().accept()
