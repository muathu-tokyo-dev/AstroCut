"""Program preview and export must show each registered video transition on decoded clips."""
import json
import os
from pathlib import Path
import sys
import time
from unittest.mock import patch

import numpy as np
from PyQt6.QtCore import QMimeData, QPointF, Qt
from PyQt6.QtGui import QDropEvent
from PyQt6.QtWidgets import QApplication

assert os.environ["ASTROCUT_CPU_RUNNER"] == "1"
out = Path(sys.argv[2])/"out/p161"
out.mkdir()
os.environ["ASTROCUT_SETTINGS"] = str(out/"guard.ini")
from editor import effects, fx_registry, ffmpeg_utils as fu
from editor.mainwindow import MainWindow
from editor.model import Clip, Project, TRANSITIONS
from editor.render import Renderer, image_view
from editor.timeline import EFFECT_MIME

app = QApplication(sys.argv)
w = MainWindow()
w.resize(1450, 890)
w.show()
p = w.s.project
p.width, p.height, p.fps = 320, 180, 30.
track = p.tracks_of("video")[0]
a, b = [str(out/(n+".mp4")) for n in ("red", "blue")]
for path, color in zip((a, b), ("red", "blue")):
    fu.run([fu.FFMPEG, "-v", "error", "-f", "lavfi", "-i", f"color={color}:size=320x180:rate=30:d=4",
            "-c:v", "libx264", "-pix_fmt", "yuv420p", path], check=True)
    p.media[path] = fu.probe(path)
x = Clip("video", track.id, 0., 1., path=a, in_point=1.)
y = Clip("video", track.id, 1., 1., path=b, in_point=1., link_id="pair")
audio = Clip("audio", p.tracks_of("audio")[0].id, 1., 1., path=b, link_id="pair")
p.clips = [x, y, audio]
w.s.structure()
app.processEvents()
w.program.quality.setCurrentIndex(0)
w.program.paused_quality.setCurrentIndex(0)
canvas = w.timeline
canvas.pps = 120
canvas.offset = 0
md = QMimeData()
md.setData(EFFECT_MIME, b"trans:wipe")
tr, top, h = next(row for row in canvas.rows() if row[0].id == audio.track_id)
rect = canvas.clip_rect(audio, top, h)
point = QPointF(rect.left()+5, rect.center().y())
canvas.dropEvent(QDropEvent(point, Qt.DropAction.CopyAction, md, Qt.MouseButton.LeftButton,
                            Qt.KeyboardModifier.NoModifier))
assert y.trans_in and y.trans_in["type"] == "wipe" and not audio.audio_fade_in, "video drop became audio fade"
track.locked = True
assert not w.apply_effect_to(y, "trans:push") and y.trans_in["type"] == "wipe"
assert not w.apply_effect_to(audio, "vfx:channel_blur") and not y.effects
track.locked = False
assert not w.apply_effect_to(y, "trans:unknown")
audio.link_id = ""
assert not w.apply_effect_to(audio, "trans:cross") and not audio.audio_fade_in
audio.link_id = "pair"
y.path, y.in_point = a, 2.
w.s.select([y.id, audio.id])
w.s.set_playhead(1.)
w.apply_effect("trans:cross")
assert "same source" in w.statusBar().currentMessage() and not audio.audio_fade_in
y.path, y.in_point = b, 1.
assert w.apply_effect_to(x, "trans:push", False) and y.trans_in["type"] == "push" and not x.trans_out
y.duration = .1
assert w.apply_effect_to(y, "trans:wipe") and y.trans_in["dur"] <= .200001
y.duration = 1.
print("PASS linked audio drop, no stray fade, lock, invalid item, cut ownership, short clip")

# One-frame edits must display an intermediate picture, even at End
# at Cut. Late playback within that same frame must agree with export.
from editor.render import transition_mods, visible_span
for ratio in (0., .5, 1.):
    y.trans_in = dict(type="cross", dur=1/30, before=ratio)
    start = (29 if ratio == 1 else 30) / 30
    assert abs(visible_span(p, y)[0] - start) < 1e-7
    for delay in (0., .008, .032):
        active, mod = transition_mods(p, y, start + delay)
        assert active and mod.opacity == .5
    assert not transition_mods(p, y, start - .001)[0]
    assert not transition_mods(p, x, start + 1/30 + .001)[0]
    check = Renderer(export=True)
    try:
        img, arr = check.render(p, start, 320, 180)
        assert 110 < arr[..., 0].mean() < 145 and 110 < arr[..., 2].mean() < 145
    finally:
        check.clear()
y.trans_in = {}
for cut in (3, 6, 12, 23, 61):
    check_project = Project()
    check_project.fps = 30
    lane = check_project.tracks_of("video")[0]
    left = Clip("color", lane.id, 0., cut/30, fill="#ff0000")
    right = Clip("color", lane.id, cut/30, 1., fill="#0000ff")
    right.trans_in = dict(type="cross", dur=1/30, before=1.)
    check_project.clips = [left, right]
    im, pixels = w.renderer.render(check_project, (cut-1)/30, 32, 18)
    assert 110 < pixels[..., 0].mean() < 145 and 110 < pixels[..., 2].mean() < 145, cut
print("PASS one-frame alignment, late timer and exported midpoint")

report = {}
export = Renderer(export=True)
r = w.renderer
def program(t, playing):
    w.s.set_playhead(t)
    w.playing = playing
    w.shuttle = 1.
    w._paused_t = t
    w._paused_at = 0.
    w.render_program()
    w.program.view.repaint()
    return image_view(w.program.view.image).copy()

try:
    for k in TRANSITIONS:
        assert fx_registry.get("trans:"+k).desc, k
        w.playing = False
        assert w.apply_effect_to(y, "trans:"+k)
        state = Project.from_dict(p.to_dict())
        paused = program(1., False)
        im, data = export.render(state, 1., 320, 180)
        assert np.array_equal(paused, data), (k, "paused/export")
        r.streaming = True
        r.stream_w = 320
        if not report:
            r.warm(p, 1., timeout=3.)
        start = time.perf_counter()
        playing = program(1., True)
        assert not any(e["missing"] for e in r.stream_events), (k, r.stream_events)
        assert np.array_equal(playing, paused), (k, "playback/paused", np.max(abs(playing.astype(int)-paused)))
        assert not (playing[..., 2].mean() > 248 and playing[..., 0].mean() < 5), (k, "only source A")
        assert not (playing[..., 0].mean() > 248 and playing[..., 2].mean() < 5), (k, "only source B")
        report[k] = dict(ms=(time.perf_counter()-start)*1000, mean=playing.mean(axis=(0,1)).tolist())
        w.program.view.image.save(str(out/(k+".png")))
        w.playing = False
    print("PASS decoded clips, Program paused/playback and export", len(report))
    # Use the actual Qt timer and software StreamReader across a real edit.
    from PyQt6.QtTest import QTest
    from editor.panels.monitors import ProgramView
    p.clips.remove(audio)
    w.s.structure()
    old_paint = ProgramView.paintEvent
    for k in TRANSITIONS:
        assert w.apply_effect_to(y, "trans:"+k)
        seen, paints = [], []
        def capture(view, event):
            old_paint(view, event)
            if w.playing and view is w.program.view:
                paints.append((time.perf_counter()-began, w.s.playhead))
            if w.playing and view is w.program.view and .77 < w.s.playhead < 1.23:
                frame = image_view(view.image).copy()
                seen.append((w.s.playhead, frame[..., 0].mean(), frame[..., 2].mean()))
        w.s.set_playhead(.4)
        w.render_program()
        app.processEvents()
        began = time.perf_counter()
        with patch.object(ProgramView, "paintEvent", capture):
            w.play()
            assert w.playing, (k, w.statusBar().currentMessage())
            deadline = time.monotonic()+5
            while w.playing and w.s.playhead < 1.35:
                QTest.qWait(10)
                assert time.monotonic() < deadline
            report[k]["playback"] = dict(paints=paints, end=w.s.playhead,
                                          visible=w.program.view.isVisible(), dropped=w.program.dropped.count,
                                          message=w.statusBar().currentMessage(), elapsed=time.perf_counter()-began)
            w.stop()
        assert len(seen) >= 3, (k, seen)
        assert max(b for _,b,_ in seen) - min(b for _,b,_ in seen) > 5, (k, seen)
        assert max(red for _,_,red in seen) - min(red for _,_,red in seen) > 5, (k, seen)
        if k == "additive":
            assert any(blue > 200 and red > 200 for _,blue,red in seen), (k, seen)
        elif not k.startswith("dip_"):
            assert any(5 < blue < 249 and 5 < red < 249 for _,blue,red in seen), (k, seen)
        report[k]["during_play"] = seen
    print("PASS real timer, decoded video and Program paint", len(report))
finally:
    w.playing = False
    r.clear()
    export.clear()
    (out/"report.json").write_text(json.dumps(report, indent=2))
    w.s.dirty = False
    w.close()
print("FAILS: 0")
