"""Audio Clip Mixer: one strip per audio track, following the clip at the CTI."""
import json
import math
from copy import deepcopy
import numpy as np
from .audio_panels import AudioMeter
from PyQt6.QtWidgets import QComboBox
from PyQt6.QtCore import Qt, QTimer
from .. import recent
from PyQt6.QtWidgets import (QWidget, QHBoxLayout, QVBoxLayout, QLabel, QSlider, QDoubleSpinBox,
                             QPushButton, QInputDialog, QMenu, QScrollArea)
from .. import sound
from ..model import new_id


class ClipMixer(QScrollArea):
    def __init__(self, session, live=None):
        super().__init__()
        self.s = session
        self.live = live
        self.controls = {}
        self.headers = {}
        self.modes = {}
        self.writes = {}
        self.playing = self.pending = False
        session.projectReset.connect(self.reset_writes)
        session.projectReset.connect(self.refresh)
        self.ids = None
        self.setWidgetResizable(True)
        session.playheadChanged.connect(self.follow)
        session.changed.connect(self.refresh)
        session.structureChanged.connect(self.refresh)

    def reset_writes(self):
        self.writes.clear()
        self.pending = False
        if self.live:
            self.live.clip_overrides.clear()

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
            self.update_levels(t)
            return
        self.finish()
        # Across a cut the tracks and send controls have not changed.
        # Keep the widgets and their connections, retarget just the changed strips.
        # A refresh, project switch or unfinished gesture needs a fresh row.
        if (self.ids is not None and list(self.controls) == [tr.id for tr, _ in strips]
                and not any(u[1].isSliderDown() or u[2].hasFocus() for u in self.controls.values())):
            self.ids = ids
            for tr, c in strips:
                if self.controls[tr.id][0] is not c:
                    self._bind(tr, c)
            self.update_levels(t)
            return
        self.headers.clear()
        self.controls.clear()
        self.ids = ids
        row = QWidget()
        layout = QHBoxLayout(row)
        for tr, c in strips:
            col = QVBoxLayout()
            layout.addLayout(col)
            title = QLabel(tr.name)
            title.setAlignment(Qt.AlignmentFlag.AlignCenter)
            col.addWidget(title)
            label = QLabel()
            label.setFixedWidth(138)
            col.addWidget(label)
            fx = QPushButton()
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
            mode = QComboBox()
            mode.addItems(["Read", "Base", "Touch", "Latch"])
            mode.setCurrentText(self.modes.get(tr.id, "Read"))
            mode.setToolTip("Read automation, edit the base value, or record clip keyframes")
            mode.currentTextChanged.connect(lambda text, tid=tr.id: self.set_mode(tid, text))
            col.addWidget(mode)
            indicator = QLabel()
            indicator.setAlignment(Qt.AlignmentFlag.AlignCenter)
            col.addWidget(indicator)
            pair = QHBoxLayout()
            meter = AudioMeter(62)
            meter.setToolTip("Stereo peak · live stem before track fader")
            pair.addStretch()
            pair.addWidget(fader)
            pair.addWidget(meter)
            pair.addStretch()
            col.addLayout(pair, 1)
            readout = QLabel()
            readout.setAlignment(Qt.AlignmentFlag.AlignCenter)
            readout.setStyleSheet("color:#50acff")
            col.addWidget(readout)
            self.controls[tr.id] = c, fader, pan, mode, readout, meter, indicator
            self.headers[tr.id] = label, fx
            self._bind(tr, c)
            fx.clicked.connect(lambda checked=False, tid=tr.id, b=fx: self._apply(tid, self.menu, b))
            fader.valueChanged.connect(lambda v, lab=readout: lab.setText(f"{v/10:+.1f} dB"))
            fader.sliderMoved.connect(lambda v, tid=tr.id: self._apply(tid, self.adjust, "volume", self.gain(v)))
            fader.sliderReleased.connect(lambda tid=tr.id, b=fader: self._apply(tid, self.release, "volume", self.gain(b.value())))
            pan.valueChanged.connect(lambda v, tid=tr.id: self._apply(tid, self.adjust, "pan", v/100))
            pan.editingFinished.connect(lambda tid=tr.id, b=pan: self._apply(tid, self.release, "pan", b.value()/100))
            send = self.level("Send 1", tr, "send_db")
            col.addWidget(send)
        sub = QVBoxLayout()
        layout.addLayout(sub)
        sub.addWidget(QLabel("Submix 1"))
        sub.addWidget(self.level("Return", p, "submix_db"))
        sub.addStretch()
        layout.addStretch()
        self.setWidget(row)
        self.update_levels(t)

    def _apply(self, tid, action, *args):
        strip = self.controls.get(tid)
        if strip and strip[0] is not None:
            action(strip[0], *args)

    def _bind(self, tr, c):
        label, fx = self.headers[tr.id]
        _, fader, pan, mode, readout, meter, indicator = self.controls[tr.id]
        self.controls[tr.id] = c, fader, pan, mode, readout, meter, indicator
        label.setText(label.fontMetrics().elidedText(c.name, Qt.TextElideMode.ElideMiddle, 136)
                      if c else "No Clip")
        label.setToolTip(c.name if c else "")
        fx.setText(f"fx   {len(c.audio_fx)} inserts" if c else "fx")
        for widget in (fx, mode):
            widget.setEnabled(bool(c and not tr.locked))
        meter.reset()
        if not c:
            indicator.clear()
            fader.setValue(0)
            pan.setValue(0)

    @staticmethod
    def gain(value):
        return 10**(value/200) if value > -600 else 0.

    def set_mode(self, tid, mode):
        self.finish()
        self.modes[tid] = mode
        self.update_levels(self.s.playhead)

    def update_levels(self, t):
        for tid, (c, fader, pan, mode, readout, meter, indicator) in self.controls.items():
            name = mode.currentText()
            enabled = mode.isEnabled() and name != "Read"
            fader.setEnabled(enabled)
            pan.setEnabled(enabled)
            if not c:
                readout.setText("—")
                continue
            for attr in ("volume", "pan"):
                write = self.writes.get((c.id, attr))
                if write and self.playing:
                    c.set_value(attr, t, write[2])
            base = name == "Base"
            volume = c.volume if base else c.value("volume", t)
            position = c.pan if base else c.value("pan", t)
            if not fader.isSliderDown():
                fader.setValue(round(200*math.log10(max(.001, volume))))
                readout.setText(f"{fader.value()/10:+.1f} dB" if volume > .001 else "−∞ dB")
            if not pan.hasFocus():
                pan.blockSignals(True)
                pan.setValue(position * 100)
                pan.blockSignals(False)
            indicator.setText("   ".join(("◆ " if c.key_at(a, t-c.start) else "◇ ") + text
                                        for a, text in (("volume", "Level"), ("pan", "Pan"))))
            samples = self.live.stems.get(tid) if self.live and self.live.running else None
            if samples is not None:
                start = max(0, round(t * 48000))
                block = self.live.strip_samples(self.s.project, tid, start, min(800, round(c.end * 48000)-start))
                if len(block):
                    meter.set_levels(*map(float, 20*np.log10(np.maximum(np.abs(block).max(axis=0), 1e-5))))
                    continue
            meter.set_levels(-100., -100.)

    def adjust(self, c, attr, value):
        mode = self.modes.get(c.track_id, "Read")
        t = self.s.playhead
        if (mode not in ("Touch", "Latch") or not c.start <= t < c.end
                or self.s.track_locked(c.track_id) or self.s.project.clip(c.id) is not c):
            return
        key = c.id, attr
        if key not in self.writes:
            self.writes[key] = [c, deepcopy(c), value]
            if self.live and self.live.running:
                self.live.clip_overrides.setdefault(c.id, self.writes[key][1])
            if not c.animated(attr):
                c.toggle_animation(attr, c.start)
            previous = max(c.start, t - 1 / self.s.project.rate)
            c.set_value(attr, previous, c.value(attr, previous))
        self.writes[key][2] = value
        c.set_value(attr, t, value)

    def release(self, c, attr, value):
        mode = self.modes.get(c.track_id, "Read")
        if self.s.project.clip(c.id) is not c or self.s.track_locked(c.track_id):
            return
        if mode == "Base":
            self.change(c, attr, value)
        elif (c.id, attr) in self.writes and (mode == "Touch" or not self.playing):
            self.finish()

    def finish(self):
        writes, self.writes = self.writes, {}
        changed = False
        for (_, attr), (c, old, value) in writes.items():
            if self.s.project.clip(c.id) is not c:
                continue
            if self.modes.get(c.track_id) == "Touch":
                back = max(c.start, min(c.end, self.s.playhead + 1 / self.s.project.rate))
                c.set_value(attr, back, old.value(attr, back))
            # A stationary latch only needs the ends of the flat segment.
            points = []
            for k in c.keyframes.get(attr, []):
                if (len(points) >= 2 and all(x[2:] == ["linear"] for x in (*points[-2:], k))
                        and points[-2][1] == points[-1][1] == k[1] == value
                        and not old.key_at(attr, points[-1][0])):
                    points.pop()
                points.append(k)
            c.keyframes[attr] = points
            changed = True
        self.pending |= changed
        if self.pending and not self.playing:
            self.pending = False
            self.s.commit(label="Clip Automation")

    def playback_stopped(self):
        self.playing = False
        self.finish()
        if self.live:
            self.live.clip_overrides.clear()
        for controls in self.controls.values():
            controls[5].reset()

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
