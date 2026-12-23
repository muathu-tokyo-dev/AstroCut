"""Âm thanh: đồng hồ mức âm, Essential Sound, Audio Track Mixer."""
from __future__ import annotations

import math

from PyQt6.QtCore import QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QLinearGradient, QPainter
from PyQt6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QDial, QGridLayout, QHBoxLayout, QInputDialog, QLabel,
                             QMenu, QPushButton, QScrollArea, QSizePolicy, QSlider, QToolButton, QVBoxLayout, QWidget)

from .. import sound, theme
from ..model import AUDIO_ROLES, new_id
from ..session import Session


def to_db(x: float) -> float:
    return 20 * math.log10(max(1e-6, x))


class AudioMeter(QWidget):
    """Stereo audio meter (−60 … 0 dB) with peak hold. ``solo_buttons``: an S button under each channel, like
    Premiere's audio meters — solo the left or right channel to hear only it (monitoring only: the export and
    the meters are not changed)."""

    soloChanged = pyqtSignal(bool, bool)     # left, right
    SOLO_H = 16
    CHANNEL_W = 13
    STEREO_X = 11

    def __init__(self, width=44, solo_buttons=False):
        super().__init__()
        self.setFixedWidth(width)
        self.setMinimumHeight(80)
        self.levels = [-90.0, -90.0]
        self.peaks = [-90.0, -90.0]
        self.solo_buttons = solo_buttons
        self.solo = [False, False]
        if solo_buttons:
            self.setMouseTracking(True)

    def solo_rect(self, i: int) -> QRectF:
        """The S button under channel i (0 left, 1 right)."""
        return QRectF(self.STEREO_X + i * self.CHANNEL_W, self.height() - self.SOLO_H - 6,
                      self.CHANNEL_W, self.SOLO_H)

    def set_solo(self, left: bool, right: bool):
        new = [bool(left), bool(right)]
        if new != self.solo:
            self.solo = new
            self.update()
            self.soloChanged.emit(*new)

    def heard(self, i: int) -> bool:
        """Is channel i heard with the current S buttons?"""
        return self.solo[i] or not any(self.solo)

    def mousePressEvent(self, e):
        if self.solo_buttons and e.button() == Qt.MouseButton.LeftButton:
            for i in range(2):
                if self.solo_rect(i).contains(e.position()):
                    s = list(self.solo)
                    s[i] = not s[i]
                    self.set_solo(*s)
                    return
        super().mousePressEvent(e)

    def mouseMoveEvent(self, e):
        if self.solo_buttons:
            for i, name in enumerate(("Left", "Right")):
                if self.solo_rect(i).contains(e.position()):
                    self.setToolTip(f"Solo {name} Channel — hear only the {name.lower()} channel "
                                    "(preview only)")
                    break
            else:
                self.setToolTip("")
        super().mouseMoveEvent(e)

    def set_levels(self, l_db: float, r_db: float):
        for i, v in enumerate((l_db, r_db)):
            self.levels[i] = v if v > self.levels[i] else self.levels[i] - 1.5
            self.peaks[i] = v if v > self.peaks[i] else self.peaks[i] - 0.4
        self.update()

    def reset(self):
        self.levels = [-90.0, -90.0]
        self.peaks = [-90.0, -90.0]
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.fillRect(self.rect(), QColor(theme.PANEL))
        stereo = self.solo_buttons
        top, bottom = (24, self.height() - 30) if stereo else (8, self.height() - 8)
        h = bottom - top
        if h <= 0:
            return

        def y_of(db):
            return bottom - h * (max(-60.0, min(0.0, db)) + 60) / 60

        bw, x0 = (self.CHANNEL_W, self.STEREO_X) if stereo else (7, 4)
        if stereo:
            p.fillRect(x0, top - 10, bw * 2, h + 10, QColor("#030303"))
        grad = QLinearGradient(0, bottom, 0, top)
        grad.setColorAt(0, QColor(40, 170, 70))
        grad.setColorAt(0.75, QColor(200, 200, 40))
        grad.setColorAt(0.95, QColor(220, 60, 40))
        for i in range(2):
            x = x0 + i * (bw if stereo else bw + 2)
            if stereo:
                p.fillRect(x, top - 9, bw, 8, QColor("#e33229" if self.peaks[i] >= 0 else "#101010"))
            else:
                p.fillRect(QRectF(x, top, bw, h), QColor(14, 14, 14))
            y = y_of(self.levels[i])
            p.setOpacity(1.0 if self.heard(i) else 0.3)        # a channel muted by the other's S is dimmed
            p.fillRect(QRectF(x, y, bw, bottom - y), grad)
            p.setOpacity(1.0)
            if not stereo or self.peaks[i] > -60:
                yp = y_of(self.peaks[i])
                color = QColor(240, 240, 240) if self.peaks[i] < -0.5 else QColor(255, 40, 40)
                p.fillRect(QRectF(x, yp, bw, 2), color)
        f = p.font()
        f.setPixelSize(10 if stereo else 9)
        p.setFont(f)
        align = Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter
        if stereo:
            p.fillRect(x0 + bw, top - 10, 1, h + 10, QColor(35, 35, 35, 190))
            right = x0 + 2 * bw
            p.setPen(QColor("#bcbcbc"))
            for db in range(0, -60, -2 if h >= 105 else -12):
                y = round(y_of(db))
                major = db % 12 == 0
                p.drawLine(right, y, right + (4 if major else 1), y)
                if major and h >= 65:
                    p.drawText(QRectF(right + 8, y - 7, 25, 14), align, str(db))
            p.drawText(QRectF(right + 8, bottom - 11, 25, 14), align, "dB")
            for i in range(2):
                r = self.solo_rect(i)
                if self.solo[i]:
                    p.fillRect(r, QColor(222, 186, 52))
                p.setPen(QColor("#141414" if self.solo[i] else "#b0b0b0"))
                p.drawText(r, Qt.AlignmentFlag.AlignCenter, "S")
        else:
            p.setPen(QColor(128, 128, 128))
            for db in (0, -6, -12, -18, -24, -36, -48):
                x = x0 + 2 * (bw + 2) + 1
                p.drawText(QRectF(x, y_of(db) - 6, self.width() - x, 12), align, str(db))
        p.end()


class EssentialSound(QScrollArea):
    def __init__(self, session: Session, controller):
        super().__init__()
        self.s = session
        self.ctl = controller
        self.setWidgetResizable(True)
        self._lock = False
        body = QWidget()
        v = QVBoxLayout(body)
        v.setContentsMargins(10, 8, 10, 10)
        self.target = QLabel("")
        self.target.setWordWrap(True)
        v.addWidget(self.target)
        lab = QLabel("Audio Type")
        lab.setObjectName("Dim")
        v.addWidget(lab)
        grid = QGridLayout()
        self.role_group = QButtonGroup(self)
        self.role_group.setExclusive(True)
        self.role_buttons = {}
        for i, key in enumerate(("dialogue", "music", "sfx", "ambience")):
            b = QPushButton(AUDIO_ROLES[key])
            b.setCheckable(True)
            b.setMinimumHeight(34)
            b.clicked.connect(lambda _, k=key: self._set_role(k))
            self.role_group.addButton(b)
            self.role_buttons[key] = b
            grid.addWidget(b, i // 2, i % 2)
        v.addLayout(grid)
        clr = QPushButton("Clear Audio Type")
        clr.clicked.connect(lambda: self._set_role(""))
        v.addWidget(clr)

        self.preset_box = QWidget()
        pl = QHBoxLayout(self.preset_box)
        pl.setContentsMargins(0, 8, 0, 0)
        pl.addWidget(QLabel("Preset"))
        self.preset = QComboBox()
        self.preset.setToolTip("Settings for this audio type; editing any of them makes it “(Custom)”")
        self.preset.activated.connect(lambda i: self._set_preset(self.preset.itemData(i)))
        pl.addWidget(self.preset, 1)
        v.addWidget(self.preset_box)

        self.dlg_box = QWidget()
        dl = QVBoxLayout(self.dlg_box)
        dl.setContentsMargins(0, 8, 0, 0)
        dl.addWidget(QLabel("<b>Repair</b>"))
        row = QHBoxLayout()
        row.addWidget(self._label("Reduce Noise"))
        self.denoise = QSlider(Qt.Orientation.Horizontal)
        self.denoise.setRange(0, 100)
        self.denoise.valueChanged.connect(lambda x: self._set("denoise", x / 100))
        row.addWidget(self.denoise)
        dl.addLayout(row)
        row = QHBoxLayout()
        row.addWidget(self._label("DeHum"))
        self.dehum = QComboBox()
        for k, n in sound.DEHUM.items():
            self.dehum.addItem(n, k)
        self.dehum.setToolTip("Remove mains hum (50 Hz in Europe / Asia, 60 Hz in the Americas) and its harmonics")
        self.dehum.currentIndexChanged.connect(lambda i: self._set("dehum", self.dehum.itemData(i)))
        row.addWidget(self.dehum, 1)
        dl.addLayout(row)
        row = QHBoxLayout()
        row.addWidget(self._label("DeEss"))
        self.deess = QSlider(Qt.Orientation.Horizontal)
        self.deess.setRange(0, 100)
        self.deess.setToolTip("Tame harsh “s” and “sh” sounds")
        self.deess.valueChanged.connect(lambda x: self._set("deess", x / 100))
        row.addWidget(self.deess)
        dl.addLayout(row)
        self.rumble = self._slider_row(dl, "Reduce Rumble", "rumble",
                                       "Cut low rumble below 60–150 Hz (traffic, air conditioning, handling noise)")
        self.dereverb = self._slider_row(dl, "Reduce Reverb", "dereverb",
                                         "Pull down the room echo between words (downward expander)")
        dl.addWidget(QLabel("<b>Clarity</b>"))
        self.enhance = QCheckBox("Enhance Speech (presence boost, light compression)")
        self.enhance.toggled.connect(lambda x: self._set("enhance", bool(x)))
        dl.addWidget(self.enhance)
        dl.addWidget(QLabel("Dynamics"))
        self.dyn_gate = self._slider_row(dl, "Auto Gate", "dyn_gate",
                                         "Silence everything under a threshold (breaths, room tone between lines)")
        self.dyn_comp = self._slider_row(dl, "Compressor", "dyn_comp",
                                         "Even out loud and soft words (more = stronger, with make-up gain)")
        row = QHBoxLayout()
        row.addWidget(self._label("Limiter"))
        self.dyn_limit = QComboBox()
        for k, n in sound.LIMITS.items():
            self.dyn_limit.addItem(n, k)
        self.dyn_limit.setToolTip("Keep peaks under this level")
        self.dyn_limit.currentIndexChanged.connect(lambda i: self._set("dyn_limit", self.dyn_limit.itemData(i)))
        row.addWidget(self.dyn_limit, 1)
        dl.addLayout(row)
        v.addWidget(self.dlg_box)

        self.mus_box = QWidget()
        ml = QVBoxLayout(self.mus_box)
        ml.setContentsMargins(0, 8, 0, 0)
        ml.addWidget(QLabel("<b>Ducking</b>"))
        self.duck = QCheckBox("Duck music under dialogue")
        self.duck.toggled.connect(lambda x: self._set("duck", bool(x)))
        ml.addWidget(self.duck)
        row = QHBoxLayout()
        row.addWidget(QLabel("Duck Amount"))
        self.duck_amt = QSlider(Qt.Orientation.Horizontal)
        self.duck_amt.setRange(0, 100)
        self.duck_amt.valueChanged.connect(lambda x: self._set("duck_amount", x / 100))
        row.addWidget(self.duck_amt)
        ml.addLayout(row)
        note = QLabel("Tag voice clips as “Dialogue” so the music knows when to duck.")
        note.setWordWrap(True)
        note.setObjectName("Dim")
        ml.addWidget(note)
        v.addWidget(self.mus_box)

        self.cre_box = QWidget()
        cl = QVBoxLayout(self.cre_box)
        cl.setContentsMargins(0, 8, 0, 0)
        cl.addWidget(QLabel("<b>Creative</b>"))
        row = QHBoxLayout()
        row.addWidget(QLabel("Reverb"))
        self.reverb = QSlider(Qt.Orientation.Horizontal)
        self.reverb.setRange(0, 100)
        self.reverb.valueChanged.connect(lambda x: self._set("reverb", x / 100))
        row.addWidget(self.reverb, 1)
        self.reverb_type = QComboBox()
        for k, spec in sound.REVERB_TYPES.items():
            self.reverb_type.addItem(spec[0], k)
        self.reverb_type.currentIndexChanged.connect(lambda i: self._set("reverb_type", self.reverb_type.itemData(i)))
        row.addWidget(self.reverb_type)
        cl.addLayout(row)
        row = QHBoxLayout()
        row.addWidget(QLabel("EQ"))
        self.eq = QComboBox()
        for k, (n, _) in sound.EQ_PRESETS.items():
            self.eq.addItem(n, k)
        self.eq.setToolTip("Tone presets: Podcast Voice, Warm, Bright, Telephone, Radio, Reduce Boom")
        self.eq.currentIndexChanged.connect(lambda i: self._set("eq", self.eq.itemData(i)))
        row.addWidget(self.eq, 1)
        cl.addLayout(row)
        v.addWidget(self.cre_box)

        v.addWidget(QLabel("<b>Clip Volume</b>"))
        row = QHBoxLayout()
        self.vol = QSlider(Qt.Orientation.Horizontal)
        self.vol.setRange(0, 300)
        self.vol_lab = QLabel("")
        self.vol_lab.setObjectName("TimecodeSmall")
        self.vol.valueChanged.connect(self._on_vol)
        row.addWidget(self.vol, 1)
        row.addWidget(self.vol_lab)
        v.addLayout(row)

        v.addSpacing(10)
        v.addWidget(QLabel("<b>Loudness</b>"))
        self.lufs = QLabel("Not measured")
        self.lufs.setObjectName("Timecode")
        v.addWidget(self.lufs)
        b = QPushButton("Measure Loudness (LUFS)")
        b.clicked.connect(self.ctl.measure_loudness)
        v.addWidget(b)
        tip = QLabel("Measurement and warning limits do not change export normalization.")
        tip.setWordWrap(True)
        tip.setObjectName("Dim")
        v.addWidget(tip)
        v.addStretch(1)
        self.setWidget(body)
        self._editing = False
        session.selectionChanged.connect(self.load)
        session.projectReset.connect(self.load)
        session.changed.connect(self._on_changed)
        self.load()

    def _on_changed(self):
        """Changes made elsewhere (Paste Attributes, another panel) show up here too."""
        if not self._editing and not self._lock and self.isVisible():
            self.load()

    def showEvent(self, e):
        super().showEvent(e)
        self.load()       # it skips updates while hidden

    def _edit(self, live=True):
        self._editing = True
        try:
            self.s.live(audio=True) if live else self.s.commit()
        finally:
            self._editing = False

    def targets(self):
        return [c for c in self.s.selected_clips() if c.kind == "audio"]

    def load(self):
        ts = self.targets()
        c = ts[-1] if ts else None
        self._lock = True
        for b in self.role_buttons.values():
            b.setEnabled(c is not None)
        self.role_group.setExclusive(False)
        for k, b in self.role_buttons.items():
            b.setChecked(bool(c) and c.role == k)
        self.role_group.setExclusive(True)
        self.target.setText(f"<span style='color:#8a8a8a'>Clip:</span> <b>{c.name}</b>" + (
            f" <span style='color:#8a8a8a'>(+{len(ts) - 1} more)</span>" if len(ts) > 1 else "") if c else
            "<span style='color:#8a8a8a'>Select an audio clip in the timeline.</span>")
        self.dlg_box.setVisible(bool(c) and c.role == "dialogue")
        self.mus_box.setVisible(bool(c) and c.role == "music")
        self.cre_box.setVisible(bool(c) and bool(c.role))
        self.preset_box.setVisible(bool(c) and bool(c.role))
        self.preset.clear()
        if c and c.role:
            for n, _ in sound.PRESETS.get(c.role, []):
                self.preset.addItem(n, n)
            self._sync_preset(c)
        if c:
            self.denoise.setValue(int(c.denoise * 100))
            self.dehum.setCurrentIndex(max(0, self.dehum.findData(c.dehum)))
            self.deess.setValue(int(round(c.deess * 100)))
            for name in ("rumble", "dereverb", "dyn_gate", "dyn_comp"):
                getattr(self, name).setValue(int(round(getattr(c, name) * 100)))
            i = self.dyn_limit.findData(float(c.dyn_limit))
            if i < 0:
                self.dyn_limit.addItem(f"{c.dyn_limit:g} dB", float(c.dyn_limit))
                i = self.dyn_limit.count() - 1
            self.dyn_limit.setCurrentIndex(i)
            self.reverb.setValue(int(round(c.reverb * 100)))
            self.reverb_type.setCurrentIndex(max(0, self.reverb_type.findData(c.reverb_type)))
            self.eq.setCurrentIndex(max(0, self.eq.findData(getattr(c, "eq", ""))))
            self.enhance.setChecked(c.enhance)
            self.duck.setChecked(c.duck)
            self.duck_amt.setValue(int(c.duck_amount * 100))
            self.vol.setValue(int(round(c.volume * 100)))
            self.vol_lab.setText(f"{to_db(c.volume):+.1f} dB")
        self.vol.setEnabled(c is not None)
        self._lock = False

    def _set_role(self, key):
        for c in self.targets():
            c.role = key
            if key == "dialogue" and c.denoise == 0:
                c.denoise = 0.3
        self._edit(live=False)
        self.load()

    def _sync_preset(self, c):
        """Show which preset the clip matches; "(Custom)" once a setting differs."""
        name = sound.current_preset(c)
        i = self.preset.findData("")
        if name:
            if i >= 0:
                self.preset.removeItem(i)
            self.preset.setCurrentIndex(self.preset.findData(name))
        else:
            if i < 0:
                self.preset.addItem("(Custom)", "")
                i = self.preset.count() - 1
            self.preset.setCurrentIndex(i)

    def _set_preset(self, name):
        if self._lock or not name:
            return
        done = [c for c in self.targets() if sound.apply_preset(c, name)]
        if done:
            self._edit(live=False)
            self.load()

    @staticmethod
    def _label(text):
        lab = QLabel(text)
        lab.setMinimumWidth(96)          # sliders of one block line up
        return lab

    def _slider_row(self, lay, label, attr, tip):
        row = QHBoxLayout()
        row.addWidget(self._label(label))
        sl = QSlider(Qt.Orientation.Horizontal)
        sl.setRange(0, 100)
        sl.setToolTip(tip)
        sl.valueChanged.connect(lambda x: self._set(attr, x / 100))
        row.addWidget(sl)
        lay.addLayout(row)
        return sl

    def _set(self, attr, val):
        if self._lock:
            return
        ts = self.targets()
        for c in ts:
            setattr(c, attr, val)
        if ts and ts[-1].role:
            self._lock = True
            self._sync_preset(ts[-1])
            self._lock = False
        self._edit()

    def _on_vol(self, x):
        self.vol_lab.setText(f"{to_db(x / 100):+.1f} dB")
        if self._lock:
            return
        for c in self.targets():
            if c.animated("volume"):
                c.set_value("volume", self.s.playhead, x / 100)
            else:
                c.volume = x / 100
        self._edit()


class AudioMixer(QWidget):
    """Audio Track Mixer: per track an automation mode, an effect rack (5 slots), pan, M/S and a fader; + Master.

    Automation: in Write / Touch / Latch the fader and pan moves made while playing are recorded as
    keyframes on the track (sequence time); Read plays them back (the fader follows). Off ignores them."""

    STRIP_W = 112

    def __init__(self, session: Session):
        super().__init__()
        self.s = session
        self.ctl = None                 # MainWindow: knows whether we are playing (set by it)
        self._w: dict = {}              # track id -> its strip widgets
        self._touch: set = set()        # (track id, param) held down right now
        self._latched: set = set()      # (track id, param) touched during this pass (Latch)
        self._rec_last: dict = {}       # (track id, param) -> time of the last point written this pass
        self._orig: dict = {}           # (track id, param) -> automation as it was when the pass started
        self.lay = QHBoxLayout(self)
        self.lay.setContentsMargins(8, 8, 8, 8)
        self.lay.setSpacing(6)
        self.strips = QHBoxLayout()
        self.strips.setSpacing(6)
        self.lay.addLayout(self.strips)
        self.lay.addStretch(1)
        self.master = AudioMeter(44)
        box = QWidget()
        bl = QVBoxLayout(box)
        bl.setContentsMargins(0, 0, 0, 0)
        lab = QLabel("Master")
        lab.setObjectName("SectionTitle")
        lab.setAlignment(Qt.AlignmentFlag.AlignCenter)
        bl.addWidget(lab)
        route = QPushButton("Routing…")
        route.clicked.connect(self.routing)
        bl.addWidget(route)
        # the sequence's Mix (master) volume, the same value as the Timeline's "Mix" row
        from ..model import MIX_MAX_DB, MIX_MIN_DB
        mrow = QHBoxLayout()
        mrow.setSpacing(4)
        mrow.addWidget(self.master, 1)
        self.master_fader = QSlider(Qt.Orientation.Vertical)
        self.master_fader.setRange(int(MIX_MIN_DB * 10), int(MIX_MAX_DB * 10))
        self.master_fader.setToolTip("Master volume (dB) — the sequence's Mix track")
        self.master_fader.valueChanged.connect(
            lambda v: None if self._master_lock else
            self.s.set_master_volume(v / 10, commit=not self.master_fader.isSliderDown()))
        self.master_fader.sliderReleased.connect(
            lambda: self.s.set_master_volume(self.master_fader.value() / 10, commit=True))
        mrow.addWidget(self.master_fader)
        bl.addLayout(mrow, 1)
        self.master_db = QLabel("0.0 dB")
        self.master_db.setObjectName("TimecodeSmall")
        self.master_db.setAlignment(Qt.AlignmentFlag.AlignCenter)
        bl.addWidget(self.master_db)
        self._master_lock = False
        self.lay.addWidget(box)
        session.changed.connect(self._sync_master)
        session.projectReset.connect(self._sync_master)
        session.projectReset.connect(self.build)
        session.structureChanged.connect(self.build)
        session.playheadChanged.connect(self._on_playhead)
        self.build()

    def _sync_master(self):
        from ..model import fmt_db
        db = self.s.project.master_volume
        self._master_lock = True
        if not self.master_fader.isSliderDown():
            self.master_fader.setValue(int(round(db * 10)))
        self._master_lock = False
        self.master_db.setText(f"{fmt_db(db)} dB")

    # ------------------------------------------------ strips
    def build(self):
        while self.strips.count():
            it = self.strips.takeAt(0)
            if it.widget():
                it.widget().deleteLater()
        self._w = {}
        for tr in self.s.project.tracks_of("audio"):
            self.strips.addWidget(self._strip(tr))

    def routing(self):
        from .routing_dialog import RoutingDialog
        dialog = RoutingDialog(self.s, self)
        dialog.exec()
        dialog.deleteLater()

    def _track(self, tid):
        return self.s.project.track(tid)

    def _strip(self, tr):
        tid = tr.id
        w = QWidget()
        w.setObjectName("MixerStrip")
        w.setFixedWidth(self.STRIP_W)
        w.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        w.setStyleSheet("#MixerStrip { background:#2a2a2a; border-radius:4px; } "
                        "QWidget { background: transparent; }")
        v = QVBoxLayout(w)
        v.setContentsMargins(4, 4, 4, 4)
        v.setSpacing(3)
        refs = {}
        mode = QComboBox()
        for k, n in sound.AUTO_MODES.items():
            mode.addItem(n, k)
        mode.setCurrentIndex(max(0, mode.findData(tr.auto_mode)))
        mode.setToolTip("Automation: Read plays recorded moves; Write / Touch / Latch record fader and pan "
                        "moves while playing; Off ignores them")
        mode.currentIndexChanged.connect(lambda i: self.set_mode(tid, mode.itemData(i)))
        v.addWidget(mode)
        refs["mode"] = mode
        rack = QVBoxLayout()
        rack.setSpacing(1)
        for e in tr.effects:
            rack.addWidget(self._fx_button(tid, e))
        if len(tr.effects) < sound.TRACK_FX_SLOTS:
            add = QToolButton()
            add.setText("+ Effect")
            add.setObjectName("FxAdd")
            add.setToolTip("Add a track effect (applies to every clip on this track, before the fader)")
            add.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
            add.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            m = QMenu(add)
            for k, d in sound.TRACK_FX.items():
                m.addAction(d[0], lambda k=k: self.add_fx(tid, k))
            add.setMenu(m)
            rack.addWidget(add)
            refs["add"] = add
        v.addLayout(rack)
        dial = QDial()
        dial.setRange(-100, 100)
        dial.setValue(int(round(tr.pan * 100)))
        dial.setFixedSize(44, 44)
        dial.setNotchesVisible(True)
        dial.setToolTip("Pan left / right")
        pan_lab = QLabel(self._pan_text(tr.pan))
        pan_lab.setAlignment(Qt.AlignmentFlag.AlignCenter)
        pan_lab.setObjectName("Dim")
        dial.valueChanged.connect(lambda x: self._moved(tid, "pan", x / 100))
        dial.sliderPressed.connect(lambda: self._press(tid, "pan"))
        dial.sliderReleased.connect(lambda: self._release(tid, "pan"))
        v.addWidget(dial, 0, Qt.AlignmentFlag.AlignHCenter)
        v.addWidget(pan_lab)
        row = QHBoxLayout()
        for key, txt in (("muted", "M"), ("solo", "S")):
            b = QToolButton()
            b.setText(txt)
            b.setCheckable(True)
            b.setChecked(getattr(tr, key))
            b.setFixedSize(26, 22)
            b.setStyleSheet("QToolButton:checked{background:%s;color:#111;}" % ("#3caa5a" if key == "muted" else "#e1be32"))
            b.toggled.connect(lambda x, k=key: (setattr(self._track(tid), k, x), self.s.commit()))
            row.addWidget(b)
        v.addLayout(row)
        fader = QSlider(Qt.Orientation.Vertical)
        fader.setRange(0, 200)
        fader.setValue(int(round(tr.volume * 100)))
        fader.setMinimumHeight(90)
        db = QLabel(f"{to_db(tr.volume):+.1f} dB")
        db.setAlignment(Qt.AlignmentFlag.AlignCenter)
        db.setObjectName("TimecodeSmall")
        fader.valueChanged.connect(lambda x: self._moved(tid, "volume", x / 100))
        fader.sliderPressed.connect(lambda: self._press(tid, "volume"))
        fader.sliderReleased.connect(lambda: self._release(tid, "volume"))
        v.addWidget(fader, 1, Qt.AlignmentFlag.AlignHCenter)
        v.addWidget(db)
        auto = QLabel("")
        auto.setAlignment(Qt.AlignmentFlag.AlignCenter)
        auto.setObjectName("Dim")
        v.addWidget(auto)
        name = QToolButton()
        name.setText(tr.name)
        name.setStyleSheet("font-weight:bold;")
        name.setToolTip("Track menu: clear automation")
        name.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        nm = QMenu(name)
        nm.addAction("Clear Volume Automation", lambda: self.clear_auto(tid, "volume"))
        nm.addAction("Clear Pan Automation", lambda: self.clear_auto(tid, "pan"))
        name.setMenu(nm)
        v.addWidget(name, 0, Qt.AlignmentFlag.AlignHCenter)
        refs.update(dial=dial, pan_lab=pan_lab, fader=fader, db=db, auto=auto, strip=w)
        self._w[tid] = refs
        self._show_auto(tr)
        return w

    def _fx_button(self, tid, e):
        d = sound.TRACK_FX[e["type"]]
        b = QToolButton()
        b.setObjectName("FxSlot")
        b.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        b.setText(d[0])
        on = e.get("on", True)
        b.setStyleSheet("QToolButton{text-align:left;padding:1px 4px;background:%s;color:%s;border-radius:3px;}"
                        % (("#3a4a5a", "#e6e6e6") if on else ("#333", "#777")))
        b.setToolTip(f"{d[0]}: {sound.fx_summary(e)}" + ("" if on else " (bypassed)"))
        b.setPopupMode(QToolButton.ToolButtonPopupMode.InstantPopup)
        m = QMenu(b)
        m.addAction((f"{d[1]}: {e.get('v', d[2]):g}{d[5]}…" if e["type"] not in sound.TRACK_FX_PARAMS
                     else "Edit Settings…"), lambda: self._edit_fx(tid, e["id"]))
        m.addAction("Bypass" if on else "Turn On", lambda: self.toggle_fx(tid, e["id"]))
        m.addAction("Move Up", lambda: self.move_fx(tid, e["id"], -1))
        m.addAction("Move Down", lambda: self.move_fx(tid, e["id"], 1))
        m.addSeparator()
        m.addAction("Remove", lambda: self.remove_fx(tid, e["id"]))
        b.setMenu(m)
        return b

    # ------------------------------------------------ track effects
    def _fx(self, tid, fid):
        tr = self._track(tid)
        return tr, next((e for e in tr.effects if e["id"] == fid), None) if tr else None

    def add_fx(self, tid, kind):
        tr = self._track(tid)
        if tr is None or len(tr.effects) >= sound.TRACK_FX_SLOTS or kind not in sound.TRACK_FX:
            return None
        e = sound.new_track_fx(kind, new_id())
        tr.effects.append(e)
        self._fx_changed()
        return e

    def set_fx_value(self, tid, fid, v):
        tr, e = self._fx(tid, fid)
        if e is None:
            return
        d = sound.TRACK_FX[e["type"]]
        e["v"] = max(d[3], min(d[4], float(v)))
        self._fx_changed()

    def set_fx_param(self, tid, fid, key, v, commit=True):
        """One of the effect's other parameters (sound.TRACK_FX_PARAMS)."""
        tr, e = self._fx(tid, fid)
        spec = next((q for q in sound.TRACK_FX_PARAMS.get(e["type"], []) if q[0] == key), None) if e else None
        if spec is None:
            return
        e.setdefault("x", {})[key] = max(spec[3], min(spec[4], float(v)))
        if commit:
            self._fx_changed()

    def fx_dialog(self, tid, fid):
        """The settings dialog of a track effect (not shown): its main parameter and the others. OK applies
        them as one undo step."""
        from PyQt6.QtWidgets import QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout
        tr, e = self._fx(tid, fid)
        if e is None:
            return None
        d = sound.TRACK_FX[e["type"]]
        dlg = QDialog(self)
        dlg.setWindowTitle(d[0])
        form = QFormLayout(dlg)
        spins = {}

        def spin(val, lo, hi, suf, dec):
            sp = QDoubleSpinBox()
            sp.setDecimals(dec)
            sp.setRange(lo, hi)
            sp.setSuffix(suf)
            sp.setValue(val)
            sp.setMinimumWidth(110)
            return sp
        spins["v"] = spin(float(e.get("v", d[2])), d[3], d[4], d[5], 1)
        form.addRow(d[1] + " (automatable)" if e["type"] in sound.FX_COMMANDS else d[1], spins["v"])
        x = sound.fx_params(e)
        for key, lab, _df, lo, hi, suf, dec in sound.TRACK_FX_PARAMS.get(e["type"], []):
            spins[key] = spin(x[key], lo, hi, suf, dec)
            form.addRow(lab, spins[key])
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        form.addRow(bb)
        bb.rejected.connect(dlg.reject)

        def ok():
            tr_, e_ = self._fx(tid, fid)
            if e_ is not None:
                e_["v"] = max(d[3], min(d[4], spins["v"].value()))
                for key in spins:
                    if key != "v":
                        self.set_fx_param(tid, fid, key, spins[key].value(), commit=False)
                self._fx_changed()
            dlg.accept()
        bb.accepted.connect(ok)
        dlg.spins = spins
        dlg.apply = ok
        return dlg

    def _edit_fx(self, tid, fid):
        dlg = self.fx_dialog(tid, fid)
        if dlg is not None:
            dlg.exec()

    def toggle_fx(self, tid, fid):
        tr, e = self._fx(tid, fid)
        if e is not None:
            e["on"] = not e.get("on", True)
            self._fx_changed()

    def move_fx(self, tid, fid, step):
        tr, e = self._fx(tid, fid)
        if e is None:
            return
        i = tr.effects.index(e)
        j = max(0, min(len(tr.effects) - 1, i + step))
        if i != j:
            tr.effects.insert(j, tr.effects.pop(i))
            self._fx_changed()

    def remove_fx(self, tid, fid):
        tr, e = self._fx(tid, fid)
        if e is not None:
            tr.effects.remove(e)
            tr.automation.pop(f"fx:{fid}", None)
            self._fx_changed()

    def _fx_changed(self):
        self.s.commit()
        QTimer.singleShot(0, self.build)    # rebuild after the menu that triggered this has closed

    # ------------------------------------------------ automation
    def set_mode(self, tid, mode):
        tr = self._track(tid)
        if tr is None or tr.auto_mode == mode:
            return
        tr.auto_mode = mode
        self.s.commit()
        self._show_auto(tr)

    def clear_auto(self, tid, param):
        tr = self._track(tid)
        if tr is not None and tr.automation.pop(param, None) is not None:
            self.s.commit()
            self._show_auto(tr)

    def _playing(self) -> bool:
        c = self.ctl
        return bool(c is not None and c.playing and getattr(c, "shuttle", 1.0) == 1.0)

    def recording(self, tr, param) -> bool:
        m = tr.auto_mode
        key = (tr.id, param)
        return self._playing() and (m == "write" or (m == "touch" and key in self._touch)
                                    or (m == "latch" and (key in self._touch or key in self._latched)))

    AUTOMATCH = 0.25    # s: after a Touch segment ends, the value glides back to the earlier automation

    def _press(self, tid, param):
        self._touch.add((tid, param))
        self._latched.add((tid, param))

    def _release(self, tid, param):
        self._touch.discard((tid, param))
        tr = self._track(tid)
        if tr is not None and tr.auto_mode == "touch":
            self._end_segment(tr, param)

    def _orig_value(self, tr, param, t):
        orig = self._orig.get((tr.id, param))
        return sound.auto_value(orig, t) if orig else getattr(tr, param)

    def _end_segment(self, tr, param):
        """Close a recorded stretch: glide back to what was there before (or the static level)."""
        key = (tr.id, param)
        last = self._rec_last.pop(key, None)
        if last is None:
            return
        keys = tr.automation.setdefault(param, [])
        t_end = last + self.AUTOMATCH
        if self._orig.get(key):     # nothing recorded before: the new value simply holds
            sound.write_auto(keys, last, t_end, self._orig_value(tr, param, t_end))

    def _moved(self, tid, param, v):
        tr = self._track(tid)
        if tr is None:
            return
        refs = self._w.get(tid, {})
        if param == "volume" and "db" in refs:
            refs["db"].setText(f"{to_db(v):+.1f} dB")
        if param == "pan" and "pan_lab" in refs:
            refs["pan_lab"].setText(self._pan_text(v))
        if self.recording(tr, param):
            return          # the next playback tick writes it (the live mix plays it right away)
        setattr(tr, param, v)
        self.s.live(audio=True)

    def _record(self, tr, param, t, v):
        key = (tr.id, param)
        keys = tr.automation.setdefault(param, [])
        if key not in self._orig:
            self._orig[key] = [list(k) for k in keys]
        if key not in self._rec_last and keys and t > 1e-3:
            # start of a stretch: hold the earlier curve up to here instead of ramping into the new value
            sound.write_auto(keys, None, t - 1e-3, self._orig_value(tr, param, t - 1e-3))
        sound.write_auto(keys, self._rec_last.get(key), t, v)
        self._rec_last[key] = t
        self._show_auto(tr)

    def _value_of(self, tid, param):
        refs = self._w.get(tid, {})
        if param == "volume":
            return refs["fader"].value() / 100 if "fader" in refs else None
        return refs["dial"].value() / 100 if "dial" in refs else None

    def _on_playhead(self, t):
        if not self._playing():
            return
        for tr in self.s.project.tracks_of("audio"):
            for param in ("volume", "pan"):
                if self.recording(tr, param):
                    v = self._value_of(tr.id, param)
                    if v is not None:
                        self._record(tr, param, t, v)
                else:
                    keys = sound.track_auto(tr, param)
                    if keys:
                        self._follow(tr.id, param, sound.auto_value(keys, t))

    def _follow(self, tid, param, v):
        """Read: the fader / knob shows the automated value as it plays."""
        refs = self._w.get(tid)
        if not refs:
            return
        wdg = refs["fader"] if param == "volume" else refs["dial"]
        wdg.blockSignals(True)
        wdg.setValue(int(round(v * 100)))
        wdg.blockSignals(False)
        if param == "volume":
            refs["db"].setText(f"{to_db(v):+.1f} dB")
        else:
            refs["pan_lab"].setText(self._pan_text(v))

    def playback_stopped(self):
        """End of a pass: tidy what was recorded, make it one undo step; Write becomes Touch (as in Premiere)."""
        recorded = {tid for tid, _ in self._orig}
        for tid, param in list(self._rec_last):
            tr = self._track(tid)
            if tr is not None:
                self._end_segment(tr, param)
        self._rec_last.clear()
        self._orig.clear()
        self._latched.clear()
        if not recorded:
            return
        for tid in recorded:
            tr = self._track(tid)
            if tr is None:
                continue
            for param, keys in tr.automation.items():
                tr.automation[param] = sound.thin_auto(keys, 0.01 if param == "volume" else 0.02)
            if tr.auto_mode == "write":
                tr.auto_mode = "touch"
        self.s.commit()
        self.build()

    def _show_auto(self, tr):
        refs = self._w.get(tr.id)
        if not refs:
            return
        n = sum(len(k) for k in tr.automation.values())
        parts = [p for p in ("volume", "pan") if tr.automation.get(p)]
        refs["auto"].setText(("◆ " + " + ".join("Vol" if p == "volume" else "Pan" for p in parts)
                              + ("" if tr.auto_mode != "off" else " (off)")) if n else "")
        refs["auto"].setToolTip(f"{n} automation keyframes" if n else "")

    @staticmethod
    def _pan_text(p):
        if abs(p) < 0.01:
            return "Center"
        return f"{'L' if p < 0 else 'R'} {abs(p) * 100:.0f}"
