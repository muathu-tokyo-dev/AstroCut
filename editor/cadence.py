"""Read presentation timestamps without reinterpreting project frame rates."""
from fractions import Fraction
import json
import os
from . import ffmpeg_utils as fu
from .export_qc import QualityCheck

_cache = {}


def classify(packets, timebase):
    unit = float(Fraction(timebase))
    if not unit > 0 or len(packets)<3 or any("pts" not in p for p in packets):
        return "Unknown · incomplete timestamps"
    rows = sorted(packets,key=lambda p:p["pts"])
    start = rows[0]["pts"]
    end = rows[-1]["pts"]
    steps = [b["pts"]-a["pts"] for a,b in zip(rows,rows[1:])]
    if min(steps)<=0:
        return "Unknown · repeated timestamps"
    # CFR rounded to container ticks can alternate between adjacent integers.
    mean = (end-start)/(len(rows)-1)
    regular = max(steps)-min(steps)<=1 and all(
        abs(row["pts"]-start-i*mean)<=1.01 for i,row in enumerate(rows))
    duration = rows[-1].get("duration") or 0
    if duration and abs(duration-mean)>1.01:
        regular = False
    kind = "Constant" if regular else "Variable"
    return (f"{kind} · {len(rows)} frames · PTS {start*unit:.6f}–{end*unit:.6f} s · "
            f"{1/(max(steps)*unit):.3f}–{1/(min(steps)*unit):.3f} fps")


def stamp(path):
    stat = os.stat(path)
    return (os.path.abspath(path), stat.st_size, stat.st_mtime_ns, stat.st_ino)


def constant(path):
    return _cache.get(stamp(path),"").startswith("Constant")


def scan(path,worker):
    try:
        if worker.cancelled:
            raise InterruptedError()
        key = stamp(path)
        if key not in _cache:
            output,_ = worker._read([fu.FFPROBE,"-v","error","-select_streams","v:0",
                "-show_entries","stream=time_base:packet=pts,duration","-of","json",path])
            data = json.loads(output)
            result = classify(data["packets"],data["streams"][0]["time_base"])
            if worker.cancelled:
                raise InterruptedError()
            if key!=stamp(path):
                return "Unknown · file changed"
            if len(_cache)>=256:
                _cache.pop(next(iter(_cache)),None)
            _cache[key]=result
        return _cache[key]
    except InterruptedError:
        raise
    except (ValueError,OSError,TypeError,RuntimeError,KeyError,IndexError,ZeroDivisionError):
        return "Unknown · could not inspect video"


class Scan(QualityCheck):
    def __init__(self,path):
        super().__init__({})
        self.path=path
        self.result="Unknown · cancelled"

    def run(self):
        try:
            self.result=scan(self.path,self)
        except InterruptedError:
            pass


def attach(dialog,path):
    from PyQt6.QtWidgets import QPushButton,QLabel
    label=QLabel("Frame Rate Mode · Unknown")
    button=QPushButton("Scan Frame Timing")
    dialog.layout().insertWidget(1,label)
    dialog.layout().insertWidget(2,button)
    worker=dialog.cadence=Scan(path)
    def start():
        if worker.isRunning():
            worker.cancel()
            return
        worker.cancelled=False
        worker.result="Unknown · cancelled"
        button.setText("Cancel Scan")
        label.setText("Scanning presentation timestamps…")
        worker.start()
    def finish():
        label.setText("Frame Rate Mode · "+worker.result)
        button.setText("Scan Frame Timing")
    def close():
        worker.cancel()
        worker.wait()
    button.clicked.connect(start)
    worker.finished.connect(finish)
    dialog.finished.connect(close)
