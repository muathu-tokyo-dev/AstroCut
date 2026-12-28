"""File > New > Sequence (and Sequence > Sequence Settings): a large dialog like Premiere's.

Tabs: Sequence Presets (groups of presets on the left, the chosen preset's description on the right),
Settings (Editing Mode, Timebase, Video, Color, Audio, Video Previews, render switches) and Tracks (how many
video / audio tracks). The Sequence Name sits under the tabs. Also the Clip Mismatch Warning.

Active settings include name, size, rate, time display, start frame and tracks. Other choices stay with the
sequence (Project.settings) and shown again in Sequence Settings."""
from __future__ import annotations

from ..timecode import FrameClock, formats, DF, NDF
from PyQt6.QtCore import Qt
from PyQt6.QtWidgets import (QCheckBox, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QGridLayout, QGroupBox,
                             QHBoxLayout, QLabel, QLineEdit, QPushButton, QSpinBox, QSplitter, QTabWidget, QScrollArea,
                             QTextBrowser, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)

TIMEBASES = (10.0, 12.0, 12.5, 15.0, 23.976, 24.0, 25.0, 29.97, 30.0, 50.0, 59.94, 60.0)
EDITING_MODES = ("Custom", "ARRI Cinema", "AVC-Intra 100 1080i", "AVC-Intra 100 1080p", "AVC-Intra 100 720p",
                 "AVC-Intra 50 1080i", "Canon XF MPEG2", "Digital SLR", "DNxHD 1080i", "DNxHD 1080p",
                 "DNxHR 2K", "DNxHR 4K", "DVCPRO HD", "HDV", "RED Cinema", "Sony XDCAM HD", "ProRes 422")
PIXEL_ASPECTS = ("Square Pixels (1.0)", "D1/DV NTSC (0.9091)", "D1/DV NTSC Widescreen 16:9 (1.2121)",
                 "D1/DV PAL (1.0940)", "D1/DV PAL Widescreen 16:9 (1.4587)", "Anamorphic 2:1 (2.0)",
                 "HD Anamorphic 1080 (1.333)", "DVCPRO HD (1.5)")
FIELDS = ("No Fields (Progressive Scan)", "Upper Field First", "Lower Field First")
DISPLAY_FORMATS = tuple(formats(29.97))
COLOR_SPACES = ("Rec. 709", "Rec. 2100 HLG", "Rec. 2100 PQ", "Rec. 601 NTSC", "Rec. 601 PAL")
SAMPLE_RATES = (32000, 44100, 48000, 88200, 96000)
AUDIO_DISPLAY = ("Audio Samples", "Milliseconds")
PREVIEW_FORMATS = {"I-Frame Only MPEG": ("MPEG I-Frame",),
                   "QuickTime": ("Apple ProRes 422 LT", "Apple ProRes 422", "Apple ProRes 422 HQ", "GoPro CineForm"),
                   "DNxHR/DNxHD": ("DNxHR LB", "DNxHR SQ")}
DEFAULTS = {"editing_mode": "Custom", "par": PIXEL_ASPECTS[0], "fields": FIELDS[0],
            "display_format": "Non Drop-Frame Timecode", "color_space": "Rec. 709", "sample_rate": 48000,
            "audio_display": "Audio Samples", "preview_format": "I-Frame Only MPEG", "preview_codec": "MPEG I-Frame",
            "max_bit_depth": False, "max_render_quality": False, "linear_color": True}


def _p(name, w, h, rate, desc, fields=FIELDS[0], color="Rec. 709", mode="Custom"):
    return {"name": name, "width": w, "height": h, "rate": rate, "desc": desc, "fields": fields,
            "color_space": color, "editing_mode": mode}


def _hd(rate):
    return _p(f"HD 1080p {rate:g}", 1920, 1080, rate,
              f"For editing 1920x1080 HD material at {rate:g} frames per second (progressive).")


def _uhd(rate, hdr=False):
    return _p(f"UHD 4K {'HDR ' if hdr else ''}{rate:g}", 3840, 2160, rate,
              f"For editing 3840x2160 UHD {'HDR (HLG) ' if hdr else ''}material at {rate:g} frames per second.",
              color="Rec. 2100 HLG" if hdr else "Rec. 709")


# (group, [presets]) in the order of the Available Presets list
PRESETS = [
    ("Broadcast", [
        _p("HD 1080i 29.97", 1920, 1080, 29.97, "Broadcast HD, interlaced, upper field first, 29.97 fps.",
           fields="Upper Field First"),
        _p("HD 1080i 25", 1920, 1080, 25.0, "Broadcast HD (PAL regions), interlaced, upper field first, 25 fps.",
           fields="Upper Field First"),
        _p("HD 720p 59.94", 1280, 720, 59.94, "Broadcast HD 720p at 59.94 frames per second."),
    ]),
    ("HD 1080p", [_hd(r) for r in (23.976, 25.0, 29.97, 50.0, 59.94)]),
    ("Social", [
        _p("Vertical 9:16 1080x1920 30", 1080, 1920, 30.0, "Vertical video for Reels, Shorts and TikTok."),
        _p("Square 1:1 1080x1080 30", 1080, 1080, 30.0, "Square video for social feeds."),
        _p("Vertical 4:5 1080x1350 30", 1080, 1350, 30.0, "Portrait video for social feeds."),
        _p("Landscape 16:9 1920x1080 30", 1920, 1080, 30.0, "Landscape video for YouTube and other sites."),
    ]),
    ("UHD 4K HDR", [_uhd(r, True) for r in (23.976, 25.0, 29.97, 50.0, 59.94)]),
    ("UHD 4K", [_uhd(r) for r in (23.976, 25.0, 29.97, 50.0, 59.94)]),
    ("Legacy", [
        _p("HD 720p 29.97", 1280, 720, 29.97, "HD 720p at 29.97 frames per second."),
        _p("HD 720p 25", 1280, 720, 25.0, "HD 720p at 25 frames per second."),
        _p("SD NTSC Widescreen 29.97", 720, 480, 29.97, "Standard definition NTSC, 16:9, lower field first.",
           fields="Lower Field First"),
        _p("SD PAL Widescreen 25", 720, 576, 25.0, "Standard definition PAL, 16:9, lower field first.",
           fields="Lower Field First"),
    ]),
    ("2K", [
        _p(f"{label} {rate:g}", w, h, rate, f"{w}x{h}, {rate:g} fps, progressive, square pixels.")
        for label, w, h in (("QHD 1440p", 2560, 1440), ("DCI 2K", 2048, 1080))
        for rate in (23.976, 24., 25., 29.97, 30., 50., 59.94, 60.)
    ]),
]


def rate_text(r: float) -> str:
    return f"{r:.2f}" if abs(r * 100 - round(r * 100)) < 1e-6 else f"{r:.3f}"


def aspect_text(w: int, h: int) -> str:
    a, b = w, h
    while b:
        a, b = b, a % b
    return f"{w // a}:{h // a}" if a and w // a < 100 else f"{w / max(1, h):.3f}:1"


class StartTimeDialog(QDialog):
    def __init__(self, clock, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Start Time")
        self.clock = clock
        self.frame = clock.start
        form = QFormLayout(self)
        self.entry = QLineEdit(clock.label(clock.start))
        self.entry.setObjectName("Timecode")
        self.entry.selectAll()
        self.entry.setMaxLength(11)
        form.addRow("Start Time:", self.entry)
        self.error = QLabel()
        self.error.setStyleSheet("color: #ffae70")
        self.error.hide()
        form.addRow(self.error)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        form.addRow(buttons)

    def accept(self):
        try:
            self.frame = self.clock.parse_label(self.entry.text())
            if self.frame >= self.clock.parse_label("24:00:00:00"):
                raise ValueError
        except ValueError:
            self.error.setText("Enter a valid timecode below 24 hours." +
                               (" Avoid skipped frame numbers." if self.clock.drop else ""))
            self.error.show()
            self.entry.setFocus()
            self.entry.selectAll()
            return
        super().accept()


class NewSequenceDialog(QDialog):
    """settings_only: Sequence Settings of an existing sequence (no Presets / Tracks tabs)."""

    def __init__(self, parent, name: str, width: int, height: int, rate: float, settings: dict | None = None,
                 settings_only: bool = False, tracks: tuple[int, int] = (2, 2)):
        super().__init__(parent)
        self.setWindowTitle("Sequence Settings" if settings_only else "New Sequence")
        self.settings_only = settings_only
        st = {**DEFAULTS, **(settings or {})}
        self.extra = dict(settings or {})
        self.start_frame = int(st.get("start_frame", 0))
        self._sync = False
        lay = QVBoxLayout(self)
        self.tabs = QTabWidget()
        lay.addWidget(self.tabs)
        if not settings_only:
            self.tabs.addTab(self._presets_tab(), "Sequence Presets")
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.Shape.NoFrame)
        scroll.setWidget(self._settings_tab(st, width, height, rate))
        self.tabs.addTab(scroll, "Settings")
        self.tabs.tabBar().setVisible(not settings_only)
        if not settings_only:
            self.tabs.addTab(self._tracks_tab(tracks), "Tracks")
        nl = QHBoxLayout()
        nl.addWidget(QLabel("Sequence Name:"))
        self.name = QLineEdit(name)
        nl.addWidget(self.name, 1)
        lay.addLayout(nl)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.resize(640 if settings_only else 860, min(620 if settings_only else 710, self.screen().availableGeometry().height() - 65))
        self._size_changed()
        if not settings_only:
            self.select_preset(next((p["name"] for _, ps in PRESETS for p in ps if p["width"] == width and
                                     p["height"] == height and abs(p["rate"] - rate) < 0.01), None))

    # ------------------------------------------------ Sequence Presets
    def _presets_tab(self) -> QWidget:
        page = QWidget()
        sp = QSplitter(Qt.Orientation.Horizontal, page)
        left = QWidget()
        ll = QVBoxLayout(left)
        ll.setContentsMargins(0, 0, 0, 0)
        ll.addWidget(QLabel("Available Presets"))
        self.tree = QTreeWidget()
        self.tree.setHeaderHidden(True)
        self.items = {}
        for group, ps in PRESETS:
            g = QTreeWidgetItem([group])
            g.setFlags(g.flags() & ~Qt.ItemFlag.ItemIsSelectable)
            self.tree.addTopLevelItem(g)
            for p in ps:
                it = QTreeWidgetItem([p["name"]])
                it.setData(0, Qt.ItemDataRole.UserRole, p)
                g.addChild(it)
                self.items[p["name"]] = it
        ll.addWidget(self.tree)
        right = QWidget()
        rl = QVBoxLayout(right)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.addWidget(QLabel("Preset Description"))
        self.desc = QTextBrowser()
        rl.addWidget(self.desc)
        sp.addWidget(left)
        sp.addWidget(right)
        sp.setSizes([320, 500])
        pl = QVBoxLayout(page)
        pl.addWidget(sp)
        self.tree.currentItemChanged.connect(self._preset_picked)
        return page

    def select_preset(self, name: str | None):
        it = self.items.get(name) if name else None
        if it is not None:
            it.parent().setExpanded(True)
            self.tree.setCurrentItem(it)
        else:
            self._describe(None)

    def _preset_picked(self, it, _prev=None):
        p = it.data(0, Qt.ItemDataRole.UserRole) if it is not None else None
        if p is None:
            return
        self._sync = True
        self.w.setValue(p["width"])
        self.h.setValue(p["height"])
        self.set_rate(p["rate"])
        self.fields.setCurrentText(p["fields"])
        self.color.setCurrentText(p["color_space"])
        self.mode.setCurrentText(p["editing_mode"])
        self._sync = False
        self._size_changed()
        self._describe(p)

    def _describe(self, p: dict | None):
        if not hasattr(self, "desc"):
            return
        v = self.values()
        st = v["settings"]
        head = f"<b>{p['name']}</b><br>{p['desc']}<br><br>" if p else "<b>Custom</b><br>Your own settings.<br><br>"
        self.desc.setHtml(
            head +
            f"<b>General</b><br>Editing mode: {st['editing_mode']}<br>Timebase: {rate_text(v['rate'])} fps<br><br>"
            f"<b>Video Settings</b><br>Frame size: {v['width']}h {v['height']}v "
            f"({st['par'].split(' (')[-1].rstrip(')')})<br>Frame rate: {rate_text(v['rate'])} frames/second<br>"
            f"Pixel Aspect Ratio: {st['par']}<br>Fields: {st['fields']}<br><br>"
            f"<b>Audio Settings</b><br>Sample rate: {st['sample_rate']} samples/second<br><br>"
            f"<b>Color Space</b><br>Working Color Space: {st['color_space']}<br><br>"
            f"<b>Default Sequence</b><br>Total video tracks: {v['tracks'][0]}<br>Master track type: Stereo<br>"
            f"Audio tracks: {v['tracks'][1]} (Standard)")

    # ------------------------------------------------ Settings
    def _settings_tab(self, st: dict, width: int, height: int, rate: float) -> QWidget:
        page = QWidget()
        g = QVBoxLayout(page)
        top = QFormLayout()
        self.mode = QComboBox()
        self.mode.addItems(EDITING_MODES)
        self.mode.setCurrentText(st["editing_mode"])
        top.addRow("Editing Mode:", self.mode)
        self.rate = QComboBox()
        for r in TIMEBASES:
            self.rate.addItem(f"{rate_text(r)} frames/second", r)
        self.set_rate(rate)
        top.addRow("Timebase:", self.rate)
        g.addLayout(top)

        video = QGroupBox("Video")
        vf = QFormLayout(video)
        row = QHBoxLayout()
        self.w, self.h = QSpinBox(), QSpinBox()
        for sb in (self.w, self.h):
            sb.setRange(16, 8192)
            sb.setSingleStep(2)
        self.w.setValue(width)
        self.h.setValue(height)
        row.addWidget(self.w)
        row.addWidget(QLabel("horizontal"))
        row.addWidget(self.h)
        row.addWidget(QLabel("vertical"))
        self.aspect = QLabel()
        row.addWidget(self.aspect)
        row.addStretch(1)
        vf.addRow("Frame Size:", row)
        self.par = QComboBox()
        self.par.addItems(PIXEL_ASPECTS)
        self.par.setCurrentText(st["par"])
        vf.addRow("Pixel Aspect Ratio:", self.par)
        self.fields = QComboBox()
        self.fields.addItems(FIELDS)
        self.fields.setCurrentText(st["fields"])
        vf.addRow("Fields:", self.fields)
        self.display = QComboBox()
        self.start_btn = QPushButton()
        self.start_btn.setFixedWidth(135)
        self.start_btn.setToolTip("Set sequence start time without moving clips")
        self.start_btn.setStyleSheet("color: #55afff; font: 14px Consolas;")
        self.start_btn.clicked.connect(self._start_time)
        self.display.currentIndexChanged.connect(self._update_start)
        self._formats(st["display_format"] if self.settings_only else None)
        self.rate.currentIndexChanged.connect(lambda: self._formats())
        vf.addRow("Display Format:", self.display)
        vf.addRow("Start Time:", self.start_btn)
        g.addWidget(video)

        mid = QHBoxLayout()
        color = QGroupBox("Color")
        cf = QFormLayout(color)
        self.color = QComboBox()
        self.color.addItems(COLOR_SPACES)
        self.color.setCurrentText(st["color_space"])
        cf.addRow("Working Color Space:", self.color)
        self.sdr = QCheckBox("Process Rec. 709 SDR, PAR and fields")
        self.sdr.setToolTip("Full-resolution decode. Untagged YUV defaults to limited Rec. 709. No HDR conversion.")
        self.sdr.setChecked(bool(st.get("sdr709")))
        self.sdr.setEnabled(self.color.currentText()=="Rec. 709")
        self.color.currentTextChanged.connect(lambda value: self.sdr.setEnabled(value=="Rec. 709"))
        cf.addRow(self.sdr)
        mid.addWidget(color)
        audio = QGroupBox("Audio")
        af = QFormLayout(audio)
        self.sample = QComboBox()
        for r in SAMPLE_RATES:
            self.sample.addItem(f"{r} Hz", r)
        self.sample.setCurrentIndex(max(0, self.sample.findData(int(st["sample_rate"]))))
        af.addRow("Sample Rate:", self.sample)
        self.adisplay = QComboBox()
        self.adisplay.addItems(AUDIO_DISPLAY)
        self.adisplay.setCurrentText(st["audio_display"])
        af.addRow("Display Format:", self.adisplay)
        mid.addWidget(audio)
        g.addLayout(mid)

        prev = QGroupBox("Video Previews")
        pf = QGridLayout(prev)
        self.pformat = QComboBox()
        self.pformat.addItems(PREVIEW_FORMATS)
        self.pformat.setCurrentText(st["preview_format"])
        self.pcodec = QComboBox()
        self._fill_codecs(st["preview_codec"])
        self.pw, self.ph = QSpinBox(), QSpinBox()
        for sb, v in ((self.pw, st.get("preview_w", width)), (self.ph, st.get("preview_h", height))):
            sb.setRange(16, 8192)
            sb.setValue(int(v))
        self.preset_btn = QPushButton("Reset")
        self.preset_btn.setToolTip("Preview size = frame size")
        self.preset_btn.clicked.connect(lambda: (self.pw.setValue(self.w.value()), self.ph.setValue(self.h.value())))
        pf.addWidget(QLabel("Preview File Format:"), 0, 0)
        pf.addWidget(self.pformat, 0, 1, 1, 3)
        pf.addWidget(QLabel("Codec:"), 1, 0)
        pf.addWidget(self.pcodec, 1, 1, 1, 3)
        pf.addWidget(QLabel("Width:"), 2, 0)
        pf.addWidget(self.pw, 2, 1)
        pf.addWidget(QLabel("Height:"), 2, 2)
        pf.addWidget(self.ph, 2, 3)
        pf.addWidget(self.preset_btn, 2, 4)
        g.addWidget(prev)

        self.max_depth = QCheckBox("Maximum Bit Depth")
        self.max_quality = QCheckBox("Maximum Render Quality")
        self.linear = QCheckBox("Composite in Linear Color")
        note = QLabel("Unavailable in the 8-bit renderer. Saved values are preserved.")
        note.setWordWrap(True)
        for option in (self.max_depth, self.max_quality, self.linear):
            option.setEnabled(False)
            option.setToolTip(note.text())
        self.max_depth.setChecked(bool(st["max_bit_depth"]))
        self.max_quality.setChecked(bool(st["max_render_quality"]))
        self.linear.setChecked(bool(st["linear_color"]))
        checks = QHBoxLayout()
        checks.addWidget(self.max_depth)
        checks.addWidget(self.max_quality)
        g.addLayout(checks)
        g.addWidget(self.linear)
        g.addWidget(note)
        for layout in (top, vf, cf, af, pf, g):
            layout.setSpacing(4)
        g.addStretch(1)

        self.pformat.currentTextChanged.connect(lambda _t: self._fill_codecs(None))
        self.w.valueChanged.connect(self._size_changed)
        self.h.valueChanged.connect(self._size_changed)
        for cb in (self.rate, self.mode, self.par, self.fields, self.color, self.sample):
            cb.currentIndexChanged.connect(self._custom)
        return page

    def _fill_codecs(self, current: str | None):
        self.pcodec.clear()
        self.pcodec.addItems(PREVIEW_FORMATS.get(self.pformat.currentText(), ("MPEG I-Frame",)))
        if current:
            self.pcodec.setCurrentText(current)

    def _formats(self, selected=None):
        rate = self.rate.currentData()
        modes = formats(rate)
        previous = self.display.currentData()
        mode = selected or (previous if previous not in (None, DF, NDF) else modes[0])
        self.display.blockSignals(True)
        self.display.clear()
        for key in modes:
            title = key
            if key in (DF, NDF):
                title = f"{rate:g} " + (key if DF in modes else "fps Timecode")
            self.display.addItem(title, key)
        self.display.setCurrentIndex(max(0, self.display.findData(mode)))
        self.display.blockSignals(False)
        if hasattr(self, "_last_clock"):
            old = self._last_clock
            self.start_frame = round(self.start_frame / old.fps * FrameClock(rate).fps)
        self._update_start()

    def _update_start(self):
        self._last_clock = FrameClock(self.rate.currentData(), self.display.currentData(), self.start_frame)
        self.start_btn.setText(self._last_clock.label(self.start_frame))

    def _start_time(self):
        dialog = StartTimeDialog(self._last_clock, self)
        if dialog.exec():
            self.start_frame = dialog.frame
            self._update_start()

    def set_rate(self, r: float):
        i = next((k for k in range(self.rate.count()) if abs(self.rate.itemData(k) - r) < 0.01), -1)
        if i < 0:
            self.rate.addItem(f"{rate_text(r)} frames/second", float(r))
            i = self.rate.count() - 1
        self.rate.setCurrentIndex(i)

    def _custom(self, *_):
        """A setting changed by hand: the preset no longer applies (the description says Custom)."""
        if self._sync or not hasattr(self, "tree"):
            return
        it = self.tree.currentItem()
        p = it.data(0, Qt.ItemDataRole.UserRole) if it is not None else None
        v = self.values()
        st = v["settings"]
        if p is None or (p["width"], p["height"]) != (v["width"], v["height"]) or abs(p["rate"] - v["rate"]) > 0.01 \
                or any(p[k] != st[k] for k in ("fields", "color_space", "editing_mode")):
            self.tree.blockSignals(True)
            self.tree.setCurrentItem(None)
            self.tree.clearSelection()
            self.tree.blockSignals(False)
            self._describe(None)
        else:
            self._describe(p)

    def _size_changed(self, *_):
        self.aspect.setText(f"{aspect_text(self.w.value(), self.h.value())}  (Aspect Ratio)")
        self._custom()

    # ------------------------------------------------ Tracks
    def _tracks_tab(self, tracks) -> QWidget:
        page = QWidget()
        f = QFormLayout(page)
        self.nv, self.na = QSpinBox(), QSpinBox()
        for sb, v in ((self.nv, tracks[0]), (self.na, tracks[1])):
            sb.setRange(1, 99)
            sb.setValue(v)
            sb.valueChanged.connect(self._custom)
        f.addRow("Video: tracks", self.nv)
        f.addRow("Audio: tracks (Standard)", self.na)
        f.addRow("Mix:", QLabel("Stereo"))
        return page

    # ------------------------------------------------ result
    def values(self) -> dict:
        """name, width, height (even: H.264 / yuv420p need them), fps (whole frames), rate (exact), settings,
        tracks (video, audio)."""
        rate = float(self.rate.currentData())
        st = {**self.extra, "sdr709": self.sdr.isChecked() and self.sdr.isEnabled(), "start_frame": self.start_frame, "rate": rate, "editing_mode": self.mode.currentText(), "par": self.par.currentText(),
              "fields": self.fields.currentText(), "display_format": self.display.currentData(),
              "color_space": self.color.currentText(), "sample_rate": int(self.sample.currentData()),
              "audio_display": self.adisplay.currentText(), "preview_format": self.pformat.currentText(),
              "preview_codec": self.pcodec.currentText(), "preview_w": self.pw.value(), "preview_h": self.ph.value(),
              "max_bit_depth": self.max_depth.isChecked(), "max_render_quality": self.max_quality.isChecked(),
              "linear_color": self.linear.isChecked()}
        it = self.tree.currentItem() if hasattr(self, "tree") else None
        p = it.data(0, Qt.ItemDataRole.UserRole) if it is not None else None
        if p is not None:
            st["preset"] = p["name"]
        tracks = (self.nv.value(), self.na.value()) if hasattr(self, "nv") else (2, 2)
        return {"name": self.name.text().strip() if hasattr(self, "name") else "",
                "width": self.w.value() // 2 * 2, "height": self.h.value() // 2 * 2,
                "fps": max(1, int(rate + 0.5)), "rate": rate, "settings": st, "tracks": tracks}


class ClipMismatchDialog(QDialog):
    """The first clip put into an empty sequence does not match it: change the sequence or keep it."""

    def __init__(self, parent, clip_text: str, seq_text: str):
        super().__init__(parent)
        self.setWindowTitle("Clip Mismatch Warning")
        lay = QVBoxLayout(self)
        msg = QLabel("This clip does not match the sequence's settings.\n"
                     "Change sequence to match the clip's settings?\n\n"
                     f"Clip:  {clip_text}\nSequence:  {seq_text}")
        msg.setWordWrap(True)
        lay.addWidget(msg)
        self.always = QCheckBox("Always ask")
        self.always.setChecked(True)
        lay.addWidget(self.always)
        row = QHBoxLayout()
        row.addStretch(1)
        self.change_btn = QPushButton("Change sequence settings")
        self.keep_btn = QPushButton("Keep existing settings")
        self.change_btn.setDefault(True)
        row.addWidget(self.change_btn)
        row.addWidget(self.keep_btn)
        lay.addLayout(row)
        self.change = None
        self.change_btn.clicked.connect(lambda: self._done(True))
        self.keep_btn.clicked.connect(lambda: self._done(False))

    def _done(self, change: bool):
        self.change = change
        self.accept()
