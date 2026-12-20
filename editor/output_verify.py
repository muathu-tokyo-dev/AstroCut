"""Decode and fingerprint every delivered track without changing the encoded files."""
from datetime import datetime, timezone
from fractions import Fraction
import json
import math
from pathlib import Path
import uuid

from . import export_settings as es, ffmpeg_utils as fu, queue_store as store
from .export_qc import QualityCheck, inspect_streams
from .model import Project, make_srt, parse_srt
from .timecode import exact_rate


def paths(settings):
    return [settings["out"], *es.sidecars(settings["out"], store.sidecar(settings))]


def versions(settings):
    return [store.version(path) for path in paths(settings)]


def record(job_id, st):
    # Use a whitelist for portable JSON. No source paths, private metadata, comments or FFmpeg stderr.
    keys = ("format", "video", "audio", "fps", "size", "range", "arate", "channels", "bits", "captions",
            "caption_files", "caption_track", "use_proxies", "rate", "crf", "interp", "scaling", "crop", "loudnorm")
    return dict(job=job_id, run=uuid.uuid4().hex, utc=datetime.now(timezone.utc).isoformat(),
                settings={k: st[k] for k in keys if k in st}, status="Incomplete", rows=[], files=[])


class FullCheck(QualityCheck):
    def __init__(self, st, snapshot, job_id, baseline=None):
        super().__init__(st)
        self.snapshot = snapshot
        self.report = record(job_id, st)
        self.baseline = baseline
        self.stage = "Output files"

    def check(self, title, expected, measured, ok):
        self.report["rows"].append([title, str(expected), str(measured), "Pass" if ok else "Fail"])

    def decode(self, project):
        self.stage = "Full decode"
        self.progress.emit("Decoding all streams…")
        st, path = self.st, self.st["out"]
        self._read([fu.FFMPEG, "-v", "error", "-xerror", "-err_detect", "explode", "-i", path,
                    "-map", "0:v?", "-map", "0:a?", "-f", "null", "-"])
        out, errors = self._read([fu.FFPROBE, "-v", "error", "-count_frames", "-show_streams",
                                  "-show_format", "-of", "json", path])
        self.check("Full decode", "No read errors", "Read errors" if errors.strip() else "Complete",
                   not errors.strip())
        info = json.loads(out)
        rate = exact_rate(st.get("fps") or project.rate)
        rows, _ = inspect_streams(dict(st, fps=rate), info)
        self.report["rows"].extend(rows)
        duration = st["range"][1] - st["range"][0]
        for stream in info["streams"]:
            if stream["codec_type"] == "video" and not stream.get("disposition", {}).get("attached_pic"):
                frames = int(stream.get("nb_read_frames", 0))
                if st["format"] == "gif":
                    self.check("GIF frames", "Variable delays allowed", frames, frames > 0)
                else:
                    expected = max(1, math.ceil(duration * rate - 1e-6))
                    self.check("Decoded frames", expected, frames, frames == expected)
                    if "duration_ts" in stream:
                        seconds = float(int(stream["duration_ts"]) * Fraction(stream["time_base"]))
                        self.check("Time base", f"{frames/rate:.6f} s", f"{seconds:.6f} s",
                                   abs(seconds - frames/rate) <= 1/rate + 1e-6)
            if stream["codec_type"] == "audio":
                out, errors = self._read([fu.FFPROBE, "-v", "error", "-select_streams", "a:0",
                                          "-show_entries", "frame=nb_samples", "-of", "csv=p=0", path])
                samples = sum(int(line.split(b",")[0]) for line in out.splitlines() if line[:1].isdigit())
                expected = round(duration * int(stream["sample_rate"]))
                tolerance = {"aac": 2048, "mp3": 2304}.get(stream["codec_name"], 2)
                self.check("Decoded samples", f"{expected} ± {tolerance}", samples,
                           not errors.strip() and samples > 0 and abs(samples - expected) <= tolerance)

    def run(self):
        st, report = self.st, self.report
        try:
            if self.cancelled:
                raise InterruptedError()
            project = Project.from_dict(self.snapshot)
            targets = paths(st)
            plan = es.caption_plan(project, st)
            if "caption_files" not in st and not plan:
                targets = targets[:1]
            self.progress.emit("Hashing output files…")
            before = versions(st)
            first = store.fingerprints(targets, lambda: self.cancelled)
            report["files"] = [dict(name=Path(p).name, version=version, sha256=first[p])
                               for p, version in zip(targets, before)]
            for path in targets:
                self.check(Path(path).name, "SHA-256", first[path], len(first[path]) == 64)
            if self.baseline:
                def digests(files):
                    return {f["name"]: f["sha256"] for f in files}
                same = digests(self.baseline) == digests(report["files"])
                self.check("Previous verified set", "Same bytes", "Match" if same else "Changed", same)
            self.decode(project)
            self.stage = "Caption files"
            duration = st["range"][1] - st["range"][0]
            for path, items in plan:
                if self.cancelled:
                    raise InterruptedError()
                text = Path(path).read_text(encoding="utf-8-sig")
                cues = parse_srt(text)
                valid = all(0 <= a < b <= duration+.00051 and s.strip() for a, b, s in cues)
                self.check(Path(path).name + " cues", f"{len(items)} in range", len(cues),
                           len(cues) == len(items) and valid and text.strip() == make_srt(items).strip())
            self.stage = "Output versions"
            self.progress.emit("Rechecking the delivery set…")
            same = first == store.fingerprints(targets, lambda: self.cancelled) and before == versions(st)
            self.check(self.stage, "Stable", "Stable" if same else "Changed during verification", same)
            report["status"] = "Fail" if any(row[3] == "Fail" for row in report["rows"]) else "Pass"
        except InterruptedError:
            self.cancelled = True
        except Exception as exc:
            report["status"] = "Fail"
            self.check(self.stage, "Readable and valid", type(exc).__name__, False)
        if self.cancelled:
            report["status"] = "Incomplete"
        self.completed.emit(report["rows"])
