"""Text layer controls for the Effect Controls panel."""
from copy import deepcopy

from PyQt6.QtCore import QPointF, QRectF, Qt, QSignalBlocker
from PyQt6.QtGui import QColor, QFont, QFontDatabase, QGuiApplication, QPainter, QPen
from PyQt6.QtWidgets import (QCheckBox, QColorDialog, QComboBox, QFontComboBox, QFrame,
                             QHBoxLayout, QLabel, QPlainTextEdit, QPushButton, QSizePolicy,
                             QSlider, QToolButton, QVBoxLayout, QWidget)

from .. import graphics, synthetic
from ..model import Clip
from ..widgets import ScrubSpin

STYLE = """
QWidget#TextInspector, #TextInspector QWidget { background:#1e1e1e; }
#TextInspector QPushButton#LayerName { border:0; background:transparent; color:#b4b4b4;
                                       padding:0; text-align:left; font:12px 'Segoe UI'; }
#TextInspector QToolButton#Flat:checked { background:transparent; }
#TextInspector QLabel, #TextInspector QCheckBox { color:#b4b4b4; font:12px 'Segoe UI'; background:transparent; }
#TextInspector QToolButton { background:transparent; border:0; padding:0; color:#bbb; }
#TextInspector QToolButton:hover { background:#373737; }
#TextInspector QToolButton:checked { background:#494949; border-radius:4px; }
#TextInspector QComboBox { background:#0e0e0e; border:1px solid #383838; border-radius:4px;
                           color:#ddd; font:12px 'Segoe UI'; padding:2px 5px; min-height:18px; }
#TextInspector QComboBox:disabled { background:#303030; color:#707070; }
#TextInspector QDoubleSpinBox#Value { background:transparent; color:#32a3ff; border:0;
                                     padding:0; font:12px 'Segoe UI'; min-width:0; }
#TextInspector QDoubleSpinBox#Value:disabled { color:#606060; }
#TextInspector QDoubleSpinBox#Value:focus { background:#101010; }
#TextInspector QSlider::groove:horizontal { height:2px; background:#505050; border-radius:1px; }
#TextInspector QSlider::handle:horizontal { background:#1e1e1e; border:2px solid #bcbcbc;
                                            width:10px; height:10px; margin:-6px 0; border-radius:7px; }
#TextInspector QCheckBox::indicator { width:11px; height:11px; }
#TextInspector QFrame#Rule { background:#323232; border:none; }
"""


def stack(parent=None, margin=0, gap=3):
    v = QVBoxLayout(parent)
    v.setContentsMargins(margin, 0, 4, 0)
    v.setSpacing(gap)
    return v


def row(layout, gap=4, inset=0):
    h = QHBoxLayout()
    h.setContentsMargins(inset, 0, 0, 0)
    h.setSpacing(gap)
    layout.addLayout(h)
    return h


def rule(layout):
    line = QFrame()
    line.setObjectName("Rule")
    line.setFixedHeight(1)
    layout.addWidget(line)


class Glyph(QToolButton):
    """Small vector glyphs, drawn in logical pixels at the monitor's scale."""
    def __init__(self, name, hint, fn, checked=None, size=23):
        super().__init__()
        self.name = name
        if name in ("eye", "timer", "fold"):
            self.setObjectName("Flat")
        self.setToolTip(hint)
        self.setAccessibleName(hint)
        self.setFixedSize(size, size)
        self.setAutoRaise(True)
        if checked is not None:
            self.setCheckable(True)
            self.setChecked(checked)
        self.clicked.connect(fn)

    def paintEvent(self, event):
        super().paintEvent(event)
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.translate(self.width()/2, self.height()/2)
        n = self.name
        col = QColor("#747474" if not self.isEnabled() else
                     "#34a4ff" if self.isChecked() and n == "timer" else "#bdbdbd")
        p.setPen(QPen(col, 1.35))
        line = p.drawLine
        if n.startswith("align"):
            ix = int(n[-1])
            for i, length in enumerate((13, 10, 13, 8, 12)):
                if ix >= 3 and (i < 4 or ix == 6):
                    length = 13
                x = (-6, -length//2, 6-length)[ix % 3]
                line(x, 3*i-6, x+length, 3*i-6)
        elif n.startswith("vert"):
            y = (-6, -3, 0)[int(n[-1])]
            for i in range(3):
                line(-6, y+3*i, 6, y+3*i)
        elif n == "drop":
            p.rotate(45)
            p.fillRect(-2, -9, 5, 8, col)
            line(-4, -1, 4, -1)
            p.drawRoundedRect(QRectF(-1.7, -1, 3.4, 9), 1.4, 1.4)
            line(0, 8, 0, 10)
        elif n == "reset":
            p.setPen(QPen(col, 2))
            p.drawArc(QRectF(-6, -5, 13, 13), 15*16, 140*16)
            line(-7, -5, -7, 0)
            line(-7, 0, -2, 0)
            line(-8, 5, 8, 5)
        elif n == "timer":
            p.drawEllipse(QRectF(-5, -4, 10, 10))
            line(0, -4, 0, -7)
            line(-2, -7, 2, -7)
            line(-4, -3, -6, -5)
        elif n == "eye":
            p.drawEllipse(QRectF(-6, -3.5, 12, 7))
            p.setBrush(col)
            p.drawEllipse(QPointF(), 2., 2.)
            if not self.isChecked():
                line(-6, 6, 6, -6)
        elif n == "fold":
            if self.isChecked():
                p.rotate(90)
            p.setPen(QPen(col, 2))
            line(-2, -4, 2, 0)
            line(2, 0, -2, 4)
        elif n in ("+", "-"):
            line(-5, 0, 5, 0)
            if n == "+":
                line(0, -5, 0, 5)
        else:
            font = QFont("Segoe UI")
            metrics = n in ("VA", "V/A", "Aᵃ", "⇥", "あ")
            font.setPixelSize(11 if metrics else 13)
            font.setBold(n == "B")
            font.setItalic(n == "I")
            font.setUnderline(n == "U")
            p.setFont(font)
            if metrics:
                line(-7, 6, 7, 6)
                line(-7, 6, -5, 4)
                line(7, 6, 5, 4)
                p.translate(0, -3)
            p.drawText(QRectF(-13, -11, 26, 22), Qt.AlignmentFlag.AlignCenter,
                       "T" if n in ("B", "I", "U") else n)
        p.end()


class Dropper(Glyph):
    def __init__(self, setter):
        super().__init__("drop", "Pick a screen color (Esc to cancel)", self.start)
        self.setter = setter
        self.active = False

    def start(self):
        self.active = True
        self.grabMouse(Qt.CursorShape.CrossCursor)
        self.grabKeyboard()

    def cancel(self):
        if self.active:
            self.active = False
            self.releaseKeyboard()
            self.releaseMouse()

    def hideEvent(self, event):
        self.cancel()
        super().hideEvent(event)

    def keyPressEvent(self, event):
        if self.active and event.key() == Qt.Key.Key_Escape:
            self.cancel()
        else:
            super().keyPressEvent(event)

    def mousePressEvent(self, event):
        if not self.active:
            return super().mousePressEvent(event)
        pt = event.globalPosition().toPoint()
        self.cancel()
        screen = QGuiApplication.screenAt(pt)
        if screen and event.button() == Qt.MouseButton.LeftButton:
            pos = pt-screen.geometry().topLeft()
            pixel = screen.grabWindow(0, pos.x(), pos.y(), 1, 1)
            if not pixel.isNull():
                self.setter(pixel.toImage().pixelColor(0, 0).name())


def number(h, hint, value, setter, low=-1000, high=1000, decimals=0, suffix=""):
    sp = ScrubSpin()
    sp.setAccessibleName(hint)
    sp.setToolTip(hint)
    sp.setDecimals(decimals)
    sp.setRange(low, high)
    sp.setValue(value)
    sp.setSuffix(suffix)
    sp.setMinimumWidth(28)
    sp.setMaximumWidth(74)
    sp.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
    sp.valueChanged.connect(setter)
    h.addWidget(sp, 1)
    return sp


def swatch(h, name, color, setter, enabled=True):
    b = QPushButton()
    b.setAccessibleName(name + " color")
    b.setFixedSize(42, 21)

    def paint(active):
        b.setEnabled(active)
        bg = b.color if active or name == "Stroke" else "#494949"
        b.setStyleSheet(f"QPushButton {{background:{bg}; border:1px solid #454545; border-radius:0; padding:0;}}")
        b.setToolTip(b.color)

    def change(value):
        b.color = value
        paint(b.isEnabled())
        setter(value)

    def pick():
        chosen = QColorDialog.getColor(QColor(b.color), b, name)
        if chosen.isValid():
            change(chosen.name())

    b.color = color
    b.clicked.connect(pick)
    h.addWidget(b)
    drop = Dropper(change)
    h.addWidget(drop)

    def enable(on):
        paint(on)
        drop.setEnabled(on)
    enable(enabled)
    return enable


class TextInspector(QWidget):
    def __init__(self, ec, c):
        super().__init__()
        self.ec, self.c, self.s = ec, c, ec.s
        self.opts = c.text_options
        self.setObjectName("TextInspector")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(STYLE)
        self.setMinimumWidth(260)
        self.setEnabled(not self.locked())
        outer = stack(self, gap=0)
        main = self.main = QWidget()
        header = row(outer, 0)
        self.main_fold = Glyph("fold", "Text layer", main.setVisible, True, 16)
        header.addWidget(self.main_fold)
        header.addWidget(Glyph("eye", "Show text", lambda on: self.option("hidden", not on),
                               not self.opts.get("hidden"), 18))
        self.title = QPushButton()
        self.title.setObjectName("LayerName")
        self.title.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
        self.title.setToolTip("Edit source text")
        self.title.clicked.connect(self.edit)
        header.addWidget(self.title, 1)
        header.addWidget(Glyph("reset", "Reset text and transform", lambda: self.reset(True), size=20))
        rule(outer)
        outer.addWidget(main)
        body = stack(main, 12, 2)
        src = QWidget()
        h = row(body, 0)
        self.fold = Glyph("fold", "Show Source Text", src.setVisible, True, 16)
        h.addWidget(self.fold)
        self.clock = Glyph("timer", "Toggle Source Text animation", self.animate_text,
                           bool(self.opts.get("source_keys")), 18)
        h.addWidget(self.clock)
        h.addWidget(QLabel("Source Text"), 1)
        h.addWidget(Glyph("reset", "Reset Source Text style", lambda: self.reset(False), size=20))
        body.addWidget(src)
        self.source = src
        v = stack(src, 20, 7)
        self.field = ec.text_field = QPlainTextEdit(graphics.source_text(c, self.s.playhead))
        self.field.setFixedHeight(56)
        self.field.setAccessibleName("Edit source text")
        self.field.textChanged.connect(self.edit_value)
        self.field.hide()
        v.addWidget(self.field)
        self.font_controls(v)
        self.appearance(v)
        rule(body)
        self.transform(body)
        self.refresh()

    def locked(self):
        return (self.s.track_locked(self.c.track_id) or
                any(x.get("base") and x.get("locked") for x in self.c.graphic_layers))

    def apply(self, **updates):
        if self.s.primary() is not self.c or self.locked():
            return
        for name, value in updates.items():
            setattr(self.c, name, value)
        item = self.s.project.synthetic(self.c.syn_ref)
        if item and item.get("original") == self.c.id:
            item.update(style=synthetic.text_style(self.c), name=self.c.name)
            self.ec._text_update.start(120)
        self.s.live()

    def option(self, key, value):
        self.apply(text_options={**self.c.text_options, key: value})
        self.opts = self.c.text_options

    def reset(self, motion):
        attrs = graphics.base_style(Clip("text", "", 0., 1.))
        for key in ("text", "paragraph_width", "shape_points"):
            attrs.pop(key)
        attrs["text_options"] = {k: v for k, v in self.opts.items()
                                 if k == "source_keys" or (not motion and k in ("horizontal", "uniform", "hidden"))}
        if motion:
            self.c.keyframes.pop("text_horizontal", None)
        else:
            attrs.pop("text_horizontal")
        self.apply(**attrs)
        if motion:
            self.ec._reset_attrs(("pos_x", "pos_y", "scale", "rotation", "anchor_x", "anchor_y", "opacity"), self.c)
        else:
            self.ec.rebuild()

    def edit(self):
        self.main.show()
        self.main_fold.setChecked(True)
        self.source.show()
        self.fold.setChecked(True)
        self.field.show()
        self.ec.scroll.ensureWidgetVisible(self.field)
        self.field.setFocus()
        self.field.selectAll()

    def animate_text(self, on):
        text = graphics.source_text(self.c, self.s.playhead)
        keys = self.opts.get("source_keys", [])
        if not on and keys and not self.ec.confirm_clear_keys("Source Text", len(keys)):
            self.clock.setChecked(True)
            return
        if not on:
            self.apply(text=text)
        at = max(0., min(self.c.duration, self.s.playhead-self.c.start))
        self.option("source_keys", [[at, text]] if on else [])

    def edit_value(self):
        value = self.field.toPlainText()
        keys = self.opts.get("source_keys")
        if keys:
            at = round(min(self.c.duration, max(0., self.s.playhead-self.c.start)), 4)
            self.option("source_keys", sorted([[at, value], *[k for k in keys if abs(k[0]-at) > .001]]))
        else:
            self.apply(text=value)

    def font_controls(self, v):
        c, opts = self.c, self.opts
        family = QFontComboBox()
        family.setAccessibleName("Font family")
        family.setMinimumContentsLength(6)
        family.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        family.setCurrentFont(QFont(c.font_family))
        v.addWidget(family)
        style = QComboBox()
        style.setAccessibleName("Font style")
        style.setMinimumWidth(100)
        style.setMaximumWidth(175)
        row(v).addWidget(style, 0, Qt.AlignmentFlag.AlignLeft)

        def styles(name):
            with QSignalBlocker(style):
                style.clear()
                style.addItems(QFontDatabase.styles(name) or ["Regular"])
                selected = self.opts.get("style")
                style.setCurrentText(selected if selected in QFontDatabase.styles(name) else "Regular")

        def change_family(font):
            self.opts = {**self.opts, "style": ""}
            styles(font.family())
            self.apply(font_family=font.family(), text_options=self.opts)

        styles(c.font_family)
        family.currentFontChanged.connect(change_family)
        style.textActivated.connect(lambda value: self.option("style", value))
        h = row(v, 5)
        for name, key in (("B", "bold"), ("I", "italic")):
            h.addWidget(Glyph(name, "Faux "+key.title(), lambda on, k=key: self.apply(**{k: on}), getattr(c, key)))
        self.choice(h, "caps", [("TT", "All Caps", "all"), ("Tᴛ", "Small Caps", "small")], "")
        self.choice(h, "script", [("T¹", "Superscript", "sup"), ("T₁", "Subscript", "sub")], "")
        h.addWidget(Glyph("U", "Underline", lambda on: self.option("underline", on), opts.get("underline", False)))
        h.addStretch()
        h = row(v)
        h.addWidget(QLabel("Font Size"))
        h.addStretch(3)
        size = number(h, "Font Size", c.font_size, lambda n: self.apply(font_size=int(n)), 6, 600)
        size.setAlignment(Qt.AlignmentFlag.AlignRight)
        slider = QSlider(Qt.Orientation.Horizontal)
        slider.setAccessibleName("Font Size")
        slider.setRange(1, 400)
        slider.setValue(c.font_size)
        slider.setFixedHeight(16)
        slider.valueChanged.connect(lambda n: size.setValue(max(6, n)))
        def follow_size(n):
            with QSignalBlocker(slider):
                slider.setValue(int(n))
        size.valueChanged.connect(follow_size)
        v.addWidget(slider)
        h = row(v, 5)
        alignments = ("left", "center", "right", "justify_left", "justify_center", "justify_right", "justify_all")
        self.choice(h, "align", [("align"+str(i), a.replace("_", " ").title(), a)
                                 for i, a in enumerate(alignments)], "center")
        h.addStretch()
        h = row(v, 5)
        self.choice(h, "vertical", [("vert"+str(i), "Paragraph "+a, a)
                                    for i, a in enumerate(("top", "middle", "bottom"))],
                    "middle" if c.paragraph_width else "top")
        self.choice(h, "direction", [("▸¶", "Left to right", "ltr"), ("¶◂", "Right to left", "rtl")], "ltr")
        h.addStretch()
        for group in ((("VA", "tracking", -500, 2000), ("V/A", "kerning", -500, 2000), ("↕A", "leading", 0, 1200)),
                      (("Aᵃ", "baseline", -500, 500), ("⇥", "tab", 1, 2000), ("あ", "tsume", 0, 80))):
            h = row(v, 3)
            for label, key, low, high in group:
                icon = Glyph(label, key.title(), lambda: None)
                icon.setFocusPolicy(Qt.FocusPolicy.NoFocus)
                icon.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents)
                icon.setToolTip(key.title())
                h.addWidget(icon)
                sp = number(h, key.title(), opts.get(key, 400 if key == "tab" else 0),
                            lambda n, k=key: self.option(k, n), low, high)
                if key == "kerning":
                    sp.setEnabled(False)
                    sp.setToolTip("Automatic font kerning")
            h.addStretch(1)

    def choice(self, h, key, items, default):
        buttons = {}
        def choose(on, value):
            if not on and default:
                buttons[value].setChecked(True)
                return
            for val, button in buttons.items():
                button.setChecked(on and val == value)
            self.option(key, value if on else "")
        for glyph, name, value in items:
            button = Glyph(glyph, name, lambda on, val=value: choose(on, val), self.opts.get(key, default) == value)
            buttons[value] = button
            h.addWidget(button)

    def appearance(self, v):
        c, opts = self.c, self.opts
        for name in ("Fill", "Stroke", "Background", "Shadow"):
            if name != "Fill":
                v.addSpacing(3)
                rule(v)
                v.addSpacing(2)
            h = row(v)
            h.addWidget(QLabel(name), 1)
            if name in ("Stroke", "Shadow"):
                h.addWidget(Glyph("+", "Add "+name, lambda _, n=name: self.add_layer(n), size=20))
            h = row(v, 6)
            on = QCheckBox()
            on.setAccessibleName("Enable "+name)
            h.addWidget(on)
            if name == "Fill":
                on.setChecked(opts.get("fill", True))
                enable = swatch(h, name, c.color, lambda x: self.apply(color=x), on.isChecked())
                on.toggled.connect(lambda b: self.option("fill", b))
                on.toggled.connect(enable)
                h.addStretch()
            elif name == "Background":
                on.setChecked(c.bg_enabled)
                enable = swatch(h, name, c.bg_color, lambda x: self.apply(bg_color=x), c.bg_enabled)
                on.toggled.connect(lambda b: self.apply(bg_enabled=b))
                on.toggled.connect(enable)
                opacity = number(h, "Background opacity", c.bg_opacity*100,
                                 lambda n: self.apply(bg_opacity=n/100), 0, 100, suffix=" %")
                opacity.setVisible(c.bg_enabled)
                on.toggled.connect(opacity.setVisible)
                h.addStretch(2)
            elif name == "Stroke":
                on.setChecked(c.outline_width > 0)
                enable = swatch(h, name, c.outline_color, lambda x: self.apply(outline_color=x), on.isChecked())
                on.toggled.connect(enable)
                width = number(h, "Stroke width", c.outline_width or opts.get("last_width", 4),
                               lambda n: self.apply(outline_width=n), .1, 100, 1, " px")
                width.setEnabled(on.isChecked())
                on.toggled.connect(width.setEnabled)
                on.toggled.connect(lambda b: self.set_stroke(b, width.value()))
                mode = self.position(h, opts.get("stroke_position", "Outer"),
                                     lambda x: self.option("stroke_position", x))
                mode.setEnabled(on.isChecked())
                on.toggled.connect(mode.setEnabled)
                for i, stroke in enumerate(opts.get("strokes", [])):
                    sub = row(v)
                    sub.addWidget(Glyph("-", "Remove stroke", lambda _, j=i: self.remove("Stroke", j), size=16))
                    swatch(sub, "Stroke", stroke["color"], lambda x, j=i: self.modify("Stroke", j, color=x))
                    number(sub, "Stroke width", stroke["width"], lambda n, j=i: self.modify("Stroke", j, width=n),
                           .1, 100, 1, " px")
                    self.position(sub, stroke["position"], lambda x, j=i: self.modify("Stroke", j, position=x))
            else:
                on.setChecked(bool(c.shadows))
                shadow = (c.shadows or opts.get("saved_shadows") or [self.shadow()])[0]
                swatch(h, name, shadow["color"], lambda x: self.modify("Shadow", 0, color=x), bool(c.shadows))
                on.toggled.connect(self.toggle_shadow)
                h.addStretch()
                for i, shadow in enumerate(c.shadows):
                    if i:
                        sub = row(v)
                        swatch(sub, name, shadow["color"], lambda x, j=i: self.modify("Shadow", j, color=x))
                        sub.addStretch()
                        sub.addWidget(Glyph("-", "Remove shadow", lambda _, j=i: self.remove("Shadow", j)))
                    for pair in (("dx", "dy"), ("blur", "opacity")):
                        sub = row(v)
                        for key in pair:
                            sub.addWidget(QLabel({"dx": "X", "dy": "Y"}.get(key, key.title())))
                            f = 100 if key == "opacity" else 1
                            number(sub, "Shadow "+key, shadow.get(key, .75 if key == "opacity" else 0)*f,
                                   lambda n, k=key, j=i, scale=f: self.modify("Shadow", j, **{k:n/scale}),
                                   -300 if key in ("dx", "dy") else 0, 100 if f > 1 else 300)
        rule(v)
        mask = QCheckBox("Mask with Text")
        mask.setToolTip("Use the text as an alpha mask for other layers in this graphic.")
        mask.setChecked(opts.get("mask_text", False))
        mask.toggled.connect(lambda b: self.option("mask_text", b))
        v.addWidget(mask)

    def set_stroke(self, enabled, width):
        self.option("last_width", width)
        self.apply(outline_width=width if enabled else 0.)

    @staticmethod
    def position(h, value, fn):
        pos = QComboBox()
        pos.setAccessibleName("Stroke position")
        pos.addItems(["Outer", "Center", "Inner"])
        pos.setCurrentText(value)
        pos.setMinimumContentsLength(4)
        pos.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        pos.setMaximumWidth(110)
        pos.textActivated.connect(fn)
        h.addWidget(pos, 2)
        return pos

    @staticmethod
    def shadow():
        return dict(color="#000000", dx=5, dy=5, blur=8, opacity=.75)

    def toggle_shadow(self, on):
        if not on:
            self.option("saved_shadows", deepcopy(self.c.shadows))
        self.apply(shadows=(self.opts.get("saved_shadows") or [self.shadow()]) if on else [])
        self.ec.rebuild()

    def modify(self, kind, i, **changes):
        if kind == "Stroke":
            layers = deepcopy(self.opts["strokes"])
            layers[i].update(changes)
            self.option("strokes", layers)
        else:
            layers = deepcopy(self.c.shadows)
            layers[i].update(changes)
            self.apply(shadows=layers)

    def add_layer(self, kind):
        if kind == "Stroke":
            if self.c.outline_width:
                other = dict(color="#000000", width=self.c.outline_width+2, position="Outer")
                self.option("strokes", [other, *self.opts.get("strokes", [])])
            else:
                self.set_stroke(True, self.opts.get("last_width", 4.))
        else:
            self.apply(shadows=[*self.c.shadows, self.shadow()])
        self.ec.rebuild()

    def remove(self, kind, i):
        if kind == "Stroke":
            self.option("strokes", [x for j, x in enumerate(self.opts["strokes"]) if j != i])
        else:
            self.apply(shadows=[x for j, x in enumerate(self.c.shadows) if j != i])
        self.ec.rebuild()

    def transform(self, v):
        self.props, self.timers = {}, []
        content = QWidget()
        h = row(v, 14)
        h.addWidget(Glyph("fold", "Show Transform", content.setVisible, True, 18))
        h.addWidget(QLabel("Transform"), 1)
        v.addWidget(content)
        layout = stack(content, 12, 1)
        pr = self.s.project
        for name, attrs, factors in (
                ("Position", ("pos_x", "pos_y"), (pr.width, pr.height)),
                ("Scale", ("scale",), (100,)),
                ("Horizontal Scale", ("text_horizontal",), (100,)),
                ("Rotation", ("rotation",), (1,)),
                ("Opacity", ("opacity",), (100,)),
                ("Anchor Point", ("anchor_x", "anchor_y"), (pr.width, pr.height))):
            rule(layout)
            h = row(layout, 1)
            if len(attrs) == 1:
                slider = QSlider(Qt.Orientation.Horizontal)
                slider.setAccessibleName(name+" slider")
                slider.hide()
                h.addWidget(Glyph("fold", "Show "+name+" slider", slider.setVisible, False, 14))
                layout.addWidget(slider)
            else:
                h.addSpacing(14)
            timer = Glyph("timer", "Toggle "+name+" animation",
                          lambda on, a=attrs: self.animate(a, on), False, 19)
            self.timers.append((timer, attrs))
            h.addWidget(timer)
            label = QLabel(name)
            label.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Fixed)
            label.setMinimumWidth(75)
            h.addWidget(label, 2)
            for a, f in zip(attrs, factors):
                limits = {"scale": (0, 2000), "text_horizontal": (1, 1000),
                          "rotation": (-3600, 3600), "opacity": (0, 100)}
                sp = number(h, a.replace("_", " ").title(), 0,
                            lambda n, k=a, factor=f: self.change_prop(k, n/factor),
                            *limits.get(a, (-2*f, 3*f)), 1, " %" if a == "opacity" else "")
                offset = .5 if a.startswith("anchor_") else 0.
                self.props[a] = (sp, f, offset)
            if len(attrs) == 1:
                h.addStretch(1)
                slider.setRange(int(sp.minimum()), int(sp.maximum()))
                slider.valueChanged.connect(sp.setValue)
                sp.slider = slider
            reset = Glyph("reset", "Reset "+name, lambda _, a=attrs: self.reset_props(a), size=20)
            h.addWidget(reset)
            if name == "Horizontal Scale":
                uniform = QCheckBox("Uniform Scale")
                uniform.setChecked(self.opts.get("uniform", True))
                uniform.toggled.connect(lambda b: self.option("uniform", b))
                for widget in (label, timer, sp, reset, slider):
                    widget.setDisabled(uniform.isChecked())
                    uniform.toggled.connect(widget.setDisabled)
                row(layout, inset=95).addWidget(uniform)

    def reset_props(self, attrs):
        if attrs == ("text_horizontal",):
            self.c.keyframes.pop("text_horizontal", None)
            self.apply(text_horizontal=1.)
        else:
            self.ec._reset_attrs(attrs, self.c)

    def change_prop(self, attr, value):
        if self.locked() or self.s.primary() is not self.c:
            return
        self.c.set_value(attr, self.s.playhead, value + self.props[attr][2])
        self.apply()

    def animate(self, attrs, on):
        n = sum(len(self.c.keyframes.get(a, [])) for a in attrs)
        if not on and n and not self.ec.confirm_clear_keys(attrs[0], n):
            self.refresh()
            return
        for a in attrs:
            if self.c.animated(a) != on:
                self.c.toggle_animation(a, self.s.playhead)
        self.s.commit()
        self.refresh()

    def refresh(self):
        text = graphics.source_text(self.c, self.s.playhead)
        self.opts = self.c.text_options
        self.title.setText("Text ("+text.replace("\n", " ")[:35]+")")
        if self.field.toPlainText() != text:
            with QSignalBlocker(self.field):
                self.field.setPlainText(text)
        for attr, (sp, factor, offset) in self.props.items():
            if not sp.scrubbing and not sp.editing:
                with QSignalBlocker(sp):
                    sp.setValue((self.c.value(attr, self.s.playhead)-offset)*factor)
            if hasattr(sp, "slider"):
                with QSignalBlocker(sp.slider):
                    sp.slider.setValue(round(sp.value()))
        for timer, attrs in self.timers:
            timer.setChecked(any(self.c.animated(a) for a in attrs))
