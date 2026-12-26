"""Program warm seeks. Distinguish reusing the current frame from revisiting another cached frame."""
import ctypes
import hashlib
import json
import os
import sys
from pathlib import Path
from time import perf_counter_ns as now
from unittest.mock import patch

import numpy as np
from PyQt6.QtTest import QTest
from PyQt6.QtWidgets import QApplication

assert os.environ["ASTROCUT_CPU_RUNNER"] == "1"
out = Path(sys.argv[2])/"out/p151"
out.mkdir()
os.environ["ASTROCUT_SETTINGS"] = str(out/"guard.ini")
from editor import ffmpeg_utils as fu
from editor.mainwindow import MainWindow
from editor.model import Clip
from editor.panels.monitors import ProgramView
from editor.theme import apply_theme


class Window(MainWindow):
    row = None

    def _render_program(self, prepared=None, *, sample_time=None):
        row = self.row
        if row is None or "begin" in row or (release and prepared is None):
            return super()._render_program(prepared, sample_time=sample_time)
        row["begin"] = now()
        super()._render_program(prepared, sample_time=sample_time)
        if self._seeks.active:
            row.pop("begin")
        else:
            row["rendered"] = now()

    def at(self, frame, phase):
        row = self.row = dict(target=frame, phase=phase, requested=now())
        self.s.set_playhead(frame/30)
        if release:
            self._finish_seek()
        else:
            self.request_render()
        while "end" not in row:
            app.processEvents()
            assert now()-row["requested"] < 4_000_000_000
        self.row = None
        pixels = self.last_frame
        row["sha"] = hashlib.sha256(pixels).hexdigest()
        row["shape"] = list(pixels.shape)
        row["stats"] = self.renderer.stats.copy()
        row["budget"] = self.renderer.budget.total
        if phase != "prime":
            assert row["sha"] == expected[frame]
            assert warm[frame] is reader().last
        return row


def paint(view, event):
    t = now()
    original(view, event)
    row = w.row
    if view is w.program.view and row and "rendered" in row and "end" not in row:
        row.update(paint=t, end=now())
        if data:
            im = view.image
            def bit(i):
                return im.pixelColor(int(im.width()*(i+.5)/16), im.height()//12).green() > 127

            row.update(code=sum(int(bit(i)) << i for i in range(12)), proxy=bit(14))
            assert row["code"] == row["target"] and row["proxy"] == use


def reader():
    return w._seeks.slot.reader if release else w.renderer.readers[path]


app = QApplication(sys.argv)
apply_theme(app)
data = os.getenv("ASTROCUT_P151_DATA")
src = str(Path(data)/"a.mp4" if data else out.parent.parent/"sample.mp4")
proxy = str(Path(data)/"proxy.mp4") if data else ""
w = Window()
w.resize(1600, 940)
w.show()
p = w.s.project
p.width, p.height = (1920, 1080) if data else (1280, 720)
p.media[src] = fu.probe(src)
p.media[src].proxy = proxy
p.clips.append(Clip("video", p.tracks_of("video")[0].id, 0., 60. if data else 8., path=src))
w.s.structure()
QTest.qWait(300)
original = ProgramView.paintEvent
groups = []
with patch.object(ProgramView, "paintEvent", paint):
    for release in (False, True):
        for use in ((False, True) if data else (False,)):
            path = proxy if use else src
            w._toggle_proxy(use)
            for level in (0, 1):
                w.program.paused_quality.setCurrentIndex(level)
                QTest.qWait(100)
                w.renderer.clear()
                w._seeks.cancel()
                warm, expected, rows = {}, {}, []
                for i in range(8):
                    row = w.at(i, "prime")
                    warm[i] = reader().last
                    expected[i] = row["sha"]
                    rows.append(row)
                for _ in range(12 if data else 2):
                    for i in (0, 5, 3, 7, 2, 6, 1, 4):
                        rows.append(w.at(i, "return"))
                        rows.append(w.at(i, "repeat"))
                summary = {}
                for phase in ("return", "repeat"):
                    for name, a, b in (("total","requested","end"), ("queue","requested","begin"),
                                       ("render","begin","rendered"), ("paint","paint","end")):
                        samples = [(r[b]-r[a])/1e6 for r in rows if r["phase"] == phase]
                        summary[phase+"_"+name] = float(np.percentile(samples, 95))
                print(release, use, level, summary, flush=True)
                peak = None
                if os.name == "nt":
                    values = (ctypes.c_size_t*10)()
                    if ctypes.windll.psapi.GetProcessMemoryInfo(ctypes.c_void_p(-1), ctypes.byref(values),
                                                              ctypes.sizeof(values)):
                        peak = values[1]/(1 << 20)
                groups.append(dict(release=release, proxy=use, quality=level, summary=summary,
                                   peak_mib=peak, rows=rows))
                (out/"trace.json").write_text(json.dumps(groups, indent=2))
w.s.dirty = False
w.close()
QTest.qWait(60)
print("FAILS: 0")
