"""Lossless export raster cache. Never read the monitor's lower-resolution table."""
from collections import Counter
from contextlib import closing
import hashlib
from pathlib import Path
import sqlite3

import cv2
import numpy as np

from . import preview
from .packaging import sources
from .lut_refs import references, fingerprint

VERSION = "export-bgra-opaque-v2"


def signature(pr):
    data = pr.to_dict()
    tables = {ref.path for seq in data["sequences"] for clip in seq["clips"]
              for ref in references(clip) if ref.active}
    files = {p:preview.stamp(p) for p in set(sources(data))}
    return preview.digest((VERSION, pr.width, pr.height, pr.clock.fps, data, files,
                           {p:fingerprint(p, files[p]) for p in tables})), files


def reason(pr, st, size):
    if st.get("use_proxies"):
        return "Proxy review requires fresh frames"
    if tuple(size) != (pr.width, pr.height):
        return "Output size differs"
    if abs((st.get("fps") or pr.clock.fps)-pr.clock.fps)>1e-6:
        return "Frame rate differs"
    if st.get("interp","sampling")!="sampling" or pr.settings.get("sdr709"):
        return "Interpolation or managed fields"
    if st.get("alpha_only") or st.get("prores")==4 and st.get("format")=="mov_prores":
        return "Alpha output"
    if any(st.get("crop") or ()) or any(isinstance(v,dict) and v.get("on") for v in (st.get("effects") or {}).values()):
        return "Crop or output effects"
    if st.get("caption_track"):
        return "Selected caption track requires fresh frames"
    if st.get("captions")!="burn" and pr.tracks_of("caption"):
        return "Caption visibility differs"
    if abs(st.get("range",(0,))[0]*pr.clock.fps-preview.bounds(pr)[0])>1e-7:
        return "Start differs from rendered In"
    return ""


class Reader:
    def __init__(self, pr, st, size):
        self.path = Path(st["preview_file"])
        self.fps = pr.clock.fps
        self.size = size
        self.used = 0
        self.misses = Counter()
        self.reason = reason(pr, st, size)
        self.key, self.files = signature(pr)

    def skip(self, why):
        self.misses[why] += 1
        return None

    def read(self, t):
        if self.reason:
            return self.skip(self.reason)
        n = round(t*self.fps)
        if abs(n-t*self.fps)>1e-7:
            return self.skip("Subframe")
        if not self.path.is_file():
            return self.skip("Missing cache")
        if any(preview.stamp(p)!=stamp for p,stamp in self.files.items()):
            return self.skip("Source changed")
        try:
            with closing(sqlite3.connect(self.path.resolve().as_uri()+"?mode=ro",uri=True,timeout=.05)) as db:
                row = db.execute("SELECT image,checksum FROM export_frames WHERE n=? AND signature=?",
                                 (n,self.key)).fetchone()
            if not row:
                return self.skip("Missing or stale frame")
            if hashlib.sha256(row[0]).hexdigest()!=row[1]:
                return self.skip("Damaged frame")
            frame=cv2.imdecode(np.frombuffer(row[0],np.uint8),cv2.IMREAD_UNCHANGED)
            if frame is None or frame.shape!=(self.size[1],self.size[0],4) or frame.dtype!=np.uint8:
                return self.skip("Invalid raster")
            self.used += 1
            return frame
        except (sqlite3.Error, OSError, TypeError, ValueError, cv2.error):
            return self.skip("Unreadable cache")

    def summary(self):
        return f"Reused {self.used} preview frames" + "".join(f" · {k}: {v}" for k,v in self.misses.items())
