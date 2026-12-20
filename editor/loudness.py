"""Non-destructive sequence measurement. All offsets are relative to the original timeline."""
import math
import os
import re

from . import ffmpeg_utils as fu, tempfiles
from .export_qc import QualityCheck
from .model import Project


def analyze(read, path, start=0.):
    _, log = read([fu.FFMPEG, "-hide_banner", "-nostats", "-xerror", "-i", path, "-map", "0:a:0",
                   "-af", "ebur128=peak=true:framelog=info", "-f", "null", "-"])
    summary = log.rsplit("Summary:", 1)[-1]
    level = re.search(r"I:\s*([-+.\dinf]+)\s+LUFS", summary)
    peak = re.search(r"Peak:\s*([-+.\dinf]+)\s+dBFS", summary)
    if not level or not peak:
        raise ValueError("No EBU R128 summary.")
    samples = []
    for match in re.finditer(r"t:\s*([\d.]+)[^\r\n]*?M:\s*(\S+)\s+S:\s*(\S+).*?FTPK:\s*([^\r\n]+?)\s+dBFS", log):
        end, moment, short, channels = match.groups()
        elapsed = round(float(end), 3)
        samples.append((start + max(0., elapsed-.1), float(moment) if elapsed >= .4 else -math.inf,
                        float(short) if elapsed >= 3 else -math.inf, max(map(float, channels.split()))))
    result = {"integrated": float(level[1]), "peak": float(peak[1]), "samples": samples}
    if not samples and result["integrated"] > -70:
        raise ValueError("No loudness time series.")
    return result


def excursions(samples, limits):
    """One jump per contiguous excursion and metric. Show the maximum over that interval."""
    events = []
    for i, limit in enumerate(limits, 1):
        active = None
        for row in samples:
            if row[i] <= limit:
                active = None
            elif active is None:
                active = [row[0], i, row[i]]
                events.append(active)
            else:
                active[2] = max(active[2], row[i])
    return sorted(events)


class Measurement(QualityCheck):
    def __init__(self, project, span):
        super().__init__({})
        self.snapshot = project.to_dict()
        self.span = span
        self.result = None
        self.error = ""

    def run(self):
        work = None
        try:
            if self.cancelled:
                return
            project = Project.from_dict(self.snapshot)
            a, b = self.span
            if not 0 <= a < b:
                raise ValueError("Select a non-empty range.")
            work = tempfiles.make("meter")
            output = os.path.join(work, "measure.wav")
            channels = 6 if "surround" in project.settings else 2
            cmd = fu.build_audio_mix_command(project, output, work, start=a, end=b, channels=channels)
            self._read(cmd)
            self.result = analyze(self._read, output, a)
        except InterruptedError:
            self.cancelled = True
        except Exception as exc:
            self.error = str(exc)
        finally:
            if work:
                tempfiles.remove(work)
            if self.cancelled:
                self.result = None
