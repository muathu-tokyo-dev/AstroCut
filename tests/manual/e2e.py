import os, sys, json, subprocess
os.environ["QT_QPA_PLATFORM"] = "offscreen"
sys.path.insert(0, sys.argv[1])
from PyQt6.QtWidgets import QApplication
app = QApplication(sys.argv)
from editor import ffmpeg_utils as fu
from editor.session import Session
from editor.panels.export import ExportJob
from editor.render import Renderer

print("FFMPEG:", fu.FFMPEG)
work = os.path.join(sys.argv[2], "Thư mục thử tiếng Việt")
os.makedirs(work, exist_ok=True)
src = os.path.join(work, "clip gốc.mp4")
fu.run([fu.FFMPEG, "-y", "-v", "error", "-f", "lavfi", "-i", "testsrc2=size=1280x720:rate=30:duration=3",
        "-f", "lavfi", "-i", "sine=frequency=440:duration=3", "-c:v", "libx264", "-pix_fmt", "yuv420p",
        "-c:a", "aac", "-shortest", src], check=True)

s = Session()
print("import:", s.import_files([src]))
clips = s.place_media(src, 0.0)
print("clips:", [(c.kind if hasattr(c, "kind") else "?", round(c.start, 2), round(c.end, 2)) for c in clips])

# preview frame via OpenCV reader on a Vietnamese path
r = Renderer()
_, arr = r.render(s.project, 1.0, 640, 360)
print("preview frame mean:", float(arr.mean()))
r.clear()

out = os.path.join(work, "xuất thử.mp4")
end = max(c.end for c in clips)
job = ExportJob(s.project.to_dict(), {"out": out, "format": "mp4_h264", "range": (0.0, end),
                                       "size": (1280, 720), "crf": 20, "preset": "veryfast", "hw": "",
                                       "loudnorm": True})
res = {}
job.done.connect(lambda ok, msg: res.update(ok=ok, msg=msg))
job.run()
print("export:", res)
p = subprocess.run([fu.FFPROBE, "-v", "error", "-show_entries", "format=duration:stream=codec_name,width,height",
                    "-of", "json", out], capture_output=True)
print(json.loads(p.stdout))
