"""Audio Clip Mixer: one strip per audio track, following the clip at the CTI."""
import json
import math
from PyQt6.QtCore import Qt, QTimer
from .. import recent
from PyQt6.QtWidgets import (QWidget, QHBoxLayout, QVBoxLayout, QLabel, QSlider, QDoubleSpinBox,
                             QPushButton, QInputDialog, QMenu, QScrollArea)
from .. import sound
from ..model import new_id


class ClipMixer(QScrollArea):
    def __init__(self, session):
        super().__init__()
        self.s = session
        self.ids = None
        self.setWidgetResizable(True)
        session.playheadChanged.connect(self.follow)
        session.changed.connect(self.refresh)
        session.structureChanged.connect(self.refresh)

    def showEvent(self, event):
        super().showEvent(event)
        self.refresh()

    def refresh(self, *_):
        self.ids = None
        if self.isVisible():
            QTimer.singleShot(0, self.follow)

    def follow(self, *_):
        if not self.isVisible():
            return
        p, t = self.s.project, self.s.playhead
        strips = [(tr, next((c for c in p.clips_on(tr.id) if c.start <= t < c.end), None))
                  for tr in p.tracks_of("audio")]
        ids = [(tr.id, c.id if c else None) for tr,c in strips]
        if self.ids == ids:
            return
        self.ids = ids
        row = QWidget()
        layout = QHBoxLayout(row)
        for tr, c in strips:
            col = QVBoxLayout()
            layout.addLayout(col)
            title = QLabel(tr.name)
            title.setAlignment(Qt.AlignmentFlag.AlignCenter)
            col.addWidget(title)
            label = QLabel(c.name[:17] if c else "—")
            label.setToolTip(c.name if c else "")
            col.addWidget(label)
            fx = QPushButton(f"fx   {len(c.audio_fx)} inserts" if c else "fx")
            col.addWidget(fx)
            pan = QDoubleSpinBox()
            pan.setRange(-100, 100)
            pan.setPrefix("Pan   ")
            pan.setDecimals(0)
            col.addWidget(pan)
            fader = QSlider(Qt.Orientation.Vertical)
            fader.setRange(-600, 120)
            fader.setTickPosition(QSlider.TickPosition.TicksBothSides)
            fader.setTickInterval(60)
            col.addWidget(fader, 1, Qt.AlignmentFlag.AlignHCenter)
            readout = QLabel()
            readout.setAlignment(Qt.AlignmentFlag.AlignCenter)
            readout.setStyleSheet("color:#50acff")
            col.addWidget(readout)
            if not c or tr.locked:
                for widget in (fx, pan, fader):
                    widget.setEnabled(False)
            if c:
                fader.setValue(round(200*math.log10(max(.001, c.volume))))
                readout.setText(f"{fader.value()/10:+.1f} dB")
                pan.setValue(c.pan*100)
                pan.editingFinished.connect(lambda x=c, b=pan: self.change(x, "pan", b.value()/100))
                fx.clicked.connect(lambda checked=False, x=c, b=fx: self.menu(x,b))
                fader.valueChanged.connect(lambda v, lab=readout: lab.setText(f"{v/10:+.1f} dB"))
                fader.sliderReleased.connect(lambda x=c, b=fader: self.change(
                    x, "volume", 10**(b.value()/200) if b.value()>-600 else 0.))
            send = self.level("Send 1", tr, "send_db")
            col.addWidget(send)
        sub = QVBoxLayout()
        layout.addLayout(sub)
        sub.addWidget(QLabel("Submix 1"))
        sub.addWidget(self.level("Return", p, "submix_db"))
        sub.addStretch()
        layout.addStretch()
        self.setWidget(row)

    def level(self, title, obj, attr):
        b = QDoubleSpinBox()
        b.setPrefix(title+"  ")
        b.setRange(-96, 12)
        b.setDecimals(1)
        b.setSuffix(" dB")
        b.setSpecialValueText(title+"  Off")
        b.setValue(getattr(obj,attr))
        b.editingFinished.connect(lambda: self.change(obj, attr, b.value()))
        return b

    def change(self, obj, attr, value):
        if value != getattr(obj, attr):
            setattr(obj, attr, value)
            self.s.commit()

    def menu(self, c, button):
        m = QMenu(self)
        for i,e in enumerate(c.audio_fx):
            d = sound.TRACK_FX[e["type"]]
            item = m.addMenu(f"{d[0]}   {e['v']:g}{d[5]}")
            item.addAction("Edit…", lambda checked=False, j=i: self.edit(c, j))
            item.addAction("Remove", lambda checked=False, j=i: self.change(c, "audio_fx", c.audio_fx[:j]+c.audio_fx[j+1:]))
        add = m.addMenu("Add Effect")
        add.setEnabled(len(c.audio_fx)<5)
        for k,d in sound.TRACK_FX.items():
            add.addAction(d[0], lambda checked=False, typ=k: self.change(c,"audio_fx",c.audio_fx+[sound.new_track_fx(typ,new_id())]))
        m.addSeparator()
        m.addAction("Save Preset…", lambda: self.save(c))
        presets = m.addMenu("Apply Preset")
        settings = recent.settings()
        settings.beginGroup("clipFx")
        for name in settings.childKeys():
            presets.addAction(name, lambda checked=False, key=name: self.change(c,"audio_fx",json.loads(settings.value(key))))
        m.exec(button.mapToGlobal(button.rect().bottomLeft()))

    def edit(self,c,i):
        e = c.audio_fx[i]
        d = sound.TRACK_FX[e["type"]]
        value, ok = QInputDialog.getDouble(self,d[0],d[1]+d[5],e["v"],d[3],d[4],2)
        if ok:
            self.change(c,"audio_fx",c.audio_fx[:i]+[dict(e,v=value)]+c.audio_fx[i+1:])

    def save(self,c):
        name, ok = QInputDialog.getText(self,"Save Preset","Name")
        if ok and name.strip() and "/" not in name and "\\" not in name:
            recent.settings().setValue("clipFx/"+name.strip(),json.dumps(c.audio_fx))
