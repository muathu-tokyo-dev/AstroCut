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
    return es.caption_suffixes(st)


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
                state=job.state, stamp=job.stamp, report=job.report_rows, sources=job.sources,
                verify_runs=getattr(job, "verify_runs", []), job_id=getattr(job, "job_id", None),
                attempts=getattr(job, "attempts", []), timings=getattr(job, "timings", {}),
                quick_versions=getattr(job, "quick_versions", None))


def save(path,jobs):
    recovery.atomic(path,dict(version=2,jobs=[snapshot(j) for j in jobs]))


def load(path, rejected=None):
    if not path.exists():
        return []
    data=json.loads(path.read_text(encoding="utf8"))
    if data.get("version") not in (1,2) or not isinstance(data["jobs"],list):
        raise ValueError("Unknown queue format")
    result=[]
    for index,entry in enumerate(data["jobs"]):
        try:
            result.append(restore_entry(entry,data["version"]))
        except Exception:
            if rejected is None:
                raise
            rejected.append(index+1)
    return result


def restore_entry(entry,version):
    st=entry["settings"]
    for row in entry.get("attempts", []):
        if (not isinstance(row["backend"], str) or row["status"] not in ("failed","encoded","cancelled")
                or not isinstance(row.get("seconds", 0), (float, int)) or not isinstance(row["previews"], int)):
            raise ValueError("Invalid encoder record")
        row.setdefault("seconds", 0.)
    if version==1:
        entry["sources"]=None
    if entry.get("sources") is not None and not isinstance(entry["sources"],dict):
        raise ValueError("Invalid dependencies")
    if any(len(row)!=4 or row[3] not in ("Pass","Warn","Fail") for row in entry.get("report",[])):
        raise ValueError("Invalid QC")
    for report in entry.get("verify_runs", []):
        if (report["status"] not in ("Pass", "Fail", "Incomplete") or
                not all(isinstance(report[k], str) for k in ("run", "utc")) or
                any(len(row) != 4 or not all(isinstance(x, str) for x in row) for row in report["rows"]) or
                any(not {"name", "sha256", "version"} <= f.keys() for f in report["files"])):
            raise ValueError("Invalid full verification record")
    sidecar(st)
    st.pop("replace",None)
    st.pop("preview_file",None)
    a,b=st["range"]
    if (not isinstance(st["out"],str) or not os.path.isabs(st["out"]) or "\0" in st["out"]
            or st["format"] not in es.VIDEO_FORMATS+es.AUDIO_ONLY or not 0<=a<b or not isinstance(entry["state"],str)):
        raise ValueError("Invalid export")
    if entry["state"] in ("Encoding","Checking"):
        entry["state"]="Interrupted"
    return Project.from_dict(entry["project"]),st,entry


def review(project,st,used):
    from .panels.delivery import preflight
    from .color import load_cube
    errors=preflight(project)
    try:
        es.caption_plan(project, st)
    except ValueError as exc:
        errors.append(str(exc))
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


def dependencies(project, settings):
    from .lut_refs import references
    seen = set()
    paths = set()
    def scan(pr):
        if pr.seq_id in seen:
            return
        seen.add(pr.seq_id)
        for clip in pr.clips:
            if not clip.enabled:
                continue
            if clip.seq_ref:
                sub = pr.nest_project(clip)
                if sub:
                    scan(sub)
            if clip.path and not clip.path.startswith(("syn:","seq:","sub:")):
                paths.add(clip.path)
                m = pr.media.get(clip.path)
                if settings.get("use_proxies") and m and m.proxy:
                    paths.add(m.proxy)
            paths.update(ref.path for ref in references(clip) if ref.active)
    scan(project)
    for kind in ("lut","image"):
        fx = (settings.get("effects") or {}).get(kind) or {}
        if fx.get("on") and fx.get("path"):
            paths.add(fx["path"])
    return sorted(paths)


def fingerprints(paths,cancelled=lambda:False):
    from .packaging import digest
    result={}
    for name in paths:
        if cancelled():
            raise InterruptedError()
        before=version(name)
        try:
            value=digest(Path(name),cancelled)
            result[name]=value if before and before==version(name) else "Unverified"
        except FileNotFoundError:
            result[name]="Missing"
        except OSError:
            result[name]="Unverified"
    return result


def changes(old,new):
    rows=[]
    if old is None:
        rows.append("Unverified · No previous source fingerprints")
    for name in sorted(set(old or {})|set(new)):
        value=new.get(name,"Missing")
        if value in ("Missing","Unverified"):
            rows.append(value+" · "+name)
        elif old is not None and old.get(name)!=value:
            rows.append("Changed · "+name)
    return rows
