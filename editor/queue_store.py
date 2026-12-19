"""Local export snapshots. Never persist overwrite consent or resume automatically."""
import json
import os
from pathlib import Path
from . import export_settings as es, recovery
from .model import Project


def location():
    ini = os.getenv("ASTROCUT_SETTINGS")
    return Path(ini).absolute().with_suffix(".queue.json") if ini else recovery.root().parent/"queue.json"


def sidecar(st):
    return st.get("captions")=="sidecar" or ("captions" not in st and st.get("srt",False))


def version(path):
    try:
        stat = os.stat(path)
        if os.path.isfile(path):
            return [stat.st_dev,stat.st_ino,stat.st_size,stat.st_mtime_ns,stat.st_ctime_ns]
    except (OSError,ValueError):
        pass
    return None


def snapshot(job):
    return dict(project=job.pd, settings={k:v for k,v in job.st.items() if k!="replace"},
                state=job.state, stamp=job.stamp, report=job.report_rows)


def save(path,jobs):
    recovery.atomic(path,dict(version=1,jobs=[snapshot(j) for j in jobs]))


def load(path):
    if not path.exists():
        return []
    data=json.loads(path.read_text(encoding="utf8"))
    if data.get("version")!=1 or not isinstance(data["jobs"],list):
        raise ValueError("Unknown queue format")
    result=[]
    for entry in data["jobs"]:
        st=entry["settings"]
        st.pop("replace",None)
        st.pop("preview_file",None)
        a,b=st["range"]
        if (not isinstance(st["out"],str) or not os.path.isabs(st["out"]) or "\0" in st["out"]
                or st["format"] not in es.VIDEO_FORMATS+es.AUDIO_ONLY or not 0<=a<b or not isinstance(entry["state"],str)):
            raise ValueError("Invalid export")
        if entry["state"] in ("Encoding","Checking"):
            entry["state"]="Interrupted"
        result.append((Project.from_dict(entry["project"]),st,entry))
    return result


def review(project,st,used):
    from .panels.delivery import preflight
    from .color import load_cube
    errors=preflight(project)
    fx=st.get("effects") or {}
    lut=fx.get("lut") or {}
    image=fx.get("image") or {}
    if lut.get("on") and (not lut.get("path") or load_cube(lut["path"]) is None):
        errors.append("Missing or invalid export LUT")
    if image.get("on") and not os.path.isfile(image.get("path") or ""):
        errors.append("Missing image overlay")
    folder=os.path.dirname(st["out"])
    if not os.path.isdir(folder) or not os.access(folder,os.W_OK):
        errors.append("Output folder unavailable")
    return errors,es.next_free(st["out"],sidecar(st),used | es.source_paths(project))
