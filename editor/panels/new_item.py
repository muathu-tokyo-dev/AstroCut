"""Dialogs of File > New / Project panel > New Item (synthetic items, see synthetic.py) and the Properties
window of Project items and timeline clips.

Every item first asks for its video settings (frame size, timebase, duration, name — the open sequence's
values as a start), then what the type needs: a Color Matte its color, a Universal Counting Leader its setup
(colors and cue blips, with a preview).
"""
from __future__ import annotations

import html
import os

from PyQt6.QtCore import Qt
from PyQt6.QtGui import QColor, QPixmap
from PyQt6.QtWidgets import (QCheckBox, QColorDialog, QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout,
                             QGridLayout, QGroupBox, QHBoxLayout, QLabel, QLineEdit, QSpinBox, QTextBrowser,
                             QVBoxLayout, QWidget)

from .. import synthetic as sy
from .seq_settings import FRAME_PRESETS, FRAME_RATES
from .text_panels import color_button


class SyntheticDialog(QDialog):
    """Video Settings of a new synthetic item."""
    def __init__(self, parent, t: str, name: str, width: int, height: int, fps: int):
        super().__init__(parent)
        self.t = t
        title = sy.type_name(t)
        self.setWindowTitle(title if t == "adjust" else f"New {title}")
        v = QVBoxLayout(self)
        tip = QLabel(sy.TIPS[t])
        tip.setWordWrap(True)
        tip.setObjectName("Hint")
        v.addWidget(tip)
        box = QGroupBox("Video Settings")
        f = QFormLayout(box)
        self.w, self.h = QSpinBox(), QSpinBox()
        for sb, val in ((self.w, width), (self.h, height)):
            sb.setRange(16, 8192)
            sb.setSingleStep(2)
            sb.setValue(val)
        row = QWidget()
        rl = QHBoxLayout(row)
        rl.setContentsMargins(0, 0, 0, 0)
        rl.addWidget(QLabel("Width"))
        rl.addWidget(self.w)
        rl.addWidget(QLabel("Height"))
        rl.addWidget(self.h)
        f.addRow("Frame Size", row)
        hint = " / ".join(f"{w}×{h}" for _, w, h in FRAME_PRESETS[:3])
        self.w.setToolTip(f"The open sequence's size is the start; common sizes: {hint}")
        self.fps = QSpinBox()
        self.fps.setRange(1, 120)
        self.fps.setValue(int(round(fps)))
        self.fps.setSuffix(" frames/second")
        self.fps.setToolTip("Common timebases: " + ", ".join(str(x) for x in FRAME_RATES))
        f.addRow("Timebase", self.fps)
        par = QLabel("Square Pixels (1.0)")
        par.setObjectName("Dim")
        f.addRow("Pixel Aspect Ratio", par)
        self.dur = QDoubleSpinBox()
        self.dur.setRange(0.1, 3600)
        self.dur.setDecimals(2)
        self.dur.setSuffix(" s")
        self.dur.setValue(sy.default_duration(t))
        if t == "leader":
            self.dur.setEnabled(False)
            self.dur.setToolTip("A counting leader is always 11 seconds: 8 … 2, then 2 seconds of black")
        else:
            self.dur.setToolTip("Length when it is dragged into a sequence; the clip can be trimmed or "
                                "stretched to any length afterwards")
        f.addRow("Duration", self.dur)
        v.addWidget(box)
        if t == "bars":
            a = QLabel(f"Audio: {sy.TONE_HZ / 1000:g} kHz tone at {sy.TONE_DB} dBFS, linked on an audio track")
            a.setObjectName("Dim")
            v.addWidget(a)
        nf = QFormLayout()
        self.name = QLineEdit(name)
        nf.addRow("Name", self.name)
        v.addLayout(nf)
        if t == "color":
            n = QLabel("Next: choose the color.")
            n.setObjectName("Dim")
            v.addWidget(n)
        elif t == "leader":
            n = QLabel("Next: colors and cue blips of the leader.")
            n.setObjectName("Dim")
            v.addWidget(n)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        v.addWidget(bb)

    def values(self) -> dict:
        return {"name": self.name.text().strip() or sy.type_name(self.t), "width": self.w.value() // 2 * 2,
                "height": self.h.value() // 2 * 2, "fps": self.fps.value(), "duration": self.dur.value()}


class LeaderSetupDialog(QDialog):
    """Universal Counting Leader Setup: colors, cue blips, and a preview of the count."""
    def __init__(self, parent, opts: dict | None = None, fps: float = 30):
        super().__init__(parent)
        self.setWindowTitle("Universal Counting Leader Setup")
        self.opts = {**sy.LEADER_DEFAULT, **(opts or {})}
        self.fps = fps
        h = QHBoxLayout(self)
        left = QVBoxLayout()
        g = QGridLayout()
        self.buttons = {}
        for i, (k, label) in enumerate(sy.LEADER_FIELDS):
            g.addWidget(QLabel(label), i, 0)
            b = color_button(lambda k=k: self.opts[k], lambda c, k=k: self.set_value(k, c), self)
            g.addWidget(b, i, 1)
            self.buttons[k] = b
        left.addLayout(g)
        self.checks = {}
        for k, label in sy.LEADER_CUES:
            cb = QCheckBox(label)
            cb.setChecked(bool(self.opts[k]))
            cb.toggled.connect(lambda on, k=k: self.set_value(k, on))
            left.addWidget(cb)
            self.checks[k] = cb
        note = QLabel("The count runs 8 … 3, then “2” for one frame with the 2-pop, two seconds before "
                      "the program. Cue blips are a 1 kHz tone on a linked audio track.")
        note.setWordWrap(True)
        note.setObjectName("Hint")
        left.addWidget(note)
        left.addStretch(1)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        left.addWidget(bb)
        h.addLayout(left)
        self.preview = QLabel()
        self.preview.setFixedSize(256, 144)
        self.preview.setToolTip("Preview (the count at 7)")
        h.addWidget(self.preview)
        self._paint()

    def set_value(self, k, v):
        self.opts[k] = v
        if k in self.buttons:
            self.buttons[k].repaint_color()
        if k in self.checks and self.checks[k].isChecked() != bool(v):
            self.checks[k].setChecked(bool(v))
        self._paint()

    def _paint(self):
        img = sy.leader_image(256, 144, sy.LEADER_COUNT_START + 1.35, self.fps, self.opts)
        self.preview.setPixmap(QPixmap.fromImage(img))

    def values(self) -> dict:
        return dict(self.opts)


def pick_color(parent, start: str, title: str) -> str | None:
    c = QColorDialog.getColor(QColor(start), parent, title)
    return c.name() if c.isValid() else None


# ------------------------------------------------------------------ Properties
def _size(n: int) -> str:
    for unit in ("bytes", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return f"{n:.0f} {unit}" if unit == "bytes" else f"{n:.1f} {unit}"
        n /= 1024
    return ""


CODECS = {"h264": "H.264", "hevc": "HEVC (H.265)", "prores": "Apple ProRes", "vp8": "VP8", "vp9": "VP9",
          "av1": "AV1", "mpeg4": "MPEG-4", "mpeg2video": "MPEG-2", "mjpeg": "Motion JPEG", "dnxhd": "DNxHD/HR",
          "aac": "AAC", "mp3": "MP3", "opus": "Opus", "vorbis": "Vorbis", "flac": "FLAC", "ac3": "AC-3",
          "png": "PNG", "mjpeg_image": "JPEG"}
PROJECT_AUDIO = "48000 Hz - 32 bit floating point - Stereo"


def codec_name(c: str) -> str:
    if c.startswith("pcm_"):
        return "Uncompressed PCM"
    return CODECS.get(c, c.upper())


def media_rows(s, m) -> list[tuple[str, str]]:
    """Properties of a media file, like Premiere's: File Path, Type, File Size, Image Size, Frame Rate,
    Source Audio Format, Project Audio Format, Total Duration, Pixel Aspect Ratio, Alpha, codecs."""
    from ..timeline import fmt_tc
    pr = s.project
    off = s.is_offline(m.path)
    rows = [("File Path", m.path), ("Type", {"video": "Movie", "audio": "Audio", "image": "Still Image"}[m.kind])]
    if m.label:
        rows.insert(0, ("Name", m.display))
    if off:
        rows.append(("Status", "MEDIA OFFLINE — the file was moved, renamed or deleted"))
    else:
        try:
            rows.append(("File Size", _size(os.path.getsize(m.path))))
        except OSError:
            pass
    if m.kind != "audio":
        rows.append(("Image Size", f"{m.width} x {m.height}"))
    if m.kind == "video":
        rows.append(("Frame Rate", f"{m.fps:.2f}"))
    if m.n_audio:
        if m.sample_rate:
            ch = {1: "Mono", 2: "Stereo", 6: "5.1"}.get(m.channels, f"{m.channels} channels")
            comp = "Uncompressed" if m.acodec.startswith("pcm_") else "Compressed"
            rows.append(("Source Audio Format", f"{m.sample_rate} Hz - {comp} - {ch}"))
        else:
            rows.append(("Source Audio Format", f"{m.n_audio} stream{'s' if m.n_audio != 1 else ''}"))
        rows.append(("Project Audio Format", PROJECT_AUDIO))
        if m.n_audio > 1:
            rows.append(("Audio Streams", str(m.n_audio)))
    if m.kind != "image":
        rows.append(("Total Duration", fmt_tc(m.duration, pr.fps)))
    if m.kind != "audio":
        rows.append(("Pixel Aspect Ratio", "1.0"))
        alpha = m.kind == "image" and os.path.splitext(m.path)[1].lower() in (".png", ".webp", ".tif", ".tiff")
        rows.append(("Alpha", "Straight" if alpha else "None"))
        rows.append(("Color Space", "Rec. 709"))
    if m.vcodec and m.kind == "video":
        rows.append(("Video Codec Type", codec_name(m.vcodec)))
    if m.acodec and m.n_audio:
        rows.append(("Audio Codec Type", codec_name(m.acodec)))
    if m.proxy:
        rows.append(("Proxy", m.proxy))
    rows.append(("Used", f"{pr.clip_uses(m.path)} clip(s) / subclip(s)"))
    return rows


def item_rows(s, it: dict) -> list[tuple[str, str]]:
    rows = [("Name", it["name"]), ("Type", sy.type_name(it["type"]) + " (synthetic)"),
            ("Frame Size", f"{it['width']} × {it['height']}"), ("Timebase", f"{it['fps']:g} frames/second"),
            ("Pixel Aspect Ratio", "Square Pixels (1.0)"), ("Default Duration", f"{it['duration']:g} s")]
    if it["type"] == "color":
        rows.append(("Color", it["color"]))
    if it["type"] == "bars":
        rows.append(("Audio", f"{sy.TONE_HZ / 1000:g} kHz tone, {sy.TONE_DB} dBFS"))
    if it["type"] == "leader":
        lo = it["leader"]
        rows += [(label, lo[k]) for k, label in sy.LEADER_FIELDS]
        rows += [(label, "on" if lo[k] else "off") for k, label in sy.LEADER_CUES]
    rows.append(("Used", f"{len(s.project.synthetic_clips(it['id']))} clip(s)"))
    return rows


def clip_rows(s, c, fmt_tc) -> list[tuple[str, str]]:
    pr = s.project
    fps = pr.fps
    tr = pr.track(c.track_id)
    kinds = {"video": "Movie", "audio": "Audio", "image": "Still Image", "text": "Graphic (Text)",
             "shape": "Graphic (Shape)", "color": "Color Matte", "adjust": "Adjustment Layer",
             "nest": "Nested Sequence", "bars": "Bars and Tone", "leader": "Universal Counting Leader"}
    it = pr.synthetic(c.syn_ref) if c.syn_ref else None
    kind = sy.type_name(it["type"]) if it else kinds.get(c.kind, c.kind)
    rows = [("Clip Name", c.name), ("Type", kind + ("" if c.enabled else " (disabled)")),
            ("Track", tr.name if tr else "—"), ("Start", pr.clock.show(c.start)), ("End", pr.clock.show(c.end)),
            ("Duration", f"{pr.clock.show(c.duration, duration=True)}  ({c.duration:.3f} s)")]
    if abs(c.speed - 1) > 1e-6:
        rows.append(("Speed", f"{c.speed * 100:g} %"))
    if c.kind in ("video", "audio", "nest", "leader"):
        from ..timecode import source_clock
        src = source_clock(pr.media.get(c.path))
        rows.append(("Source In / Out", f"{src.show(c.in_point)} – {src.show(c.in_point + c.source_duration)}"))
    if c.path and not c.path.startswith("syn:"):
        m = pr.media.get(c.path)
        rows.append(("File Path", c.path))
        if s.is_offline(c.path):
            rows.append(("Status", "MEDIA OFFLINE — the file was moved, renamed or deleted"))
        elif m is not None:
            if m.kind != "audio":
                rows.append(("Source Frame Size", f"{m.width} × {m.height}"))
            if m.kind == "video":
                rows.append(("Source Frame Rate", f"{m.fps:.3f} frames/second"))
            try:
                rows.append(("File Size", _size(os.path.getsize(c.path))))
            except OSError:
                pass
    elif c.path.startswith("syn:"):
        rows.append(("Source", "generated sound (" + ("1 kHz tone" if ":tone:" in c.path else "cue blips") + ")"))
    if c.kind == "color":
        rows.append(("Color", "transparent" if c.fill == sy.TRANSPARENT else c.fill))
    if it is not None:
        rows.append(("Project Item", f"{it['name']} ({it['width']} × {it['height']}, {it['fps']:g} fps)"))
    if c.kind == "nest":
        rows.append(("Sequence", (pr.seq_meta(c.seq_ref) or {}).get("name", "—")))
    if c.kind != "audio":
        rows.append(("Effects", ", ".join(e.get("type", "") for e in c.effects) or "none"))
    if c.link_id:
        rows.append(("Linked", f"{len(pr.linked(c)) - 1} clip(s)"))
    return rows


class PropertiesDialog(QDialog):
    def __init__(self, parent, title: str, rows: list[tuple[str, str]]):
        super().__init__(parent)
        self.setWindowTitle(f"Properties for {title}")
        self.rows = rows
        lay = QVBoxLayout(self)
        # Premiere shows the facts as plain "Key: value" lines in a white, selectable text box
        self.box = QTextBrowser(self)
        self.box.setOpenLinks(False)
        self.box.setStyleSheet("QTextBrowser { background: #ffffff; color: #000000; border: 1px solid #9a9a9a;"
                               " selection-background-color: #3d7cd6; selection-color: #ffffff; }")
        lines = []
        for k, val in rows:
            text = html.escape(f"{k}: {val}")
            if str(val).startswith("MEDIA OFFLINE"):
                text = f'<span style="color:#c0261b; font-weight:bold">{text}</span>'
            lines.append(text)
        self.box.setHtml('<div style="color:#000000; line-height:135%">' + "<br>".join(lines) + "</div>")
        lay.addWidget(self.box)
        bb = QDialogButtonBox(QDialogButtonBox.StandardButton.Ok)
        bb.accepted.connect(self.accept)
        bb.rejected.connect(self.reject)
        lay.addWidget(bb)
        self.setMinimumSize(560, 380)

    def text(self) -> str:
        return self.box.toPlainText()
