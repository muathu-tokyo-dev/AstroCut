"""Exercise the real EGL shader on Mesa, including worker loss and export."""
import os
import sys
import time
from pathlib import Path

bundle, scratch = map(Path, sys.argv[1:])
sys.path.insert(0, str(bundle))
import cv2
import numpy as np
from PyQt6.QtWidgets import QApplication
from editor import effects, ffmpeg_utils as fu, linux_composite as gl
from editor.model import Clip, Track
from editor.panels.export import ExportJob
from editor.render import Renderer
from editor.session import Session

app = QApplication([])
src = str(scratch / "Thư mục thử tiếng Việt" / "clip gốc.mp4")
s = Session()
s.import_files([src])
s.place_media(src, 0.)
pr = s.project
base = next(c for c in pr.clips if c.kind == "video")
pr.tracks[:0] = [Track("video", "Adjust"), Track("video", "Overlay")]
top = Clip("video", pr.tracks[1].id, 0., 1., path=src, opacity=.5)
adjust = Clip("adjust", pr.tracks[0].id, 0., 1., opacity=.75)
pr.clips.extend([top, adjust])
base.lumetri = {"temperature": 12., "exposure": .2}
base.effects = [effects.new_effect("gamma", "g")]
base.effects[0]["params"]["gamma"] = 1.3
top.effects = [effects.new_effect("horizontal_flip", "f"), effects.new_effect("invert", "i")]
adjust.effects = [effects.new_effect("brightness_contrast", "b")]
adjust.effects[0]["params"]["brightness"] = -8.
rend = Renderer()
rng = np.random.default_rng(71)
rend.seek_frames = {c.id: rng.integers(0, 256, (360, 640, 3), dtype=np.uint8) for c in (base, top)}


def picture(mode, expected):
    os.environ["ASTROCUT_GPU_PREVIEW"] = mode
    for _ in range(200):
        image, arr = rend.render(pr, .1, 640, 360)
        if expected and not rend.stats.get("egl") and not rend.egl_failed:
            time.sleep(.02)
            continue
        break
    assert bool(rend.stats.get("egl")) == expected, (rend.stats, rend.egl_failed)
    return arr.copy()


for blend in gl.BLENDS:
    top.blend = blend
    ref = picture("0", False)
    result = picture("1", True)
    delta = cv2.absdiff(result, ref)
    print(rend.stats["egl"], blend, delta.max(), delta.mean(), flush=True)
    assert delta.max() <= 5 and delta.mean() < 1.5
    assert np.all(result[:, :, 3] == 255)
top.blend = "normal"
top.effects.append(effects.new_effect("gaussian_blur", "blur"))
for axis in ("both", "h", "v"):
    top.effects[-1]["params"].update(blurriness=6., dimensions=axis, repeat_edges=axis == "h")
    delta = cv2.absdiff(picture("0", False), picture("1", True))
    print("Blur", axis, delta.max(), delta.mean(), flush=True)
    assert delta.max() <= 5 and delta.mean() < 1.5
top.effects[-1]["params"]["blurriness"] = 500.
assert np.array_equal(picture("0", False), picture("1", False))
top.effects.pop()
for effect in ("levels", "posterize", "solarize", "exposure", "vertical_flip", "black_white"):
    top.effects.append(effects.new_effect(effect, "more"))
    delta = cv2.absdiff(picture("0", False), picture("1", True))
    print("Effect", effect, delta.max(), delta.mean(), flush=True)
    assert delta.max() <= 5 and delta.mean() < 1.5
    top.effects.pop()
original = rend.seek_frames[base.id]
rend.seek_frames[base.id] = cv2.resize(original, (1280, 720))
saved = base.effects, base.lumetri
base.effects, base.lumetri = [], {}
top.scale = .5
top.pos_x = .25
delta = cv2.absdiff(picture("0", False), picture("1", True))
print("Scaled overlay", delta.max(), delta.mean(), flush=True)
assert delta.max() <= 5 and delta.mean() < 1.5
base.effects, base.lumetri = saved
rend.seek_frames[base.id] = original
top.scale, top.pos_x = 1., .5
picture("auto", False)
picture("auto", False)
print("Auto comparison", rend.stats)
assert "egl_trial" in rend.stats
rend.egl.proc.kill()
rend.egl.proc.wait()
assert np.array_equal(picture("0", False), picture("1", False))
assert rend.egl_failed and rend.egl is None
rend.clear()

path = scratch / "egl.mp4"
job = ExportJob(pr.to_dict(), dict(format="mp4_h264", hw="", gpu_mode="on", size=(640, 360),
                                   out=str(path), preset="veryfast", range=(0., .5)))
done = []
job.done.connect(lambda ok, msg: done.append((ok, msg)))
job.run()
print("EGL export", done, job.attempts, flush=True)
assert done[0][0] and job.attempts[0].get("pipeline") == "OpenGL"
fu.run([fu.FFMPEG, "-v", "error", "-xerror", "-i", str(path), "-f", "null", "-"], check=True)
print("OK")
