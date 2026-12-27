"""Rasterize simple fills from the same shaped outlines as the Qt editor."""
import ctypes as c
from functools import lru_cache

from .gpu_d3d11 import HR, P, U, compile_cs, method, ref


@lru_cache(maxsize=1)
def vector_code():
    return compile_cs(b"""
    StructuredBuffer<float4> data : register(t0);
    RWTexture2D<float4> outputImage : register(u0);
    [numthreads(8,8,1)]
    void main(uint3 id : SV_DispatchThreadID) {
        uint w,h; outputImage.GetDimensions(w,h);
        if(id.x>=w || id.y>=h) return;
        uint tile=(id.y/16)*((w+31)/32)+id.x/32;
        uint2 span=(uint2)data[tile+1].xy;
        uint4 mask=0;
        float4 y=id.y+float4(.125,.375,.625,.875);
        [loop] for(uint i=span.x;i<span.y;i++) {
            float4 e=data[i];
            float4 x=e.x+(y-e.y)*e.w-id.x;
            uint4 n=(uint4)clamp(ceil(x*4-.5),0,4);
            mask^=(y>=e.y && y<e.z) ? (1u<<n)-1u : 0;
        }
        uint4 bits=countbits(mask);
        float alpha=(bits.x+bits.y+bits.z+bits.w)/16.;
        outputImage[id.xy]=data[0]*alpha;
    }
    """, "vector")


def bins(path, w, h, color):
    """Bin whole closed contours in X, individual edges in Y for odd-even fill."""
    from PyQt6.QtGui import QTransform
    import numpy as np
    cols, rows = (w+31)//32, (h+15)//16
    tiles = [[] for _ in range(cols*rows)]
    count = 0
    for polygon in path.toSubpathPolygons(QTransform.fromScale(4, 4)):
        bounds = polygon.boundingRect()
        start, end = max(0, int(bounds.left()/128)), min(cols, int(bounds.right()/128)+1)
        pts = [(p.x()/4, p.y()/4) for p in polygon]
        for (x, y), (u, v) in zip(pts, pts[1:]+pts[:1]):
            if y == v:
                continue
            if y > v:
                x, y, u, v = u, v, x, y
            edge = x, y, v, (u-x)/(v-y)
            for row in range(max(0, int(y/16)), min(rows, int(v/16)+1)):
                for col in range(start, end):
                    tile = tiles[row*cols+col]
                    if len(tile) >= 512 or count >= 250000:
                        return None
                    tile.append(edge)
                    count += 1
    if not count:
        return None
    r, g, b, a = color.getRgbF()
    data = np.empty((1+len(tiles)+count, 4), dtype="<f4")
    data[0] = r*a, g*a, b*a, a
    index = len(tiles)+1
    for i, edges in enumerate(tiles, 1):
        data[i] = index, index+len(edges), 0, 0
        if edges:
            data[index:index+len(edges)] = edges
            index += len(edges)
    return data


def vector_view(p, item, renderer):
    from PyQt6.QtGui import QColor, QPainterPath
    from PyQt6.QtCore import QRectF
    from . import graphics
    clip = item.clip
    if clip.graphic_layers or clip.graphic_groups:
        return
    if clip.kind == "text":
        opts = clip.text_options
        if (clip.gradient or clip.outline_width or clip.bg_enabled or clip.shadows or opts.get("strokes")
                or opts.get("mask_text") or not opts.get("fill", True) or not opts.get("uniform", True)):
            return
        if opts.get("source_keys"):
            from dataclasses import replace
            clip = replace(clip, text=graphics.source_text(clip, item.time))
    elif clip.kind != "shape" or clip.stroke_width or clip.shape not in ("rect", "ellipse"):
        return
    key = ("vector", graphics._key(clip, p.height))
    if key in p.pool.inputs:
        return p.pool.get(p, key, None, 1)
    if clip.kind == "text":
        shape = graphics._render_text(clip, p.width, p.height, outline=True)
        if not shape:
            return
        path, w, h = shape
        color = QColor(clip.color)
    else:
        path = QPainterPath()
        area = QRectF(3, 3, clip.shape_w*p.width, clip.shape_h*p.height)
        w, h = int(area.width()+6), int(area.height()+6)
        if clip.shape == "ellipse":
            path.addEllipse(area)
        else:
            radius = clip.radius*p.height/1080
            path.addRoundedRect(area, radius, radius)
        color = QColor(clip.fill)
    if not color.isValid() or not (0 < w <= 8192 and 0 < h <= 8192 and w*h*4 <= p.pool.limit):
        return
    data = bins(path, w, h, color)
    if data is None:
        return
    code = vector_code()
    shader = p.pool.get(p, "vector_cs", lambda: p._make(
        method(p.dev, 18, HR, P, c.c_size_t, P, P), code, len(code), None))

    def raster():
        tex = p._make(method(p.dev, 5, HR, P, P, P), (U*11)(w, h, 1, 1, 28, 1, 0, 0, 136), None)
        view = p._make(method(p.dev, 7, HR, P, P, P), tex, None)
        mark = len(p.refs)
        try:
            init = (c.c_uint64*2)(data.ctypes.data, 0)
            buf = p._make(method(p.dev, 3, HR, P, P, P), (U*6)(data.nbytes, 1, 8, 0, 64, 16), init)
            src = p._make(method(p.dev, 7, HR, P, P, P), buf, None)
            target = p._make(method(p.dev, 8, HR, P, P, P), tex, None)
            p.set_shader(shader, None, 0)
            p.bind(0, 1, ref(src))
            p.bind_out(0, 1, ref(target), None)
            p.dispatch((w+7)//8, (h+7)//8, 1)
            p.bind_out(0, 1, (P*1)(), None)
            p.bind(0, 1, (P*1)())
            renderer.vector_rasters = getattr(renderer, "vector_rasters", 0)+1
        finally:
            p.release_since(mark)
        return view, (w, h, 1.)

    return p.pool.get(p, key, raster, w*h*4)
