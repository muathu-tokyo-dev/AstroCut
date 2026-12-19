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
        attrs = ("text", "font_family", "font_size", "bold", "italic", "color", "gradient", "color2",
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


def layer(clip: Clip, W: int, H: int, t=None) -> QImage | None:
    """Ảnh lớp đồ họa (đã nhân alpha), đặt tâm tại vị trí của clip."""
    t = clip.start if t is None else t
    animated = [a for a in clip.keyframes if a.startswith("layer:")]
    key = _key(clip, H) + f"|{W}" + repr([(a, clip.value(a, t)) for a in animated])
    img = _cache.get(key)
    if img is not None:
        _cache.move_to_end(key)
        return img
    render = lambda c: _render_text(c,W,H) if c.kind=="text" else _render_shape(c,W,H)
    if not clip.graphic_layers:
        img = render(clip)
    else:
        img = QImage(W,H,QImage.Format.Format_ARGB32_Premultiplied)
        img.fill(Qt.GlobalColor.transparent)
        painter = QPainter(img)
        try:
            for item, part, transform, alpha in parts(clip, W, H, t):
                painter.setTransform(transform)
                painter.setOpacity(alpha)
                painter.drawImage(QPointF(), part)
        finally:
            painter.end()
    if animated:  # avoid retaining hundreds of full-size frames during animated titles
        return img
    _cache[key] = img
    while len(_cache) > _CACHE_MAX:
        _cache.popitem(last=False)
    return img


def make_font(clip: Clip, H: int) -> QFont:
    f = QFont(clip.font_family)
    f.setPixelSize(max(1, int(round(clip.font_size * H / 1080))))
    f.setBold(clip.bold)
    f.setItalic(clip.italic)
    return f


def _render_text(clip: Clip, W: int, H: int) -> QImage | None:
    text = clip.text or ""
    if not text.strip():
        return None
    k = H / 1080
    font = make_font(clip, H)
    fm = QFontMetricsF(font)
    lines = text.split("\n")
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
    lh = fm.height()
    widths = [fm.horizontalAdvance(l) for l in lines]
    bw, bh = max(widths), lh * len(lines)
    pad_bg_x, pad_bg_y = 26 * k, 10 * k
    extra = clip.outline_width * k + 2
    for s in clip.shadows or []:
        extra = max(extra, (abs(s.get("dx", 0)) + abs(s.get("dy", 0)) + s.get("blur", 0) * 3) * k + 4)
    pad = int(extra + (pad_bg_x if clip.bg_enabled else 0)) + 4
    iw, ih = int(bw + 2 * pad), int(bh + 2 * pad + (2 * pad_bg_y if clip.bg_enabled else 0))
    if iw <= 0 or ih <= 0:
        return None
    cx, cy = iw / 2, ih / 2
    top = cy - bh / 2

    path = QPainterPath()
    for i, line in enumerate(lines):
        path.addText(QPointF(cx - widths[i] / 2, top + i * lh + fm.ascent()), font, line)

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
    if clip.outline_width > 0:
        pen = QPen(QColor(clip.outline_color), clip.outline_width * 2 * k)
        pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        p.strokePath(path, pen)
    if clip.gradient:
        g = QLinearGradient(0, top, 0, top + bh)
        g.setColorAt(0, QColor(clip.color))
        g.setColorAt(1, QColor(clip.color2))
        p.fillPath(path, QBrush(g))
    else:
        p.fillPath(path, QColor(clip.color))
    p.end()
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
