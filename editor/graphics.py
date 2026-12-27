"""Đồ họa: chữ (gradient, viền, nhiều lớp bóng đổ, nền tự co giãn) và hình khối. Có cache."""
from __future__ import annotations

import json
from collections import OrderedDict

import cv2
import numpy as np
from PyQt6.QtCore import QPointF, QRectF, Qt
from PyQt6.QtGui import (QBrush, QColor, QFont, QFontMetricsF, QImage, QLinearGradient, QPainter, QPainterPath,
                         QPen)

from .model import Clip
from PyQt6.QtGui import QTransform

_cache: OrderedDict = OrderedDict()
_CACHE_MAX = 300


def base_style(clip):
    if clip.kind == "text":
        attrs = ("text", "text_options", "text_horizontal", "font_family", "font_size", "bold", "italic", "color", "gradient", "color2",
                 "outline_color", "outline_width", "bg_enabled", "bg_color", "bg_opacity", "shadows")
    else:
        attrs = ("shape", "shape_w", "shape_h", "fill", "stroke_color", "stroke_width", "radius")
    from copy import deepcopy
    return {a: deepcopy(getattr(clip, a)) for a in (*attrs, "paragraph_width", "shape_points")}


def _key(clip, H):
    return json.dumps([clip.kind, H, clip.graphic_layers, clip.graphic_groups, base_style(clip)], ensure_ascii=False)


def qimage_to_np(img: QImage) -> np.ndarray:
    img = img.convertToFormat(QImage.Format.Format_ARGB32_Premultiplied)
    ptr = img.constBits()
    ptr.setsize(img.sizeInBytes())
    return np.frombuffer(ptr, np.uint8).reshape(img.height(), img.bytesPerLine() // 4, 4)[:, : img.width()].copy()


def np_to_qimage_premul(arr: np.ndarray) -> QImage:
    arr = np.ascontiguousarray(arr)
    q = QImage(arr.data, arr.shape[1], arr.shape[0], arr.strides[0], QImage.Format.Format_ARGB32_Premultiplied)
    return q.copy()


def ancestors(item):
    return [gid for gid in [item.get("group"), *reversed(item.get("parents", []))] if gid]


def inherited(clip,item,flag):
    return item.get(flag) or any(clip.graphic_groups.get(gid,{}).get(flag) for gid in ancestors(item))


def parts(clip, W, H, t):
    """Yield each visible bitmap and the same local transform for paint and hit testing."""
    for item in clip.graphic_layers:
        if inherited(clip,item,"hidden"):
            continue
        def value(field):
            return clip.value(f"layer:{item['id']}:{field}", t)
        alpha = value("opacity")
        if alpha <= 0:
            continue
        pin = item.get("pin", "Center")
        aspect = item.get("aspect", W / H) if pin != "Center" else W / H
        width = round(aspect * H)
        height = H
        if pin in ("Top", "Bottom"):
            width, height = W, round(W/aspect)
        child = clip if item.get("base") else Clip(item["kind"], "", 0., clip.duration, **item["style"])
        part = _render_text(child, width, height) if child.kind == "text" else _render_shape(child, width, height)
        if part is None:
            continue
        origin = 0 if pin == "Left" else W - width if pin == "Right" else (W - width) / 2
        transform = QTransform()
        top = H - height if pin == "Bottom" else 0
        transform.translate(origin + width*(.5+value("x")), top + height*(.5+value("y")))
        transform.rotate(value("rotation"))
        transform.scale(value("scale"), value("scale"))
        transform.translate(-part.width()/2, -part.height()/2)
        yield item, part, transform, alpha


def source_text(clip, t):
    value = clip.text
    for at, text in clip.text_options.get("source_keys", []):
        if at > t - clip.start + 1e-6:
            break
        value = text
    return value


def layer(clip: Clip, W: int, H: int, t=None) -> QImage | None:
    """Ảnh lớp đồ họa (đã nhân alpha), đặt tâm tại vị trí của clip."""
    t = clip.start if t is None else t
    if clip.kind == "text" and (clip.text_options.get("source_keys") or clip.animated("text_horizontal")):
        from dataclasses import replace
        clip = replace(clip, text=source_text(clip, t), text_horizontal=clip.value("text_horizontal", t))
    animated = [a for a in clip.keyframes if a.startswith("layer:")]
    key = _key(clip, H) + f"|{W}" + repr([(a, clip.value(a, t)) for a in animated])
    img = _cache.get(key)
    if img is not None:
        _cache.move_to_end(key)
        return img
    render = lambda c: _render_text(c,W,H) if c.kind=="text" else _render_shape(c,W,H)
    masking = clip.kind == "text" and clip.text_options.get("mask_text")
    if not clip.graphic_layers:
        img = None if masking else render(clip)
        if img is None:
            return None
    else:
        img = QImage(W,H,QImage.Format.Format_ARGB32_Premultiplied)
        img.fill(Qt.GlobalColor.transparent)
        painter = QPainter(img)
        try:
            if masking:
                matte = QImage(W, H, QImage.Format.Format_ARGB32_Premultiplied)
                matte.fill(Qt.GlobalColor.transparent)
            for item, part, transform, alpha in parts(clip, W, H, t):
                if masking and item.get("base"):
                    with QPainter(matte) as pen:
                        pen.setTransform(transform)
                        pen.setOpacity(alpha)
                        pen.drawImage(QPointF(), part)
                    continue
                painter.setTransform(transform)
                painter.setOpacity(alpha)
                painter.drawImage(QPointF(), part)
            if masking:
                painter.resetTransform()
                painter.setOpacity(1.)
                painter.setCompositionMode(QPainter.CompositionMode.CompositionMode_DestinationIn)
                painter.drawImage(0, 0, matte)
        finally:
            painter.end()
    if animated:  # avoid retaining hundreds of full-size frames during animated titles
        return img
    _cache[key] = img
    while len(_cache) > _CACHE_MAX:
        _cache.popitem(last=False)
    return img


def make_font(clip: Clip, H: int) -> QFont:
    from PyQt6.QtGui import QFontDatabase
    opts = clip.text_options
    style = opts.get("style")
    f = QFontDatabase.font(clip.font_family, style, 12) if style else QFont(clip.font_family)
    px = clip.font_size * H / 1080
    f.setPixelSize(max(1, round(px * (.65 if opts.get("script") else 1.))))
    if not style or clip.bold:
        f.setBold(clip.bold)
    if not style or clip.italic:
        f.setItalic(clip.italic)
    if opts.get("caps"):
        f.setCapitalization(QFont.Capitalization.AllUppercase if opts["caps"] == "all"
                            else QFont.Capitalization.SmallCaps)
    if opts.get("tracking") or opts.get("tsume"):
        spacing = (opts.get("tracking", 0) - 10*opts.get("tsume", 0))*px/1000
        f.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, spacing)
    return f


def _render_text(clip: Clip, W: int, H: int, *, outline=False) -> QImage | tuple | None:
    text = clip.text or ""
    if not text.strip() or clip.text_options.get("hidden"):
        return None
    k = H / 1080
    font = make_font(clip, H)
    fm = QFontMetricsF(font)
    opts = clip.text_options
    lines = text.split("\n")
    if opts.get("direction"):
        mark = "\u200f" if opts["direction"] == "rtl" else "\u200e"
        lines = [mark+line for line in lines]
    if "\t" in text:
        tab = max(1., opts.get("tab", 400)*k)
        space = max(1., fm.horizontalAdvance(" "))
        def expand(line):
            first, *rest = line.split("\t")
            for word in rest:
                first += " "*max(1, round((tab-fm.horizontalAdvance(first)%tab)/space)) + word
            return first
        lines = [expand(line) for line in lines]
    if clip.paragraph_width > 0:
        from PyQt6.QtGui import QTextLayout, QTextOption
        wrapped = []
        for paragraph in lines:
            if not paragraph:
                wrapped.append("")
                continue
            layout = QTextLayout(paragraph,font)
            option = QTextOption()
            option.setWrapMode(QTextOption.WrapMode.WrapAtWordBoundaryOrAnywhere)
            layout.setTextOption(option)
            layout.beginLayout()
            encoded = paragraph.encode("utf-16-le")
            while (line := layout.createLine()).isValid():
                line.setLineWidth(max(8,clip.paragraph_width*W))
                i = 2*line.textStart()
                wrapped.append(encoded[i:i+2*line.textLength()].decode("utf-16-le"))
            layout.endLayout()
        lines = wrapped
    lh = max(1., opts.get("leading", 0)*k or fm.height())
    widths = [fm.horizontalAdvance(l) for l in lines]
    bw, bh = max(widths), fm.height() + lh*(len(lines)-1)
    align = opts.get("align", "center")
    if clip.paragraph_width and "align" in opts:
        bw = max(bw, clip.paragraph_width*W)
    shift = k*(-opts.get("baseline", 0) + clip.font_size*{"sup": -.35, "sub": .24}.get(opts.get("script"), 0))
    if opts.get("vertical") and clip.paragraph_width:
        shift += {"top": -1, "middle": 0, "bottom": 1}[opts["vertical"]] * max(0., H-bh)*.5
    pad_bg_x, pad_bg_y = 26 * k, 10 * k
    strokes = opts.get("strokes", [])
    extra = max([clip.outline_width, *(s["width"] for s in strokes)]) * k + 2
    for s in clip.shadows or []:
        extra = max(extra, (abs(s.get("dx", 0)) + abs(s.get("dy", 0)) + s.get("blur", 0) * 3) * k + 4)
    pad = int(extra + (pad_bg_x if clip.bg_enabled else 0)) + 4
    iw, ih = int(bw + 2 * pad), int(bh + 2 * pad + (2 * pad_bg_y if clip.bg_enabled else 0))
    ih += 2*int(abs(shift)+.5)
    if iw <= 0 or ih <= 0 or iw*ih > 32000000:
        return None
    cx, cy = iw / 2, ih / 2
    top = cy - bh / 2 + shift

    path = QPainterPath()
    for i, line in enumerate(lines):
        line_font = QFont(font)
        width = widths[i]
        if align.startswith("justify") and (i < len(lines)-1 or align == "justify_all"):
            spaces = line.count(" ")
            if spaces and width < bw:
                line_font.setWordSpacing((bw-width)/spaces)
                width = bw
        offset = {"left": 0., "right": 1.}.get(align.removeprefix("justify_"), .5)
        x, y = cx - bw/2 + offset*(bw-width), top + i*lh + fm.ascent()
        path.addText(QPointF(x, y), line_font, line)
        if opts.get("underline"):
            path.addRect(QRectF(x, y+fm.underlinePos(), width, max(1., fm.lineWidth())))

    if outline:
        return path, iw, ih

    def new_img():
        im = QImage(iw, ih, QImage.Format.Format_ARGB32_Premultiplied)
        im.fill(Qt.GlobalColor.transparent)
        return im

    out = new_img()
    p = QPainter(out)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    if clip.bg_enabled:
        bg = QColor(clip.bg_color)
        bg.setAlphaF(max(0.0, min(1.0, clip.bg_opacity)))
        p.setPen(Qt.PenStyle.NoPen)
        p.setBrush(bg)
        p.drawRoundedRect(QRectF(cx - bw / 2 - pad_bg_x, top - pad_bg_y, bw + 2 * pad_bg_x, bh + 2 * pad_bg_y),
                          10 * k, 10 * k)
    # bóng đổ (nhiều lớp)
    for s in clip.shadows or []:
        sh = new_img()
        sp = QPainter(sh)
        sp.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        col = QColor(s.get("color", "#000000"))
        sp.translate(s.get("dx", 0) * k, s.get("dy", 0) * k)
        if clip.outline_width > 0:
            sp.strokePath(path, QPen(col, clip.outline_width * 2 * k))
        sp.fillPath(path, col)
        sp.end()
        blur = s.get("blur", 0) * k
        if blur > 0.5:
            a = qimage_to_np(sh)
            ksz = int(blur * 3) | 1
            a = cv2.GaussianBlur(a, (ksz, ksz), blur)
            sh = np_to_qimage_premul(a)
        p.setOpacity(max(0.0, min(1.0, s.get("opacity", 0.75))))
        p.drawImage(0, 0, sh)
        p.setOpacity(1.0)
    def stroke(color, width, position):
        if width <= 0:
            return
        pen = QPen(QColor(color), width*k*(1 if position == "Center" else 2))
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        p.save()
        if position == "Inner":
            p.setClipPath(path)
        elif position == "Outer" and not opts.get("fill", True):
            out_path = QPainterPath()
            out_path.addRect(QRectF(out.rect()))
            p.setClipPath(out_path.subtracted(path))
        p.strokePath(path, pen)
        p.restore()

    outlines = [*strokes, dict(color=clip.outline_color, width=clip.outline_width,
                               position=opts.get("stroke_position", "Outer"))]
    for s in outlines:
        if s["position"] == "Outer":
            stroke(**s)
    if not opts.get("fill", True):
        pass
    elif clip.gradient:
        g = QLinearGradient(0, top, 0, top + bh)
        g.setColorAt(0, QColor(clip.color))
        g.setColorAt(1, QColor(clip.color2))
        p.fillPath(path, QBrush(g))
    else:
        p.fillPath(path, QColor(clip.color))
    for s in outlines:
        if s["position"] != "Outer":
            stroke(**s)
    p.end()
    if not opts.get("uniform", True):
        width = max(1, round(iw * clip.text_horizontal))
        if width*ih > 32000000:
            return None
        out = out.scaled(width, ih, Qt.AspectRatioMode.IgnoreAspectRatio,
                         Qt.TransformationMode.SmoothTransformation)
    return out


def _render_shape(clip: Clip, W: int, H: int) -> QImage | None:
    k = H / 1080
    sw, sh = clip.shape_w * W, clip.shape_h * H
    pad = int(clip.stroke_width * k) + 3
    iw, ih = int(sw + 2 * pad), int(sh + 2 * pad)
    if iw <= 2 or ih <= 2:
        return None
    img = QImage(iw, ih, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(Qt.GlobalColor.transparent)
    p = QPainter(img)
    p.setRenderHint(QPainter.RenderHint.Antialiasing, True)
    p.setBrush(QColor(clip.fill))
    p.setPen(QPen(QColor(clip.stroke_color), clip.stroke_width * k) if clip.stroke_width > 0 else Qt.PenStyle.NoPen)
    r = QRectF(pad, pad, sw, sh)
    if clip.shape == "path" and clip.shape_points:
        from .model import path_outline
        from PyQt6.QtGui import QPolygonF
        p.drawPolygon(QPolygonF([QPointF(pad+x*sw,pad+y*sh) for x,y in path_outline(clip.shape_points)]))
    elif clip.shape == "ellipse":
        p.drawEllipse(r)
    else:
        rad = clip.radius * k
        p.drawRoundedRect(r, rad, rad)
    p.end()
    return img
